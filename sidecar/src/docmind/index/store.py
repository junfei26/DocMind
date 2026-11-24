"""本地索引：扫描 / 元数据（index.db）/ 文本缓存 / 关键词检索。

P0-2 起文件元数据落 SQLite（docs/db-schema.md，替代 M0 的 index.json）；
全文缓存放 index/text/ 下的纯文本（解析中间产物，可安全删除）。
结构化切块与向量检索在 P1-2 接入（chunks / fts_chunks 表已就绪）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import E_NOT_FOUND, DocMindError
from ..ingest import text as text_ingest
from .migrate import apply_migrations, now_string

SKIP_DIR_NAMES = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    ".cache",
    ".acl-report",
    "$RECYCLE.BIN",
    "System Volume Information",
}

MAX_SNIPPET = 180

# 命中判定：命中词的字数 / 问题的总词字数。低于该比例视为"只是碰巧有几个字相同"。
# 例：「火星殖民计划的时间表」只会命中「时间」→ 2/22 ≈ 0.09，判为无命中；
# 「违约金比例是多少」命中「违约/约金」→ 4/14 ≈ 0.29，判为命中。
MIN_COVERAGE = 0.2


@dataclass(frozen=True)
class RootSpec:
    """一个已授权根（由 P1 传入）。"""

    id: str
    path: str
    display_name: str = ""
    is_dir: bool = True


@dataclass
class Job:
    """索引任务（字段名即 JSON 契约）。"""

    job_id: str
    state: str = "running"
    stage: str = "scan"
    done: int = 0
    total: int = 0
    indexed: int = 0
    skipped: int = 0
    failed: int = 0
    reasons: list[str] = field(default_factory=list)
    file: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "stage": self.stage,
            "done": self.done,
            "total": self.total,
            "indexed": self.indexed,
            "skipped": self.skipped,
            "failed": self.failed,
            "reasons": self.reasons[-20:],
            "file": self.file,
            "error": self.error,
        }


class JobRegistry:
    """线程安全的任务表。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}

    def create(self, job_id: str) -> Job:
        job = Job(job_id=job_id)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in fields.items():
                setattr(job, key, value)

    def add_reason(self, job_id: str, reason: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and len(job.reasons) < 200:
                job.reasons.append(reason)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None


def doc_id_for(root_id: str, rel_path: str) -> str:
    # sha1 是 §7.3 chunk_id 契约的一部分（可复现、非加密用途），此处无安全语义。
    return hashlib.sha1(f"{root_id}|{rel_path}".encode()).hexdigest()  # noqa: S324


class IndexStore:
    """文件元数据（index.db）+ 文本缓存（index/text/）+ 检索。"""

    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "index"
        self.text_dir = self.root / "text"
        self.db_path = self.root / "index.db"
        self.legacy_meta_path = self.root / "index.json"
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)
        self.text_dir.mkdir(parents=True, exist_ok=True)

        # autocommit：迁移器与业务各自控制事务边界
        self._db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._db.isolation_level = None
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("PRAGMA foreign_keys=ON")
        apply_migrations(self._db)
        self._import_legacy()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- 旧数据迁移 ------------------------------------------------------
    def _import_legacy(self) -> None:
        """把 M0 的 index.json 导入空库（尽力而为）；文本缓存目录沿用，doc_id 不变。"""
        if not self.legacy_meta_path.exists():
            return
        count = self._db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        if count:
            return
        try:
            meta = json.loads(self.legacy_meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        files = meta.get("files") if isinstance(meta, dict) else None
        if not isinstance(files, dict):
            return
        self._db.execute("BEGIN")
        try:
            for doc_id, item in files.items():
                if not isinstance(item, dict) or not doc_id:
                    continue
                mtime_ns = int(float(item.get("mtime", 0)) * 1e9)
                self._db.execute(
                    """INSERT OR IGNORE INTO files
                         (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, indexed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(doc_id),
                        str(item.get("root_id", "")),
                        str(item.get("rel_path", "")),
                        str(item.get("abs_path", "")),
                        str(item.get("ext", "")),
                        int(item.get("size", 0)),
                        mtime_ns,
                        now_string(),
                    ),
                )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    # ---- 扫描 -----------------------------------------------------------
    def scan(self, roots: list[RootSpec], jobs: JobRegistry, job_id: str) -> None:
        jobs.update(job_id, stage="scan", file="")
        candidates = self._collect(roots, jobs, job_id)
        jobs.update(job_id, stage="parse", total=len(candidates), done=0)

        for index, (root, abs_path) in enumerate(candidates, start=1):
            rel = _rel(root.path, abs_path)
            jobs.update(job_id, file=rel)
            try:
                text, _encoding = text_ingest.read_text(abs_path)
            except (OSError, ValueError) as exc:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(job_id, f"解析失败 {rel}: {type(exc).__name__}")
                jobs.update(job_id, done=index)
                continue

            doc_id = doc_id_for(root.id, rel)
            try:
                (self.text_dir / f"{doc_id}.txt").write_text(text, encoding="utf-8")
            except OSError:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(job_id, f"写入缓存失败 {rel}")
                jobs.update(job_id, done=index)
                continue

            try:
                stat = abs_path.stat()
            except OSError:
                stat = None
            size = stat.st_size if stat else 0
            mtime_ns = stat.st_mtime_ns if stat else 0

            with self._lock:
                self._upsert_file(
                    doc_id=doc_id,
                    root_id=root.id,
                    rel_path=rel,
                    abs_path=str(abs_path),
                    ext=abs_path.suffix.lower(),
                    size=size,
                    mtime_ns=mtime_ns,
                )
            jobs.update(
                job_id,
                indexed=_get_int(jobs, job_id, "indexed") + 1,
                done=index,
                stage="persist",
            )

        jobs.update(job_id, stage="done", state="done", file="")

    def _upsert_file(
        self,
        doc_id: str,
        root_id: str,
        rel_path: str,
        abs_path: str,
        ext: str,
        size: int,
        mtime_ns: int,
    ) -> None:
        self._db.execute(
            """INSERT INTO files
                 (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, indexed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(doc_id) DO UPDATE SET
                 root_id = excluded.root_id,
                 rel_path = excluded.rel_path,
                 abs_path = excluded.abs_path,
                 ext = excluded.ext,
                 size = excluded.size,
                 mtime_ns = excluded.mtime_ns,
                 indexed_at = excluded.indexed_at,
                 deleted_at = NULL""",
            (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, now_string()),
        )

    def _collect(
        self, roots: Iterable[RootSpec], jobs: JobRegistry, job_id: str
    ) -> list[tuple[RootSpec, Path]]:
        out: list[tuple[RootSpec, Path]] = []
        for root in roots:
            base = Path(root.path)
            if not base.exists():
                jobs.add_reason(job_id, f"根目录不存在: {root.display_name or base.name}")
                continue
            if base.is_file():
                self._check_file(root, base, jobs, job_id, out)
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES]
                for name in filenames:
                    self._check_file(root, Path(dirpath) / name, jobs, job_id, out)
        return out

    def _check_file(
        self,
        root: RootSpec,
        path: Path,
        jobs: JobRegistry,
        job_id: str,
        out: list[tuple[RootSpec, Path]],
    ) -> None:
        kind = text_ingest.kind_of(path.suffix)
        rel = _rel(root.path, path)
        if kind == "text":
            out.append((root, path))
            return
        jobs.update(job_id, skipped=_get_int(jobs, job_id, "skipped") + 1)
        if kind in ("pending", "media"):
            jobs.add_reason(job_id, f"待支持格式 {rel}（{path.suffix}，M1 接入解析器）")
        else:
            jobs.add_reason(job_id, f"不在白名单 {rel}（{path.suffix or '无扩展名'}）")

    # ---- 检索 -----------------------------------------------------------
    def search(self, question: str, root_ids: list[str], top_k: int) -> list[dict[str, Any]]:
        terms = extract_terms(question)
        if not terms:
            raise DocMindError(E_NOT_FOUND, "问题里没有可检索的关键词")
        total_chars = sum(len(t) for t in terms) or 1

        with self._lock:
            if root_ids:
                # 占位符全部是 "?"，实际值经参数绑定传入（S608 noqa）
                placeholders = ",".join("?" for _ in root_ids)
                sql = (
                    "SELECT doc_id, root_id, rel_path, abs_path FROM files "  # noqa: S608
                    f"WHERE deleted_at IS NULL AND root_id IN ({placeholders})"  # noqa: S608
                )
                rows = self._db.execute(sql, list(root_ids)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT doc_id, root_id, rel_path, abs_path FROM files WHERE deleted_at IS NULL"
                ).fetchall()

        hits: list[dict[str, Any]] = []
        for doc_id, root_id, rel_path, abs_path in rows:
            text_path = self.text_dir / f"{doc_id}.txt"
            if not text_path.exists():
                continue
            try:
                text = text_path.read_text(encoding="utf-8")
            except OSError:
                continue

            score = 0.0
            best_pos = -1
            best_weight = 0
            matched_chars = 0
            for term in terms:
                count = text.count(term)
                if not count:
                    continue
                weight = len(term)
                score += count * weight
                matched_chars += weight
                if weight > best_weight:
                    pos = text.find(term)
                    if pos >= 0:
                        best_weight = weight
                        best_pos = pos
            if score <= 0:
                continue
            # 覆盖率过低说明只是零星字面重合，宁可不答也不编造（AGENTS.md §7.4）
            if matched_chars / total_chars < MIN_COVERAGE:
                continue

            pos = best_pos if best_pos >= 0 else 0
            snippet = _snippet(text, pos)
            line = text.count("\n", 0, max(pos, 0)) + 1
            hits.append(
                {
                    "score": score,
                    "doc_id": doc_id,
                    "root_id": root_id,
                    "rel_path": rel_path,
                    "abs_path": abs_path,
                    "snippet": snippet,
                    "line": line,
                }
            )

        if not hits:
            return []

        hits.sort(key=lambda h: h["score"], reverse=True)
        top = hits[: max(1, top_k)]
        max_score = top[0]["score"] or 1.0

        out: list[dict[str, Any]] = []
        for i, hit in enumerate(top, start=1):
            abs_path = hit["abs_path"]
            out.append(
                {
                    "index": i,
                    "chunk_id": f"{hit['doc_id']}#L{hit['line']}",
                    "root_id": hit["root_id"],
                    "rel_path": hit["rel_path"],
                    "abs_path": abs_path,
                    "display_name": Path(abs_path).name,
                    "locator": f"line:{hit['line']}",
                    "title_path": Path(abs_path).name,
                    "snippet": hit["snippet"],
                    "score": round(min(hit["score"] / max_score, 1.0), 3),
                }
            )
        return out

    def stats(self) -> dict[str, int]:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM files WHERE deleted_at IS NULL"
            ).fetchone()
        return {"files": int(row[0]) if row else 0}


def _get_int(jobs: JobRegistry, job_id: str, key: str) -> int:
    job = jobs.get(job_id) or {}
    value = job.get(key, 0)
    return int(value) if isinstance(value, int) else 0


def _rel(base: str, path: Path) -> str:
    try:
        rel = os.path.relpath(path, base)
    except ValueError:
        rel = path.name
    return rel.replace("\\", "/")


def _snippet(text: str, pos: int) -> str:
    start = max(0, pos - MAX_SNIPPET // 3)
    end = min(len(text), start + MAX_SNIPPET)
    chunk = text[start:end]
    chunk = re.sub(r"\s+", " ", chunk).strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{chunk}{suffix}"


def extract_terms(question: str) -> set[str]:
    """把问题切成可检索的词：英文按词、中文按 2-gram（无分词器时的稳妥做法）。"""
    lowered = question.lower()
    terms: set[str] = set()
    for word in re.findall(r"[a-z0-9_]{2,}", lowered):
        terms.add(word)
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) == 1:
            terms.add(run)
        else:
            for i in range(len(run) - 1):
                terms.add(run[i : i + 2])
    return terms

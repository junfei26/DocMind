"""本地索引：扫描 / 结构块落库（index.db）/ 检索。

P1-1 起所有格式统一走 ingest.dispatch 解析为结构块（locator + title_path + text），
写入 chunks 表；检索对块打分，引用的 chunk_id 即 index.db 主键（§7.4）。
P1-2 将在此之上接入 token 切块、sqlite-vec 与 FTS5 + RRF 融合。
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
from ..ingest import dispatch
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
    """文件元数据 + 结构块（index.db）+ 检索。"""

    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "index"
        self.db_path = self.root / "index.db"
        self.legacy_meta_path = self.root / "index.json"
        self.legacy_text_dir = self.root / "text"  # M0 的全文缓存，只读用于升级
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)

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
        """把 M0 的 index.json 导入空库（尽力而为）。

        M0 的全文缓存（index/text/<doc_id>.txt）若仍在，整文件转成单个
        line:1 块，保证升级后旧索引仍可检索；重新索引后升级为结构块。
        """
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
                rel_path = str(item.get("rel_path", ""))
                mtime_ns = int(float(item.get("mtime", 0)) * 1e9)
                self._db.execute(
                    """INSERT OR IGNORE INTO files
                         (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, indexed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(doc_id),
                        str(item.get("root_id", "")),
                        rel_path,
                        str(item.get("abs_path", "")),
                        str(item.get("ext", "")),
                        int(item.get("size", 0)),
                        mtime_ns,
                        now_string(),
                    ),
                )
                cached = self.legacy_text_dir / f"{doc_id}.txt"
                if rel_path and cached.exists():
                    try:
                        text = cached.read_text(encoding="utf-8")
                    except OSError:
                        continue
                    self._db.execute(
                        """INSERT OR IGNORE INTO chunks
                             (chunk_id, doc_id, locator, title_path,
                              start_off, end_off, text, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            dispatch.chunk_id_for(rel_path, "line:1", 0, len(text)),
                            str(doc_id),
                            "line:1",
                            Path(item.get("abs_path", "")).name,
                            0,
                            len(text),
                            text,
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
                blocks = dispatch.parse_blocks(abs_path)
            except DocMindError as exc:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(job_id, f"{rel}: {exc.message}")
                jobs.update(job_id, done=index)
                continue
            except (OSError, ValueError) as exc:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(job_id, f"{rel}: 解析失败 {type(exc).__name__}")
                jobs.update(job_id, done=index)
                continue

            try:
                stat = abs_path.stat()
            except OSError:
                stat = None
            doc_id = doc_id_for(root.id, rel)
            try:
                with self._lock:
                    self._replace_document(
                        doc_id=doc_id,
                        root_id=root.id,
                        rel_path=rel,
                        abs_path=str(abs_path),
                        ext=abs_path.suffix.lower(),
                        size=stat.st_size if stat else 0,
                        mtime_ns=stat.st_mtime_ns if stat else 0,
                        blocks=blocks,
                    )
            except sqlite3.Error as exc:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(job_id, f"{rel}: 写入索引失败 {type(exc).__name__}")
                jobs.update(job_id, done=index)
                continue

            jobs.update(
                job_id,
                indexed=_get_int(jobs, job_id, "indexed") + 1,
                done=index,
                stage="persist",
            )

        jobs.update(job_id, stage="done", state="done", file="")

    def _replace_document(
        self,
        doc_id: str,
        root_id: str,
        rel_path: str,
        abs_path: str,
        ext: str,
        size: int,
        mtime_ns: int,
        blocks: list[dispatch.Block],
    ) -> None:
        """文件元数据 + 全部结构块在一个事务内替换（可重复索引）。"""
        self._db.execute("BEGIN")
        try:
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
            self._db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            created = now_string()
            for block in blocks:
                if block.is_empty():
                    continue
                self._db.execute(
                    """INSERT INTO chunks
                         (chunk_id, doc_id, locator, title_path,
                          start_off, end_off, text, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        dispatch.chunk_id_for(
                            rel_path, block.locator, block.start_off, block.end_off
                        ),
                        doc_id,
                        block.locator,
                        block.title_path,
                        block.start_off,
                        block.end_off,
                        block.text,
                        created,
                    ),
                )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise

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
        if kind in ("text", "doc"):
            out.append((root, path))
            return
        jobs.update(job_id, skipped=_get_int(jobs, job_id, "skipped") + 1)
        if kind == "media":
            jobs.add_reason(job_id, f"待支持格式 {rel}（{path.suffix}，P1-5 接入 ASR/OCR）")
        else:
            jobs.add_reason(job_id, f"不在白名单 {rel}（{path.suffix or '无扩展名'}）")

    # ---- 检索 -----------------------------------------------------------
    def search(self, question: str, root_ids: list[str], top_k: int) -> list[dict[str, Any]]:
        terms = extract_terms(question)
        if not terms:
            raise DocMindError(E_NOT_FOUND, "问题里没有可检索的关键词")
        total_chars = sum(len(t) for t in terms) or 1

        with self._lock:
            sql = (
                "SELECT c.chunk_id, c.locator, c.title_path, c.text, "
                "f.root_id, f.rel_path, f.abs_path "
                "FROM chunks c JOIN files f ON f.doc_id = c.doc_id "
                "WHERE f.deleted_at IS NULL"
            )  # noqa: S608 —— 拼接的只是占位符序列，值经参数绑定
            params: list[str] = []
            if root_ids:
                placeholders = ",".join("?" for _ in root_ids)
                sql += f" AND f.root_id IN ({placeholders})"
                params = list(root_ids)
            rows = self._db.execute(sql, params).fetchall()

        hits: list[dict[str, Any]] = []
        for chunk_id, locator, title_path, text, root_id, rel_path, abs_path in rows:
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
            hits.append(
                {
                    "score": score,
                    "chunk_id": chunk_id,
                    "locator": locator,
                    "title_path": title_path,
                    "rel_path": rel_path,
                    "abs_path": abs_path,
                    "root_id": root_id,
                    "snippet": _snippet(text, pos),
                }
            )

        if not hits:
            return []

        hits.sort(key=lambda h: h["score"], reverse=True)
        top = hits[: max(1, top_k)]
        max_score = top[0]["score"] or 1.0

        out: list[dict[str, Any]] = []
        for i, hit in enumerate(top, start=1):
            out.append(
                {
                    "index": i,
                    "chunk_id": hit["chunk_id"],
                    "root_id": hit["root_id"],
                    "rel_path": hit["rel_path"],
                    "abs_path": hit["abs_path"],
                    "display_name": Path(hit["abs_path"]).name,
                    "locator": hit["locator"],
                    "title_path": hit["title_path"],
                    "snippet": hit["snippet"],
                    "score": round(min(hit["score"] / max_score, 1.0), 3),
                }
            )
        return out

    def stats(self) -> dict[str, int]:
        with self._lock:
            files = self._db.execute(
                "SELECT COUNT(*) FROM files WHERE deleted_at IS NULL"
            ).fetchone()[0]
            chunks = self._db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {"files": int(files), "chunks": int(chunks)}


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

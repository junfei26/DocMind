"""本地索引：扫描 / 元数据 / 文本缓存 / 关键词检索。

M0 用 index.json + 明文缓存，M1 换 sqlite-vec + FTS5（docs/adr/0001-m0-scope.md）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import E_NOT_FOUND, E_STORAGE_FULL, DocMindError
from ..ingest import text as text_ingest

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
    return hashlib.sha1(f"{root_id}|{rel_path}".encode("utf-8")).hexdigest()


class IndexStore:
    """文件元数据 + 文本缓存 + 检索。"""

    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "index"
        self.text_dir = self.root / "text"
        self.meta_path = self.root / "index.json"
        self._lock = threading.Lock()
        self._meta: dict[str, Any] = {"version": 1, "files": {}}
        self.root.mkdir(parents=True, exist_ok=True)
        self.text_dir.mkdir(parents=True, exist_ok=True)
        self._load()

    # ---- 持久化 ---------------------------------------------------------
    def _load(self) -> None:
        if not self.meta_path.exists():
            return
        try:
            self._meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._meta = {"version": 1, "files": {}}

    def _save(self) -> None:
        tmp = self.meta_path.with_suffix(".json.tmp")
        try:
            tmp.write_text(
                json.dumps(self._meta, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            tmp.replace(self.meta_path)
        except OSError as exc:
            raise DocMindError(E_STORAGE_FULL, "写入索引失败", details={"err": str(exc)}) from exc

    # ---- 扫描 -----------------------------------------------------------
    def scan(self, roots: list[RootSpec], jobs: JobRegistry, job_id: str) -> None:
        jobs.update(job_id, stage="scan", file="")
        candidates = self._collect(roots, jobs, job_id)
        jobs.update(job_id, stage="parse", total=len(candidates), done=0)

        for index, (root, abs_path) in enumerate(candidates, start=1):
            rel = _rel(root.path, abs_path)
            jobs.update(job_id, file=rel)
            try:
                text, encoding = text_ingest.read_text(abs_path)
            except (OSError, ValueError) as exc:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(f"解析失败 {rel}: {type(exc).__name__}")
                jobs.update(job_id, done=index)
                continue

            doc_id = doc_id_for(root.id, rel)
            try:
                (self.text_dir / f"{doc_id}.txt").write_text(text, encoding="utf-8")
            except OSError:
                jobs.update(job_id, failed=_get_int(jobs, job_id, "failed") + 1)
                jobs.add_reason(f"写入缓存失败 {rel}")
                jobs.update(job_id, done=index)
                continue

            with self._lock:
                self._meta["files"][doc_id] = {
                    "root_id": root.id,
                    "rel_path": rel,
                    "abs_path": str(abs_path),
                    "display_name": abs_path.name,
                    "ext": abs_path.suffix.lower(),
                    "size": abs_path.stat().st_size,
                    "mtime": abs_path.stat().st_mtime,
                    "chars": len(text),
                    "encoding": encoding,
                }
            jobs.update(
                job_id,
                indexed=_get_int(jobs, job_id, "indexed") + 1,
                done=index,
                stage="persist",
            )

        with self._lock:
            self._save()
        jobs.update(job_id, stage="done", state="done", file="")

    def _collect(
        self, roots: list[RootSpec], jobs: JobRegistry, job_id: str
    ) -> list[tuple[RootSpec, Path]]:
        out: list[tuple[RootSpec, Path]] = []
        for root in roots:
            base = Path(root.path)
            if not base.exists():
                jobs.add_reason(f"根目录不存在: {root.display_name or base.name}")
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
            jobs.add_reason(f"待支持格式 {rel}（{path.suffix}，M1 接入解析器）")
        else:
            jobs.add_reason(f"不在白名单 {rel}（{path.suffix or '无扩展名'}）")

    # ---- 检索 -----------------------------------------------------------
    def search(self, question: str, root_ids: list[str], top_k: int) -> list[dict[str, Any]]:
        terms = extract_terms(question)
        if not terms:
            raise DocMindError(E_NOT_FOUND, "问题里没有可检索的关键词")
        total_chars = sum(len(t) for t in terms) or 1

        with self._lock:
            files = dict(self._meta["files"])

        hits: list[dict[str, Any]] = []
        for doc_id, meta in files.items():
            if root_ids and meta["root_id"] not in root_ids:
                continue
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
                    "snippet": snippet,
                    "line": line,
                    "meta": meta,
                }
            )

        if not hits:
            return []

        hits.sort(key=lambda h: h["score"], reverse=True)
        top = hits[: max(1, top_k)]
        max_score = top[0]["score"] or 1.0

        out: list[dict[str, Any]] = []
        for i, hit in enumerate(top, start=1):
            meta = hit["meta"]
            out.append(
                {
                    "index": i,
                    "chunk_id": f"{hit['doc_id']}#L{hit['line']}",
                    "root_id": meta["root_id"],
                    "rel_path": meta["rel_path"],
                    "abs_path": meta["abs_path"],
                    "display_name": meta["display_name"],
                    "locator": f"line:{hit['line']}",
                    "title_path": meta["display_name"],
                    "snippet": hit["snippet"],
                    "score": round(min(hit["score"] / max_score, 1.0), 3),
                }
            )
        return out

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"files": len(self._meta["files"])}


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

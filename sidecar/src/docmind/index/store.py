"""本地索引：扫描 / 结构块切块 / 嵌入落库（index.db）/ 两路检索。

P1-2：结构块经 chunking.splitter 按 §7.3 切成 token 块（512/64，<128 合并），
向量写入 sqlite-vec 的 vec_chunks（cosine），关键词走 FTS5（CJK bigram 预处理，
unicode61 分词器下可用 BM25）。检索层只提供 vector_search / keyword_search
两路候选，融合（RRF）在 rag/retriever 里完成。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import struct
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from ..chunking import build_chunks
from ..errors import E_CONFLICT, E_NOT_FOUND, DocMindError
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

# 命中判定：FTS 候选块中命中词的字数 / 问题的总词字数。
# 低于该比例视为"只是碰巧有几个字相同"，宁可不答也不编造（AGENTS.md §7.4）。
# 例：「火星殖民计划的时间表」对 notes.md 只命中「时间」→ 2/24 ≈ 0.08，判为无命中。
MIN_COVERAGE = 0.2

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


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
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    root_ids: list[str] = field(default_factory=list)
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
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "reasons": self.reasons[-20:],
            "file": self.file,
            "error": self.error,
        }


class JobRegistry:
    """线程安全的任务表；按 root 登记活跃任务（P2-2 §4）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._active_roots: dict[str, str] = {}  # root_id → running job_id

    def create(self, job_id: str, root_ids: list[str] | None = None) -> Job:
        job = Job(job_id=job_id, root_ids=list(root_ids or []))
        with self._lock:
            self._jobs[job_id] = job
        return job

    def register_roots(self, job_id: str) -> None:
        """登记 job 占用的 roots；任一 root 已有 running job → E_CONFLICT（§4）。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for rid in job.root_ids:
                holder = self._active_roots.get(rid)
                holder_job = self._jobs.get(holder) if holder else None
                if (
                    holder is not None
                    and holder != job_id
                    and holder_job is not None
                    and holder_job.state == "running"
                ):
                    raise DocMindError(
                        E_CONFLICT,
                        "该目录正在索引，请等待或取消",
                        hint="等待当前任务完成，或点「取消索引」",
                    )
            for rid in job.root_ids:
                self._active_roots[rid] = job_id

    def release(self, job_id: str) -> None:
        """任务结束（done/failed/cancelled）释放 root 登记（§3.3）。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for rid in [r for r, j in self._active_roots.items() if j == job_id]:
                del self._active_roots[rid]

    def cancel(self, job_id: str) -> str:
        """取消任务：running → cancelled；已结束 → 幂等返回当前状态（§3.3）。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise DocMindError(E_NOT_FOUND, "任务不存在")
            if job.state == "running":
                job.state = "cancelled"
                job.cancelled = True
            return job.state

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            return job is not None and job.state == "cancelled"

    def remove(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)
            for rid in [r for r, j in self._active_roots.items() if j == job_id]:
                del self._active_roots[rid]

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


def _sha256_file(path: Path) -> str:
    """分块读（≤1MB/次）计算 sha256；禁止整文件载入（§8.3-18）。"""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _record_walk_error(sink: list[OSError], exc: OSError) -> None:
    """os.walk(onerror=...) 回调：记录不可读目录，供"遍历不完整则不软删"判断。"""
    sink.append(exc)


def pack_vector(vec: list[float]) -> bytes:
    """float32 紧凑字节流（sqlite-vec 的 BLOB 输入格式，little-endian）。"""
    return struct.pack(f"<{len(vec)}f", *vec)


def _fts_text(text: str) -> str:
    """CJK 连续串转 2-gram（空格分隔），配合 unicode61 分词器使 BM25 对中文可用。"""

    def repl(match: re.Match[str]) -> str:
        run = match.group(0)
        if len(run) < 2:
            return run
        return " ".join(run[i : i + 2] for i in range(len(run) - 1))

    return _CJK_RUN_RE.sub(repl, text)


class IndexStore:
    """文件元数据 + 结构块 + 向量/关键词索引（index.db）+ 两路检索。"""

    def __init__(
        self,
        data_dir: Path,
        encoder: Any | None = None,
        logger: Any | None = None,
    ) -> None:
        self.root = data_dir / "index"
        self.db_path = self.root / "index.db"
        self.legacy_meta_path = self.root / "index.json"
        self.legacy_text_dir = self.root / "text"  # M0 的全文缓存，只读用于升级
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)
        self.encoder = encoder
        self._log = logger

        # autocommit：迁移器与业务各自控制事务边界
        self._db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._db.isolation_level = None
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("PRAGMA foreign_keys=ON")
        self.vec_enabled = _load_vec_extension(self._db)
        apply_migrations(
            self._db,
            on_skip=self._on_migration_skip if logger is not None else None,
        )
        if logger is not None and not self.vec_enabled:
            logger.warning("sqlite-vec 扩展不可用，向量检索未启用（FTS5 兜底仍可用）")
        self._import_legacy()

    def _on_migration_skip(self, name: str, exc: Exception) -> None:
        if self._log is not None:
            self._log.warning(
                "迁移已跳过（依赖缺失，下次启动重试）",
                extra={"extra_fields": {"migration": name, "err": str(exc)}},
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- sqlite-vec -------------------------------------------------------
    def _vec_ids_exist(self, chunk_ids: list[str]) -> set[str]:
        """查询已存在向量的 chunk_id（向量缓存：重复索引只嵌入新增块）。"""
        if not self.vec_enabled or not chunk_ids:
            return set()
        try:
            existing: set[str] = set()
            for cid in chunk_ids:
                row = self._db.execute(
                    "SELECT 1 FROM vec_chunks WHERE chunk_id = ?", (cid,)
                ).fetchone()
                if row:
                    existing.add(cid)
            return existing
        except sqlite3.OperationalError:
            return set()

    def _delete_doc_vectors(self, chunk_ids: list[str]) -> None:
        if not self.vec_enabled:
            return
        for cid in chunk_ids:
            self._db.execute("DELETE FROM vec_chunks WHERE chunk_id = ?", (cid,))

    # ---- 旧数据迁移 ------------------------------------------------------
    def _import_legacy(self) -> None:
        """把 M0 的 index.json 导入空库（尽力而为）。

        M0 的全文缓存若仍在，整文件转成单个 line:1 块并写入 FTS，保证升级后
        旧索引仍可检索；重新索引后升级为结构块 + 向量。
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
                    chunk_id = dispatch.chunk_id_for(rel_path, "line:1", 0, len(text))
                    self._db.execute(
                        """INSERT OR IGNORE INTO chunks
                             (chunk_id, doc_id, locator, title_path,
                              start_off, end_off, text, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            chunk_id,
                            str(doc_id),
                            "line:1",
                            Path(item.get("abs_path", "")).name,
                            0,
                            len(text),
                            text,
                            now_string(),
                        ),
                    )
                    self._db.execute(
                        "INSERT OR IGNORE INTO fts_chunks (chunk_id, text) VALUES (?, ?)",
                        (chunk_id, _fts_text(text)),
                    )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    # ---- 扫描 -----------------------------------------------------------
    def scan(
        self,
        roots: list[RootSpec],
        jobs: JobRegistry,
        job_id: str,
        chunk_size: int = 512,
        chunk_overlap: int = 64,
        max_file_mb: int = 500,
        audio_max_minutes: int = 120,
    ) -> None:
        """扫描并建索引；增量快筛（§7.2）+ sha256 校验 + 软删 + 取消（P2-2）。

        切块与限制由 config.rag / config.ingest 经 /v1/index.options 传入。
        """
        data_dir = self.root.parent  # <data>/index → <data>（媒体模型缓存定位用）
        jobs.update(job_id, stage="scan", file="")
        try:
            candidates, walk_ok = self._collect(roots, jobs, job_id)
        except Exception:
            # 收集阶段失败也必须释放 root 登记，否则该目录永久 E_CONFLICT
            jobs.release(job_id)
            raise
        jobs.update(job_id, stage="parse", total=len(candidates), done=0)
        warned_no_encoder = False

        def cancelled() -> bool:
            """任务被标记 cancelled 时通知解析器（音频切片协作式取消）。"""
            return jobs.is_cancelled(job_id)

        context = dispatch.IngestContext(
            data_dir=data_dir,
            logger=self._log,
            should_cancel=cancelled,
            max_file_mb=max_file_mb,
            audio_max_minutes=audio_max_minutes,
        )

        completed = False
        try:
            for index, (root, abs_path) in enumerate(candidates, start=1):
                rel = _rel(root.path, abs_path)
                sha_value: str | None = None
                jobs.update(job_id, file=rel)

                # 取消检查点：每处理完一个文件（§3.3）
                if jobs.is_cancelled(job_id):
                    break

                # ---- 增量快筛（§7.2：size+mtime → sha256 → 重建）----
                doc_id = doc_id_for(root.id, rel)
                try:
                    stat = abs_path.stat()
                except OSError:
                    stat = None
                if stat is not None:
                    # §7.2：超限文件在 sha256/parse 前跳过，避免读入大文件
                    if stat.st_size > max_file_mb * 1024 * 1024:
                        jobs.update(
                            job_id,
                            skipped=_get_int(jobs, job_id, "skipped") + 1,
                            done=index,
                        )
                        jobs.add_reason(job_id, f"{rel}: 超过大小上限 {max_file_mb}MB")
                        continue
                    row = self._get_file_row(doc_id)
                    if row is not None and row["deleted_at"] is None:
                        if row["size"] == stat.st_size and row["mtime_ns"] == stat.st_mtime_ns:
                            jobs.update(
                                job_id,
                                unchanged=_get_int(jobs, job_id, "unchanged") + 1,
                                done=index,
                            )
                            continue
                        sha_value = _sha256_file(abs_path)
                        if sha_value == row["sha256"]:
                            self._touch_file(doc_id, stat.st_mtime_ns, sha_value)
                            jobs.update(
                                job_id,
                                unchanged=_get_int(jobs, job_id, "unchanged") + 1,
                                done=index,
                            )
                            continue

                try:
                    blocks = dispatch.parse_blocks(abs_path, context)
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

                # chunk（§7.3 结构优先：<128 合并，>512 按 64 重叠切分）
                jobs.update(job_id, stage="chunk")
                chunks = build_chunks(blocks, chunk_size, chunk_overlap)
                pairs = [
                    (
                        block,
                        dispatch.chunk_id_for(rel, block.locator, block.start_off, block.end_off),
                    )
                    for block in chunks
                    if not block.is_empty()
                ]

                # embed：向量缓存（同 chunk_id 不重算）；模型不可用降级为纯关键词
                vectors: dict[str, bytes] = {}
                if self.encoder is not None and self.vec_enabled and pairs:
                    jobs.update(job_id, stage="embed")
                    existing = self._vec_ids_exist([cid for _, cid in pairs])
                    missing = [(block, cid) for block, cid in pairs if cid not in existing]
                    if missing:
                        vecs = self.encoder.embed([block.text for block, _ in missing])
                        if vecs is None:
                            if not warned_no_encoder:
                                jobs.add_reason(
                                    job_id,
                                    "嵌入模型不可用（E_MODEL_NOT_READY），本次仅关键词索引",
                                )
                                warned_no_encoder = True
                        else:
                            vectors = {
                                cid: pack_vector(v)
                                for (_, cid), v in zip(missing, vecs, strict=False)
                            }

                # 取消检查点：嵌入批量之后（避免取消后仍写半批向量，§3.3）
                if jobs.is_cancelled(job_id):
                    break

                sha_for_row = sha_value
                if sha_for_row is None and stat is not None:
                    sha_for_row = _sha256_file(abs_path)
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
                            sha256=sha_for_row,
                            blocks=chunks,
                            vectors=vectors,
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

            # ---- 软删：仅"完整遍历成功"的 root（§3.2），遍历不完整/不存在绝不删 ----
            for root in roots:
                if not walk_ok.get(root.id, False):
                    continue
                base = Path(root.path)
                seen = {_rel(root.path, abs_path) for r, abs_path in candidates if r.id == root.id}
                removed = self._soft_delete_missing(root.id, seen)
                if removed:
                    jobs.add_reason(
                        job_id,
                        f"软删 {removed} 个已消失文件（{root.display_name or base.name}）",
                    )
            completed = True
        finally:
            if jobs.is_cancelled(job_id):
                # 取消：state 保持 cancelled，但 stage 收尾，Go 轮询据此再发最终 job:done
                jobs.update(job_id, stage="done", file="")
            elif completed:
                jobs.update(job_id, stage="done", state="done", file="")
            jobs.release(job_id)

    def _get_file_row(self, doc_id: str) -> dict[str, Any] | None:
        """读取 files 单行（增量快筛用）。"""
        row = self._db.execute(
            "SELECT size, mtime_ns, sha256, deleted_at FROM files WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
        if row is None:
            return None
        return {"size": row[0], "mtime_ns": row[1], "sha256": row[2], "deleted_at": row[3]}

    def _touch_file(self, doc_id: str, mtime_ns: int, sha256: str) -> None:
        """mtime 变了但内容没变：只更新 mtime_ns + sha256（§7.2）。"""
        self._db.execute(
            "UPDATE files SET mtime_ns = ?, sha256 = ? WHERE doc_id = ?",
            (mtime_ns, sha256, doc_id),
        )

    def _soft_delete_missing(self, root_id: str, seen_rel_paths: set[str]) -> int:
        """把该 root 下本次扫描未出现的文件软删（files/chunks.deleted_at + 清 fts/vec）。"""
        rows = self._db.execute(
            "SELECT doc_id, rel_path FROM files WHERE root_id = ? AND deleted_at IS NULL",
            (root_id,),
        ).fetchall()
        now = now_string()
        removed = 0
        for doc_id, rel_path in rows:
            if rel_path in seen_rel_paths:
                continue
            self._db.execute("BEGIN")
            try:
                self._db.execute("UPDATE files SET deleted_at = ? WHERE doc_id = ?", (now, doc_id))
                chunk_ids = [
                    row[0]
                    for row in self._db.execute(
                        "SELECT chunk_id FROM chunks WHERE doc_id = ? AND deleted_at IS NULL",
                        (doc_id,),
                    ).fetchall()
                ]
                for cid in chunk_ids:
                    self._db.execute(
                        "UPDATE chunks SET deleted_at = ? WHERE chunk_id = ?", (now, cid)
                    )
                    self._db.execute("DELETE FROM fts_chunks WHERE chunk_id = ?", (cid,))
                self._delete_doc_vectors(chunk_ids)
                self._db.execute("COMMIT")
                removed += 1
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return removed

    def _replace_document(
        self,
        doc_id: str,
        root_id: str,
        rel_path: str,
        abs_path: str,
        ext: str,
        size: int,
        mtime_ns: int,
        blocks: list[Any],
        vectors: dict[str, bytes] | None = None,
        sha256: str | None = None,
    ) -> None:
        """文件元数据 + 结构块 + FTS + 向量在一个事务内替换（可重复索引）。"""
        old_ids = [
            row[0]
            for row in self._db.execute(
                "SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc_id,)
            ).fetchall()
        ]
        self._db.execute("BEGIN")
        try:
            self._db.execute(
                """INSERT INTO files
                     (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, sha256, indexed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(doc_id) DO UPDATE SET
                     root_id = excluded.root_id,
                     rel_path = excluded.rel_path,
                     abs_path = excluded.abs_path,
                     ext = excluded.ext,
                     size = excluded.size,
                     mtime_ns = excluded.mtime_ns,
                     sha256 = excluded.sha256,
                     indexed_at = excluded.indexed_at,
                     deleted_at = NULL""",
                (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, sha256, now_string()),
            )
            for cid in old_ids:
                self._db.execute("DELETE FROM fts_chunks WHERE chunk_id = ?", (cid,))
            self._delete_doc_vectors(old_ids)
            self._db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))

            created = now_string()
            for block in blocks:
                if block.is_empty():
                    continue
                chunk_id = dispatch.chunk_id_for(
                    rel_path, block.locator, block.start_off, block.end_off
                )
                self._db.execute(
                    """INSERT INTO chunks
                         (chunk_id, doc_id, locator, title_path,
                          start_off, end_off, text, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        chunk_id,
                        doc_id,
                        block.locator,
                        block.title_path,
                        block.start_off,
                        block.end_off,
                        block.text,
                        created,
                    ),
                )
                self._db.execute(
                    "INSERT INTO fts_chunks (chunk_id, text) VALUES (?, ?)",
                    (chunk_id, _fts_text(block.text)),
                )
            if vectors and self.vec_enabled:
                for cid, blob in vectors.items():
                    self._db.execute(
                        "INSERT INTO vec_chunks (chunk_id, embedding) VALUES (?, ?)",
                        (cid, blob),
                    )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def _collect(
        self, roots: Iterable[RootSpec], jobs: JobRegistry, job_id: str
    ) -> tuple[list[tuple[RootSpec, Path]], dict[str, bool]]:
        """收集候选文件；第二个返回值标记每个 root 是否"完整遍历"。

        遍历不完整的 root（子目录不可读/被占用）**禁止软删**：否则会把仅因
        权限/占用读不到的文件误判为已删除（P2-2 复查发现，§7.2 安全规则）。
        """
        out: list[tuple[RootSpec, Path]] = []
        walk_ok: dict[str, bool] = {}
        for root in roots:
            base = Path(root.path)
            if not base.exists():
                jobs.add_reason(job_id, f"根目录不存在: {root.display_name or base.name}")
                walk_ok[root.id] = False
                continue
            if base.is_file():
                self._check_file(root, base, jobs, job_id, out)
                walk_ok[root.id] = True
                continue
            errors: list[OSError] = []

            for dirpath, dirnames, filenames in os.walk(
                base, onerror=partial(_record_walk_error, errors)
            ):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES]
                for name in filenames:
                    self._check_file(root, Path(dirpath) / name, jobs, job_id, out)
            if errors:
                walk_ok[root.id] = False
                jobs.add_reason(
                    job_id,
                    f"目录遍历不完整（{len(errors)} 处不可读），跳过删除检查: "
                    f"{root.display_name or base.name}",
                )
            else:
                walk_ok[root.id] = True
        return out, walk_ok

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
        if kind in ("text", "doc", "audio", "image"):
            out.append((root, path))
            return
        jobs.update(job_id, skipped=_get_int(jobs, job_id, "skipped") + 1)
        jobs.add_reason(job_id, f"不在白名单 {rel}（{path.suffix or '无扩展名'}）")

    # ---- 检索：两路候选（融合在 rag/retriever） ---------------------------
    def vector_search(
        self,
        query_vec: list[float],
        root_ids: list[str],
        limit: int,
        min_similarity: float,
    ) -> list[dict[str, Any]]:
        """向量 KNN 候选（按余弦相似度过滤），vec 不可用/无向量时返回空。"""
        if not self.vec_enabled:
            return []
        # 带根过滤时多取一些，过滤后仍尽量接近 limit
        k = min(limit * 4 if root_ids else limit, 256)
        try:
            rows = self._db.execute(
                "SELECT chunk_id, distance FROM vec_chunks WHERE embedding MATCH ? AND k = ?",
                (pack_vector(query_vec), k),
            ).fetchall()
        except sqlite3.OperationalError:
            return []

        by_id = {
            cid: 1.0 - float(distance)
            for cid, distance in rows
            if distance is not None and 1.0 - float(distance) >= min_similarity
        }
        if not by_id:
            return []
        candidates = self._chunk_metadata(list(by_id), root_ids)
        out: list[dict[str, Any]] = []
        for cand in candidates:
            cand["score"] = by_id[cand["chunk_id"]]
            out.append(cand)
        out.sort(key=lambda c: c["score"], reverse=True)
        return out[:limit]

    def keyword_search(
        self, terms: set[str], root_ids: list[str], limit: int
    ) -> list[dict[str, Any]]:
        """FTS5 BM25 候选 + 覆盖率守卫（宁缺毋滥，§7.4）。"""
        quoted = " OR ".join(f'"{t}"' for t in sorted(terms)[:64])
        if not quoted:
            return []
        total_chars = sum(len(t) for t in terms) or 1
        params: list[Any] = [quoted]
        sql = (
            "SELECT c.chunk_id, c.locator, c.title_path, c.text, "
            "f.root_id, f.rel_path, f.abs_path, bm25(fts_chunks) AS rank "
            "FROM fts_chunks "
            "JOIN chunks c ON c.chunk_id = fts_chunks.chunk_id "
            "JOIN files f ON f.doc_id = c.doc_id "
            "WHERE fts_chunks MATCH ? AND f.deleted_at IS NULL "
            "AND c.deleted_at IS NULL"
        )  # noqa: S608 —— 拼接的只是占位符序列，值经参数绑定
        if root_ids:
            placeholders = ",".join("?" for _ in root_ids)
            sql += f" AND f.root_id IN ({placeholders})"
            params.extend(root_ids)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)

        rows = self._db.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for chunk_id, locator, title_path, text, root_id, rel_path, abs_path, rank in rows:
            matched = sum(len(t) for t in terms if t in text)
            if matched / total_chars < MIN_COVERAGE:
                continue
            pos = -1
            for term in sorted(terms, key=len, reverse=True):
                pos = text.find(term)
                if pos >= 0:
                    break
            out.append(
                {
                    "chunk_id": chunk_id,
                    "locator": locator,
                    "title_path": title_path,
                    "text": text,
                    "root_id": root_id,
                    "rel_path": rel_path,
                    "abs_path": abs_path,
                    "snippet": _snippet(text, max(pos, 0)),
                    "score": -float(rank),
                }
            )
        return out

    def _chunk_metadata(self, chunk_ids: list[str], root_ids: list[str]) -> list[dict[str, Any]]:
        """按 chunk_id 批量取块元数据（过滤已删除与根授权）。"""
        placeholders = ",".join("?" for _ in chunk_ids)
        params: list[Any] = list(chunk_ids)
        sql = (
            "SELECT c.chunk_id, c.locator, c.title_path, c.text, "  # noqa: S608 —— 占位符序列拼接，值经参数绑定
            "f.root_id, f.rel_path, f.abs_path "
            "FROM chunks c JOIN files f ON f.doc_id = c.doc_id "
            f"WHERE c.chunk_id IN ({placeholders}) "
            "AND f.deleted_at IS NULL AND c.deleted_at IS NULL"
        )
        if root_ids:
            ph = ",".join("?" for _ in root_ids)
            sql += f" AND f.root_id IN ({ph})"
            params.extend(root_ids)
        rows = self._db.execute(sql, params).fetchall()
        return [
            {
                "chunk_id": chunk_id,
                "locator": locator,
                "title_path": title_path,
                "text": text,
                "root_id": root_id,
                "rel_path": rel_path,
                "abs_path": abs_path,
                "snippet": _snippet(text, 0),
            }
            for chunk_id, locator, title_path, text, root_id, rel_path, abs_path in rows
        ]

    def compact(self) -> dict[str, int]:
        """清理软删的 files/chunks 并 VACUUM（§7.2 / S-13）。幂等，无软删时跳过 VACUUM。"""
        with self._lock:
            chunk_ids = [
                row[0]
                for row in self._db.execute(
                    "SELECT chunk_id FROM chunks WHERE deleted_at IS NOT NULL"
                ).fetchall()
            ]
            files_purged = int(
                self._db.execute(
                    "SELECT COUNT(*) FROM files WHERE deleted_at IS NOT NULL"
                ).fetchone()[0]
            )
            if not chunk_ids and files_purged == 0:
                return {"chunks_purged": 0, "files_purged": 0}
            self._db.execute("BEGIN")
            try:
                for cid in chunk_ids:
                    self._db.execute("DELETE FROM fts_chunks WHERE chunk_id = ?", (cid,))
                self._delete_doc_vectors(chunk_ids)
                self._db.execute("DELETE FROM chunks WHERE deleted_at IS NOT NULL")
                self._db.execute("DELETE FROM files WHERE deleted_at IS NOT NULL")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("VACUUM")
        return {"chunks_purged": len(chunk_ids), "files_purged": files_purged}

    def stats(self) -> dict[str, int]:
        with self._lock:
            files = self._db.execute(
                "SELECT COUNT(*) FROM files WHERE deleted_at IS NULL"
            ).fetchone()[0]
            chunks = self._db.execute(
                "SELECT COUNT(*) FROM chunks WHERE deleted_at IS NULL"
            ).fetchone()[0]
            vectors = 0
            if self.vec_enabled:
                try:
                    vectors = int(self._db.execute("SELECT COUNT(*) FROM vec_chunks").fetchone()[0])
                except sqlite3.OperationalError:
                    vectors = 0
        return {"files": int(files), "chunks": int(chunks), "vectors": vectors}


def _load_vec_extension(conn: sqlite3.Connection) -> bool:
    """加载 sqlite-vec 扩展；失败不影响启动（FTS 兜底）。"""
    try:
        # sqlite-vec 暂无类型标注（py.typed 缺失）
        import sqlite_vec  # type: ignore[import-untyped]

        conn.enable_load_extension(True)
        try:
            conn.load_extension(sqlite_vec.loadable_path())
        finally:
            conn.enable_load_extension(False)
        return True
    except Exception:
        return False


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

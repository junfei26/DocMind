"""P2-2 增量/删除/冲突/取消单测（工作单 §6.2 八条用例）。

用假 encoder 统计 embed 调用次数；不用真实模型（§8.4-28 允许 unit mock）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from docmind.errors import E_CONFLICT, DocMindError
from docmind.index.store import IndexStore, JobRegistry, RootSpec
from docmind.rag.retriever import Retriever


class CountingEncoder:
    """确定性假 encoder：记录 embed 调用次数与批大小。"""

    def __init__(self) -> None:
        self.calls = 0
        self.embedded = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.embedded += len(texts)
        import math

        def vec(text: str) -> list[float]:
            raw = [1.0 if ch in text else 0.0 for ch in "甲乙丙"]
            norm = math.sqrt(sum(x * x for x in raw)) or 1.0
            normalized = [x / norm for x in raw]
            return normalized + [0.0] * (512 - len(normalized))

        return [vec(t) for t in texts]


def _make_corpus(tmp_path: Path, n: int = 3) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for i in range(n):
        body = f"第{i}个文件的正文内容，用于增量测试。"
        (corpus / f"doc{i}.txt").write_text(body, encoding="utf-8")
    return corpus


def _scan(store: IndexStore, jobs: JobRegistry, job_id: str, corpus: Path) -> None:
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, job_id)
    job = jobs.get(job_id)
    assert job is not None and job["state"] == "done", f"job 状态异常: {job}"


def _new_store(tmp_path: Path, encoder: Any) -> tuple[IndexStore, JobRegistry]:
    store = IndexStore(tmp_path / "data", encoder=encoder)
    return store, store.jobs if hasattr(store, "jobs") else JobRegistry()


# ---- 1) 二次扫描全部未变 ------------------------------------------------------
def test_second_scan_all_unchanged_zero_embed(tmp_path: Path) -> None:
    """验收 §6.2-1：unchanged == 文件数、indexed == 0、embed 调用 0 次。"""
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 3)

    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)
    assert jobs.get("job-1")["indexed"] == 3
    calls_after_first = encoder.calls

    jobs.create("job-2")
    _scan(store, jobs, "job-2", corpus)
    job2 = jobs.get("job-2")
    assert job2["unchanged"] == 3
    assert job2["indexed"] == 0
    assert encoder.calls == calls_after_first, "二次扫描不得调用嵌入模型"


# ---- 2) 改内容：只重建该文件 --------------------------------------------------
def test_content_change_rebuilds_only_that_file(tmp_path: Path) -> None:
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 3)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)
    old_ids = {row[0] for row in store._db.execute("SELECT chunk_id FROM chunks").fetchall()}

    new_body = "doc1 的内容已经完全变了，违约金按 1% 计算。"
    (corpus / "doc1.txt").write_text(new_body, encoding="utf-8")
    jobs.create("job-2")  # job-1 已在首次扫描后释放登记
    _scan(store, jobs, "job-2", corpus)
    job2 = jobs.get("job-2")
    assert job2["indexed"] == 1, f"仅变更文件应重建: {job2}"
    assert job2["unchanged"] == 2
    new_ids = {row[0] for row in store._db.execute("SELECT chunk_id FROM chunks").fetchall()}
    assert new_ids != old_ids, "重建后 chunk_id 应有变化"


# ---- 3) 只 touch（mtime 变、内容不变）----------------------------------------
def test_touch_only_does_not_rebuild(tmp_path: Path) -> None:
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 2)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)
    calls_after_first = encoder.calls

    # mtime 前移 1 小时（内容不变）
    target = corpus / "doc0.txt"
    stat = target.stat()
    import os

    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 3600 * 1_000_000_000))

    jobs.create("job-2")
    _scan(store, jobs, "job-2", corpus)
    job2 = jobs.get("job-2")
    assert job2["unchanged"] == 2, f"sha256 相同应判 unchanged: {job2}"
    assert job2["indexed"] == 0
    assert encoder.calls == calls_after_first


# ---- 4) 删除文件：软删 + 检索不到 --------------------------------------------
def test_deleted_file_is_soft_deleted(tmp_path: Path) -> None:
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 3)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)

    (corpus / "doc1.txt").unlink()
    jobs.create("job-2")
    _scan(store, jobs, "job-2", corpus)

    rows = store._db.execute(
        "SELECT f.deleted_at, c.deleted_at FROM files f LEFT JOIN chunks c "
        "ON c.doc_id = f.doc_id WHERE f.rel_path = 'doc1.txt'"
    ).fetchall()
    assert rows, "doc1 的 files 行应存在（软删不物理删除）"
    assert all(r[0] is not None for r in rows), "files.deleted_at 应有值"
    assert all(r[1] is not None for r in rows), "chunks.deleted_at 应有值"

    citations = Retriever(store, CountingEncoder()).search("增量测试", ["r1"], 5)
    assert all(
        not c["rel_path"].endswith("doc1.txt") for c in citations
    ), "软删文件不得出现在检索结果"


# ---- 5) root 不存在：不删除任何行 --------------------------------------------
def test_missing_root_does_not_delete(tmp_path: Path) -> None:
    """真实场景：同一个 root（r1）的路径消失（移动硬盘拔掉）→ 已有索引必须保留。"""
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 3)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)
    before = store._db.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL").fetchone()[0]

    import shutil

    shutil.rmtree(corpus)

    jobs.create("job-2", ["r1"])
    jobs.register_roots("job-2")
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-2")

    after = store._db.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL").fetchone()[0]
    assert after == before, "root 不可读时绝不软删"
    reasons = " ".join(jobs.get("job-2")["reasons"])
    assert "根目录不存在" in reasons


def test_incomplete_walk_skips_soft_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """子目录不可读（os.walk onerror）时遍历不完整，必须跳过软删（P2-2 复查）。"""
    from docmind.index import store as store_mod

    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 3)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)
    before = store._db.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL").fetchone()[0]

    def fake_walk(base: Path, onerror: Any = None, **_kwargs: Any) -> Any:
        if onerror is not None:
            onerror(PermissionError(13, "denied", str(base)))
        return iter(())

    monkeypatch.setattr(store_mod.os, "walk", fake_walk)
    jobs.create("job-2", ["r1"])
    jobs.register_roots("job-2")
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-2")

    after = store._db.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL").fetchone()[0]
    assert after == before, "遍历不完整时绝不软删"
    reasons = " ".join(jobs.get("job-2")["reasons"])
    assert "遍历不完整" in reasons


# ---- 6) 并发同 root → E_CONFLICT ---------------------------------------------
def test_same_root_conflict(tmp_path: Path) -> None:
    jobs = JobRegistry()
    jobs.create("job-1", ["root-a"])
    jobs.register_roots("job-1")

    jobs.create("job-2", ["root-a"])
    with pytest.raises(DocMindError) as excinfo:
        jobs.register_roots("job-2")
    assert excinfo.value.code == E_CONFLICT

    # 第一个结束后（释放登记）可再次启动
    jobs.release("job-1")
    jobs.register_roots("job-2")


# ---- 7) 取消：处理到一半置 cancelled -----------------------------------------
def test_cancel_mid_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 30)  # 30 个文件，逐文件检查点可观测

    jobs.create("job-1", ["r1"])
    jobs.register_roots("job-1")

    from docmind.ingest import dispatch

    real_parse = dispatch.parse_blocks
    state = {"count": 0}

    def counting_parse(path: Path, context: Any = None) -> list:
        result = real_parse(path, context)
        state["count"] += 1
        if state["count"] == 5:
            jobs.cancel("job-1")  # 第 5 个文件解析完即取消
        return result

    monkeypatch.setattr(dispatch, "parse_blocks", counting_parse)

    import time

    started = time.time()
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-1")
    elapsed = time.time() - started

    job = jobs.get("job-1")
    assert job["state"] == "cancelled", f"取消后 state 应为 cancelled: {job['state']}"
    assert job["cancelled"] is True
    assert elapsed < 5.0, f"取消应在 5s 内结束（实际 {elapsed:.1f}s）"
    assert 0 < job["indexed"] < 30, f"已完成部分保留（实际 {job['indexed']}）"
    # root 登记必须释放：可再次启动
    jobs.register_roots("job-1")
    monkeypatch.undo()


# ---- 8) 取消幂等 -------------------------------------------------------------
def test_cancel_is_idempotent(tmp_path: Path) -> None:
    encoder = CountingEncoder()
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    corpus = _make_corpus(tmp_path, 2)
    jobs.create("job-1")
    _scan(store, jobs, "job-1", corpus)  # done

    assert jobs.cancel("job-1") == "done", "对 done job 取消应幂等返回 done"
    assert jobs.get("job-1")["state"] == "done"

    jobs.create("job-2", ["r1"])
    jobs.register_roots("job-2")
    assert jobs.cancel("job-2") == "cancelled"
    assert jobs.cancel("job-2") == "cancelled", "重复取消幂等"


# ---- 9) 0003 迁移可在旧库上升级且保留数据 ------------------------------------
def test_migration_0003_upgrades_existing_db(tmp_path: Path) -> None:
    import shutil
    import sqlite3

    from docmind.index import store as store_mod
    from docmind.index.migrate import apply_migrations

    migrations = Path(store_mod.__file__).parent / "migrations"
    old_dir = tmp_path / "old-migrations"
    old_dir.mkdir()
    for name in ("0001_init.sql", "0002_vec_chunks.sql"):
        shutil.copy(migrations / name, old_dir / name)

    data = tmp_path / "data"
    db_path = data / "index" / "index.db"
    db_path.parent.mkdir(parents=True)

    conn = sqlite3.connect(str(db_path), isolation_level=None)
    apply_migrations(conn, old_dir, on_skip=lambda _name, _exc: None)  # 0002 无 vec 扩展则跳过
    conn.execute(
        "INSERT INTO files (doc_id, root_id, rel_path, abs_path, ext, size, mtime_ns, indexed_at) "
        "VALUES ('d1','r1','a.txt','D:/a.txt','.txt',1,1,'2026-11-28T00:00:00.000Z')"
    )
    conn.execute(
        "INSERT INTO chunks "
        "(chunk_id, doc_id, locator, title_path, start_off, end_off, text, created_at) "
        "VALUES ('c1','d1','line:1','a.txt',0,1,'x','2026-11-28T00:00:00.000Z')"
    )
    conn.close()

    store = IndexStore(data)  # 打开时应用 0003
    try:
        columns = [row[1] for row in store._db.execute("PRAGMA table_info(chunks)").fetchall()]
        assert "deleted_at" in columns, "0003 应给 chunks 增加 deleted_at"
        row = store._db.execute("SELECT deleted_at FROM chunks WHERE chunk_id='c1'").fetchone()
        assert row is not None and row[0] is None, "旧数据必须保留且 deleted_at 为 NULL"
    finally:
        store.close()
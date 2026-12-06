"""S-13：/v1/index/compact 的存储层验收。"""

from __future__ import annotations

from pathlib import Path

from docmind.index.store import IndexStore, JobRegistry, RootSpec


def _scan(store: IndexStore, jobs: JobRegistry, job_id: str, corpus: Path) -> None:
    jobs.create(job_id)
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, job_id)


def test_compact_purges_soft_deleted_rows_and_is_idempotent(tmp_path: Path) -> None:
    store = IndexStore(tmp_path / "data")
    jobs = JobRegistry()
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.txt").write_text("alpha 合同", encoding="utf-8")
    (corpus / "b.txt").write_text("beta 合同", encoding="utf-8")

    _scan(store, jobs, "j1", corpus)
    assert store.stats()["files"] == 2

    (corpus / "a.txt").unlink()
    _scan(store, jobs, "j2", corpus)
    # 软删：files 不再计数，但行还在（compact 前）
    assert store.stats()["files"] == 1
    assert store.stats()["chunks"] == 1
    soft_deleted = store._db.execute(
        "SELECT COUNT(*) FROM files WHERE deleted_at IS NOT NULL"
    ).fetchone()[0]
    assert soft_deleted == 1

    result = store.compact()
    assert result["files_purged"] == 1
    assert result["chunks_purged"] >= 1
    # 行被物理删除，剩余数据可正常检索
    assert (
        store._db.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NOT NULL").fetchone()[0]
        == 0
    )
    assert (
        store._db.execute("SELECT COUNT(*) FROM chunks WHERE deleted_at IS NOT NULL").fetchone()[0]
        == 0
    )
    assert store.stats()["files"] == 1
    assert store.keyword_search({"beta"}, [], 5), "compact 后剩余文件仍可检索"

    # 幂等：没有软删数据时 0/0，且不执行 VACUUM
    assert store.compact() == {"chunks_purged": 0, "files_purged": 0}
    store.close()

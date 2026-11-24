"""文档/索引层的单元测试：元数据落 SQLite（P0-2），全文缓存沿用目录。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from docmind.index.store import IndexStore, JobRegistry, RootSpec, doc_id_for, extract_terms


def _make_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "合同.txt").write_text(
        "采购合同\n第三条 违约责任\n违约金按合同总额的 0.5%/日 计算。\n", encoding="utf-8"
    )
    (corpus / "notes.md").write_text("# 会议纪要\n讨论了交付时间。\n", encoding="utf-8")
    (corpus / "binary.bin").write_bytes(b"\x00\x01\x02")
    return corpus


def test_extract_terms_handles_chinese_bigrams() -> None:
    terms = extract_terms("违约金比例是多少？")
    assert "违约" in terms
    assert "约金" in terms


def test_migration_creates_all_tables(tmp_path: Path) -> None:
    store = IndexStore(tmp_path / "data")
    try:
        conn = sqlite3.connect(str(store.db_path))
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            assert {"schema_migrations", "files", "chunks", "fts_chunks"} <= tables
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            ).fetchone()[0]
            assert version == 1
        finally:
            conn.close()
    finally:
        store.close()


def test_scan_and_search_returns_citation(tmp_path: Path) -> None:
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
    try:
        jobs = JobRegistry()
        jobs.create("job-1")

        store.scan([RootSpec(id="r1", path=str(corpus), display_name="corpus")], jobs, "job-1")

        job = jobs.get("job-1")
        assert job is not None
        assert job["state"] == "done"
        assert job["indexed"] == 2
        assert job["skipped"] >= 1

        citations = store.search("违约金比例", ["r1"], 5)
        assert citations, "应命中合同内容"
        first = citations[0]
        assert first["display_name"] == "合同.txt"
        assert "违约金" in first["snippet"]
        assert first["abs_path"].endswith("合同.txt")
        assert first["locator"].startswith("line:")
        assert first["chunk_id"].startswith(doc_id_for("r1", "合同.txt"))
    finally:
        store.close()


def test_reopen_keeps_index(tmp_path: Path) -> None:
    """重启后元数据不丢（P0-2 验收）：关闭后再打开，stats 与检索结果保持一致。"""
    corpus = _make_corpus(tmp_path)
    data_dir = tmp_path / "data"

    store = IndexStore(data_dir)
    jobs = JobRegistry()
    jobs.create("job-1")
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-1")
    assert store.stats() == {"files": 2}
    store.close()

    reopened = IndexStore(data_dir)
    try:
        assert reopened.stats() == {"files": 2}
        citations = reopened.search("违约金比例", ["r1"], 5)
        assert citations
        assert citations[0]["display_name"] == "合同.txt"
    finally:
        reopened.close()


def test_legacy_index_json_imported(tmp_path: Path) -> None:
    """M0 的 index.json + 文本缓存必须能无损导入 index.db。"""
    data_dir = tmp_path / "data"
    index_dir = data_dir / "index"
    text_dir = index_dir / "text"
    text_dir.mkdir(parents=True)

    doc_id = doc_id_for("r1", "合同.txt")
    text = "第三条 违约责任\n违约金按合同总额的 0.5%/日 计算。\n"
    (text_dir / f"{doc_id}.txt").write_text(text, encoding="utf-8")
    (index_dir / "index.json").write_text(
        json.dumps(
            {
                "version": 1,
                "files": {
                    doc_id: {
                        "root_id": "r1",
                        "rel_path": "合同.txt",
                        "abs_path": str(tmp_path / "corpus" / "合同.txt"),
                        "display_name": "合同.txt",
                        "ext": ".txt",
                        "size": 123,
                        "mtime": 1766000000.0,
                        "chars": len(text),
                        "encoding": "utf-8",
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    store = IndexStore(data_dir)
    try:
        assert store.stats() == {"files": 1}
        citations = store.search("违约金比例", ["r1"], 5)
        assert citations
        assert citations[0]["rel_path"] == "合同.txt"
    finally:
        store.close()


def test_search_without_hit_is_empty(tmp_path: Path) -> None:
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
    try:
        jobs = JobRegistry()
        jobs.create("job-2")
        store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-2")

        assert store.search("完全不存在的主题zzz", ["r1"], 5) == []
    finally:
        store.close()


def test_low_coverage_jaccard_guard_rejects_partial_overlap(tmp_path: Path) -> None:
    """只碰巧共享两三个字（如「时间」）不应算命中，否则会给出误导性引用。"""
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
    try:
        jobs = JobRegistry()
        jobs.create("job-3")
        store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-3")

        assert store.search("火星殖民计划的时间表是什么", ["r1"], 5) == []
    finally:
        store.close()

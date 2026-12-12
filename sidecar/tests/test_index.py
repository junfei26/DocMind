"""文档/索引层的单元测试：元数据落 SQLite（P0-2），全文缓存沿用目录。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from docmind.index.store import IndexStore, JobRegistry, RootSpec, doc_id_for, extract_terms
from docmind.rag.retriever import Retriever

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "testdata" / "docs"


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
            assert version >= 2, "0002 vec_chunks 迁移应已应用（sqlite-vec 可用时）"
        finally:
            conn.close()
    finally:
        store.close()


def test_scan_skips_file_over_max_size(tmp_path: Path) -> None:
    """§7.2：超过 max_file_mb 的文件应 skipped，不读取/不解析。"""
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "big.txt").write_bytes(b"x" * (2 * 1024 * 1024))
    store = IndexStore(tmp_path / "data")
    try:
        jobs = JobRegistry()
        jobs.create("job-big")
        store.scan(
            [RootSpec(id="r1", path=str(corpus), display_name="corpus")],
            jobs,
            "job-big",
            max_file_mb=1,
        )
        job = jobs.get("job-big")
        assert job is not None
        assert job["state"] == "done"
        assert job["indexed"] == 0
        assert job["skipped"] == 1
        assert job["failed"] == 0
        assert any("超过大小上限" in reason for reason in job["reasons"])
        assert store.stats()["files"] == 0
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

        citations = Retriever(store).search("违约金比例", ["r1"], 5)
        assert citations, "应命中合同内容"
        first = citations[0]
        assert first["display_name"] == "合同.txt"
        assert "违约金" in first["snippet"]
        assert first["abs_path"].endswith("合同.txt")
        assert first["locator"].startswith("line:")
        # §7.3：chunk_id = sha1(rel|locator|start|end)，可复现
        assert len(first["chunk_id"]) == 40 and int(first["chunk_id"], 16) >= 0
    finally:
        store.close()


def test_scan_real_corpus_covers_four_document_types(tmp_path: Path) -> None:
    """P1-1 验收：真实 testdata 语料（pdf/docx/xlsx/pptx + 文本）全部可索引、可引用。"""
    import os

    from docmind.ingest.audio_model import get_audio_model

    audio = get_audio_model(tmp_path / "data", None)
    name = audio.model_name()
    roots = [os.environ["DOCMIND_MODELS_DIR"]] if os.environ.get("DOCMIND_MODELS_DIR") else []
    has_model = any(
        (Path(base) / "whisper" / f"ggml-{name}.bin").exists()
        for base in [*roots, str(tmp_path / "data")]
    )
    if not has_model:
        pytest.skip(
            f"whisper 模型 ggml-{name}.bin 未下载，音频文件会 failed；先跑 scripts/fetch-models.ps1"
        )

    store = IndexStore(tmp_path / "data")
    try:
        jobs = JobRegistry()
        jobs.create("job-real")
        store.scan([RootSpec(id="r1", path=str(DOCS), display_name="docs")], jobs, "job-real")

        job = jobs.get("job-real")
        assert job is not None
        assert job["state"] == "done"
        assert job["failed"] == 0, f"解析失败项: {job['reasons']}"
        assert job["indexed"] >= 6, f"至少索引 6 个文件，实际 {job['indexed']}"

        stats = store.stats()
        assert stats["files"] >= 6
        assert stats["chunks"] >= stats["files"]

        citations = Retriever(store).search("违约金比例", ["r1"], 5)
        rel_paths = [c["rel_path"] for c in citations]
        assert any(p.endswith("采购合同.txt") for p in rel_paths)
        assert any(p.endswith("采购合同.docx") for p in rel_paths), "docx 违约金条款应命中"
        for cite in citations:
            assert cite["title_path"], "每条引用带 title_path"
            assert Path(cite["abs_path"]).exists(), "abs_path 真实存在"
        docx_cite = next(c for c in citations if c["rel_path"].endswith(".docx"))
        assert docx_cite["locator"].startswith("para:")

        sheet_cite = next(
            (
                c
                for c in Retriever(store).search("服务器单价", ["r1"], 5)
                if c["rel_path"].endswith(".xlsx")
            ),
            None,
        )
        assert sheet_cite is not None, "xlsx 应可命中"
        assert sheet_cite["locator"].startswith("sheet:S")

        slide_cite = next(
            (
                c
                for c in Retriever(store).search("测试环境资源紧张", ["r1"], 5)
                if c["rel_path"].endswith(".pptx")
            ),
            None,
        )
        assert slide_cite is not None, "pptx 应可命中"
        assert slide_cite["locator"] == "slide:2"

        page_cite = next(
            (
                c
                for c in Retriever(store).search("penalty clause", ["r1"], 5)
                if c["rel_path"].endswith(".pdf")
            ),
            None,
        )
        assert page_cite is not None, "pdf 应可命中"
        assert page_cite["locator"] == "p2"

        # S-8：中文 PDF（ToUnicode 提取）在索引层可检索、可引用
        cn_cite = next(
            (
                c
                for c in Retriever(store).search("合同编号", ["r1"], 8)
                if c["rel_path"].endswith("采购合同-中文.pdf")
            ),
            None,
        )
        assert cn_cite is not None, "中文 PDF 应可命中"
        assert cn_cite["locator"] == "p1"
        assert "违约金" in cn_cite["snippet"], "引用片段应是中文原文"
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
    assert store.stats()["files"] == 2
    store.close()

    reopened = IndexStore(data_dir)
    try:
        assert reopened.stats()["files"] == 2
        citations = Retriever(reopened).search("违约金比例", ["r1"], 5)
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
        assert store.stats()["files"] == 1
        assert store.stats()["chunks"] == 1, "旧全文缓存应转为单个 line:1 块"
        citations = Retriever(store).search("违约金比例", ["r1"], 5)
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

        assert Retriever(store).search("完全不存在的主题zzz", ["r1"], 5) == []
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

        assert Retriever(store).search("火星殖民计划的时间表是什么", ["r1"], 5) == []
    finally:
        store.close()


def test_scan_chunk_options_change_chunk_count(tmp_path: Path) -> None:
    """POST /v1/index 的 options（来自 config.rag）必须真的影响切块结果。"""
    target = DOCS / "采购合同.txt"

    narrow_store = IndexStore(tmp_path / "narrow")
    jobs = JobRegistry()
    jobs.create("j1")
    try:
        narrow_store.scan([RootSpec(id="r1", path=str(target))], jobs, "j1", 64, 8)
        narrow = narrow_store.stats()["chunks"]
    finally:
        narrow_store.close()

    wide_store = IndexStore(tmp_path / "wide")
    jobs2 = JobRegistry()
    jobs2.create("j2")
    try:
        wide_store.scan([RootSpec(id="r1", path=str(target))], jobs2, "j2", 512, 64)
        wide = wide_store.stats()["chunks"]
    finally:
        wide_store.close()

    assert narrow > wide, f"chunk_size=64 应切出更多块（{narrow} vs {wide}）"


def test_scan_injects_cancel_check_and_ingest_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-5 修复：取消检查接 JobRegistry 状态，ingest 限制随 options 进入 IngestContext。"""
    from docmind.ingest import dispatch
    from docmind.ingest.blocks import Block

    captured: dict[str, object] = {}

    def fake_parse(path: Path, context: object | None = None) -> list[Block]:
        captured["context"] = context
        return [Block(locator="line:1", title_path=path.name, text="hello", start_off=0, end_off=5)]

    monkeypatch.setattr(dispatch, "parse_blocks", fake_parse)

    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_text("hello", encoding="utf-8")

    store = IndexStore(tmp_path / "data")
    jobs = JobRegistry()
    jobs.create("j-cancel")
    try:
        store.scan(
            [RootSpec(id="r1", path=str(root))],
            jobs,
            "j-cancel",
            max_file_mb=12,
            audio_max_minutes=34,
        )
    finally:
        store.close()

    context = captured["context"]
    assert context is not None
    assert context.max_file_mb == 12
    assert context.audio_max_minutes == 34
    assert context.should_cancel is not None
    assert context.should_cancel() is False, "任务未取消时不应中断"

    jobs.update("j-cancel", state="cancelled")
    assert context.should_cancel() is True, "任务标记 cancelled 后解析器必须能感知"

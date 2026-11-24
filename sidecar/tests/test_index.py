"""文档/索引层的单元测试：只依赖标准库。"""

from __future__ import annotations

from pathlib import Path

from docmind.index.store import IndexStore, JobRegistry, RootSpec, extract_terms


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


def test_scan_and_search_returns_citation(tmp_path: Path) -> None:
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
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


def test_search_without_hit_is_empty(tmp_path: Path) -> None:
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
    jobs = JobRegistry()
    jobs.create("job-2")
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-2")

    assert store.search("完全不存在的主题zzz", ["r1"], 5) == []


def test_low_coverage_jaccard_guard_rejects_partial_overlap(tmp_path: Path) -> None:
    """只碰巧共享两三个字（如「时间」）不应算命中，否则会给出误导性引用。"""
    corpus = _make_corpus(tmp_path)
    store = IndexStore(tmp_path / "data")
    jobs = JobRegistry()
    jobs.create("job-3")
    store.scan([RootSpec(id="r1", path=str(corpus))], jobs, "job-3")

    assert store.search("火星殖民计划的时间表是什么", ["r1"], 5) == []

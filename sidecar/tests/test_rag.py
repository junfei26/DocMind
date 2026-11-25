"""rag 层单测：RRF 融合、两路检索回退、引用契约（P1-2 验收）。"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from docmind.index.store import IndexStore, JobRegistry, RootSpec, extract_terms
from docmind.rag.fusion import rrf_fuse
from docmind.rag.retriever import Retriever

DOCS = Path(__file__).resolve().parents[2] / "testdata" / "docs"


class NullEncoder:
    """不可用模型替身：embed 恒为 None → 向量路为空，FTS 兜底（P1-2 验收场景）。"""

    state = "not_loaded"

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        return None


class HashEncoder:
    """确定性词袋替身：向量 = 词表中的 bigram 是否出现（归一化）。

    unit 测试允许替身（§8.4-28 只禁集成测试造假）；真实模型路径由
    test_real_model（模型已缓存才跑）覆盖。
    """

    def __init__(self, vocab: list[str]) -> None:
        self.vocab = vocab
        self.calls = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1

        def vec(text: str) -> list[float]:
            raw = [1.0 if term in text else 0.0 for term in self.vocab]
            norm = math.sqrt(sum(x * x for x in raw)) or 1.0
            # vec_chunks 固定 512 维：词表维度归一化后补零
            normalized = [x / norm for x in raw]
            return normalized + [0.0] * (512 - len(normalized))

        return [vec(t) for t in texts]


def test_rrf_fuse_merges_rankings() -> None:
    fused = rrf_fuse([["a", "b", "c"], ["b", "d", "a"]], k=60)
    # b：1/62 + 1/61；a：1/61 + 1/63 → b > a；c 只在一路垫底
    assert fused["b"] > fused["a"] > fused["c"]


def _make_store(tmp_path: Path, encoder: Any) -> tuple[IndexStore, JobRegistry]:
    store = IndexStore(tmp_path / "data", encoder=encoder)
    jobs = JobRegistry()
    jobs.create("job-1")
    store.scan([RootSpec(id="r1", path=str(DOCS))], jobs, "job-1")
    job = jobs.get("job-1")
    assert job is not None and job["state"] == "done", f"索引失败: {job and job['reasons']}"
    return store, jobs


def test_fts_still_works_when_vector_search_is_empty(tmp_path: Path) -> None:
    """P1-2 验收：向量检索为空（模型不可用）时 FTS5 仍能出结果。"""
    store, _ = _make_store(tmp_path, NullEncoder())
    retriever = Retriever(store, NullEncoder())
    citations = retriever.search("违约金比例", ["r1"], 5)
    assert citations, "FTS 兜底应出结果"
    assert citations[0]["score"] <= 1.0
    rel_paths = [c["rel_path"] for c in citations]
    assert any(p.endswith("采购合同.txt") for p in rel_paths)


def test_vector_and_fts_fuse_via_rrf(tmp_path: Path) -> None:
    """向量路命中时与 FTS 融合；引用 chunk_id 可在库中查到（§7.4）。"""
    encoder = HashEncoder(["违约", "约金", "火星", "殖民"])
    store, _ = _make_store(tmp_path, encoder)
    assert store.stats()["vectors"] > 0, "向量应已写入 vec_chunks"

    # 向量缓存：同 chunk_id 二次索引不重算
    jobs = JobRegistry()
    jobs.create("job-2")
    calls_before = encoder.calls
    store.scan([RootSpec(id="r1", path=str(DOCS))], jobs, "job-2")
    assert encoder.calls == calls_before, "同 chunk_id 不应重复嵌入"

    retriever = Retriever(store, encoder)
    citations = retriever.search("违约金比例", ["r1"], 5)
    assert citations, "融合后应出结果"
    top = citations[0]
    assert top["score"] <= 1.0
    # 引用的 chunk 必须真实存在于 index.db（§7.4 冒烟断言）
    row = store._db.execute(
        "SELECT 1 FROM chunks WHERE chunk_id = ?", (top["chunk_id"],)
    ).fetchone()
    assert row, "chunk_id 必须能在 index.db 查到"


def test_no_hit_guard_filters_weak_matches(tmp_path: Path) -> None:
    """覆盖率守卫：只碰巧共享两三个字的问题应判无命中（§7.4）。"""
    store, _ = _make_store(tmp_path, NullEncoder())
    retriever = Retriever(store, NullEncoder())
    assert retriever.search("火星殖民计划的时间表", ["r1"], 5) == []
    # 完全无关的英文词也不该出结果
    assert retriever.search("quantum teleportation", ["r1"], 5) == []


def test_root_filter_scopes_results(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path, NullEncoder())
    retriever = Retriever(store, NullEncoder())
    assert retriever.search("违约金比例", ["不存在的根"], 5) == []


def test_empty_keyword_question_raises(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path, NullEncoder())
    retriever = Retriever(store, NullEncoder())
    import pytest

    from docmind.errors import E_NOT_FOUND, DocMindError

    with pytest.raises(DocMindError) as excinfo:
        retriever.search("!!!", ["r1"], 5)
    assert excinfo.value.code == E_NOT_FOUND


def test_extract_terms_bigram_baseline() -> None:
    assert "违约" in extract_terms("违约金比例")
    assert "约金" in extract_terms("违约金比例")


class RecordingStore:
    """记录 min_similarity 参数，验证 config.rag.min_score 是否真的传到向量检索。"""

    def __init__(self) -> None:
        self.min_similarity: float | None = None

    def vector_search(
        self, qvec: list[float], root_ids: list[str], limit: int, min_similarity: float
    ) -> list[dict[str, Any]]:
        self.min_similarity = min_similarity
        return []

    def keyword_search(
        self, terms: set[str], root_ids: list[str], limit: int
    ) -> list[dict[str, Any]]:
        return []


def test_retriever_passes_min_score_from_config() -> None:
    """min_score 不再是硬编码常量（此前 retriever 忽略 config，P1-2 遗留问题）。"""
    store = RecordingStore()
    retriever = Retriever(store, HashEncoder(["违约金"]))  # type: ignore[arg-type]
    retriever.search("违约金比例", ["r1"], 5, min_score=0.77)
    assert store.min_similarity == 0.77


def test_format_context_respects_max_tokens_budget() -> None:
    """max_context_tokens 必须裁剪上下文（§7.5 上下文预算）。"""
    from docmind.rag.citation import format_context

    citations = [
        {
            "index": i,
            "display_name": "合同.txt",
            "locator": f"line:{i}",
            "snippet": "违约金按合同总额的 0.5%/日 计算。" * 20,
        }
        for i in range(1, 6)
    ]
    ctx = format_context(citations, max_tokens=50)
    assert "[1]" in ctx, "至少保留第一条，避免上下文为空"
    assert "[5]" not in ctx, "超出预算的条目应被裁掉"

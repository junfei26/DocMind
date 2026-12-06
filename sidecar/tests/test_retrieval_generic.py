"""S-12 后续：总结类泛化问句的检索回退。"""

from __future__ import annotations

from typing import Any

from docmind.rag.retriever import Retriever, has_content_terms, is_generic_question


def _cand(cid: str, rel_path: str, score: float) -> dict[str, Any]:
    return {
        "chunk_id": cid,
        "root_id": "r1",
        "rel_path": rel_path,
        "abs_path": f"D:/docs/{rel_path}",
        "locator": "line:1",
        "title_path": rel_path,
        "snippet": f"{rel_path} 片段",
        "score": score,
    }


class FakeStore:
    def __init__(self, pool: list[dict[str, Any]]) -> None:
        self.pool = pool
        self.vector_calls: list[float] = []
        self.fts_calls = 0

    def vector_search(
        self, query_vec: list[float], root_ids: list[str], limit: int, min_similarity: float
    ) -> list[dict[str, Any]]:
        self.vector_calls.append(min_similarity)
        return [c for c in self.pool if float(c["score"]) >= min_similarity]

    def keyword_search(
        self, terms: set[str], root_ids: list[str], limit: int
    ) -> list[dict[str, Any]]:
        self.fts_calls += 1
        return []


class FakeEncoder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


def test_is_generic_question_detects_summary_intents() -> None:
    assert is_generic_question("这里面讲了什么")
    assert is_generic_question("这个文件主要讲了什么")
    assert is_generic_question("帮我总结一下")
    assert is_generic_question("合同里讲了什么")
    assert is_generic_question("这里面的主要内容是什么")
    # 内容型问题不能被泛化回退
    assert not is_generic_question("合同里的违约金比例是多少")
    assert not is_generic_question("有哪些风险")
    assert not is_generic_question("火星殖民计划的时间表是什么")


def test_has_content_terms_distinguishes_summary_from_topic() -> None:
    assert not has_content_terms("这个文件主要讲了什么")
    assert not has_content_terms("帮我总结一下")
    assert not has_content_terms("这里面的主要内容是什么")
    assert has_content_terms("合同里讲了什么")
    assert has_content_terms("合同里的违约金比例是多少")


def test_generic_question_diversifies_files() -> None:
    store = FakeStore(
        [
            _cand("a1", "a.md", 0.45),
            _cand("a2", "a.md", 0.44),
            _cand("b1", "b.txt", 0.40),
            _cand("c1", "c.pdf", 0.35),
            _cand("d1", "d.docx", 0.20),
        ]
    )
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    cites = retriever.search("这个文件主要讲了什么", [], 3, min_score=0.5)

    assert [c["rel_path"] for c in cites] == ["a.md", "b.txt", "c.pdf"]
    # 泛化问句直接走 0.0 全量池，不先被常规 0.5 的 a.md 独占
    assert store.vector_calls == [0.0]


def test_generic_question_respects_floor() -> None:
    store = FakeStore([_cand("a1", "a.md", 0.20)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    assert retriever.search("帮我总结一下", [], 5, min_score=0.5) == []
    assert store.vector_calls == [0.0, 0.5]


def test_generic_marker_with_content_terms_uses_normal_first() -> None:
    store = FakeStore([_cand("c1", "contract.md", 0.6)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    cites = retriever.search("合同里讲了什么", [], 3, min_score=0.5)

    assert [c["rel_path"] for c in cites] == ["contract.md"]
    # 有内容词时先走 0.5 常规检索，不直接走 0.0 全库泛化
    assert store.vector_calls == [0.5]


def test_generic_marker_with_modality_does_not_escape_to_all_files() -> None:
    # “图片里写了什么”含泛化标记，但模态明确：没有图片候选时应 no_hit，而不是拿文本凑数
    store = FakeStore([_cand("n1", "notes.md", 0.40)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    assert retriever.search("图片里写了什么", [], 5, min_score=0.5) == []
    assert store.vector_calls == [0.5, 0.0]

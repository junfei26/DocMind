"""S-12：模态回退检索单测（不依赖真实模型/OCR）。

常规两路为空、问题点名图片/音频时，只在该模态文件的向量候选中回退；
未点名模态的无关问题仍必须 no_hit。
"""

from __future__ import annotations

from typing import Any

from docmind.rag.retriever import Retriever, modality_exts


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


def test_modality_exts_recognizes_image_and_audio() -> None:
    assert ".png" in modality_exts("图片里写了什么")
    assert ".mp3" in modality_exts("音频里说了什么")
    assert modality_exts("火星殖民计划的时间表是什么") == frozenset()


def test_natural_image_question_falls_back_to_image_only() -> None:
    # 常规阈值 0.5 下列表为空（两张图都低于阈值），回退时只保留图片
    store = FakeStore([_cand("txt", "notes.md", 0.47), _cand("png", "sample.png", 0.42)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    cites = retriever.search("图片里写了什么", [], 5, min_score=0.5)

    assert [c["rel_path"] for c in cites] == ["sample.png"]
    assert cites[0]["score"] == 0.42
    # 常规阈值 0.5 仍先跑一次，回退时用 0.0 取全量池
    assert store.vector_calls == [0.5, 0.0]


def test_natural_audio_question_filters_out_text_candidates() -> None:
    store = FakeStore(
        [
            _cand("txt", "notes.md", 0.47),
            _cand("mp3", "sample.mp3", 0.589),
            _cand("png", "sample.png", 0.42),
        ]
    )
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    cites = retriever.search("音频里说了什么", [], 5, min_score=0.5)

    assert [c["rel_path"] for c in cites] == ["sample.mp3"]


def test_unrelated_question_without_modality_stays_no_hit() -> None:
    store = FakeStore([_cand("png", "sample.png", 0.42)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    assert retriever.search("火星殖民计划的时间表是什么", [], 5, min_score=0.5) == []


def test_modality_fallback_respects_floor() -> None:
    store = FakeStore([_cand("png", "sample.png", 0.15)])
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    assert retriever.search("图片里写了什么", [], 5, min_score=0.5) == []


def test_normal_hits_do_not_trigger_fallback() -> None:
    store = FakeStore([])

    def keyword_search(terms: set[str], root_ids: list[str], limit: int) -> list[dict[str, Any]]:
        store.fts_calls += 1
        return [_cand("txt", "notes.md", 0.8)]

    store.keyword_search = keyword_search  # type: ignore[method-assign]
    retriever = Retriever(store, FakeEncoder())  # type: ignore[arg-type]

    cites = retriever.search("违约金比例是多少", [], 5, min_score=0.5)

    assert [c["rel_path"] for c in cites] == ["notes.md"]
    assert store.vector_calls == [0.5], "正常命中后不应再走 0.0 回退"

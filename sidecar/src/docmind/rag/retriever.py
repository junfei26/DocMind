"""检索编排：向量 + 关键词两路候选 → RRF 融合 → 引用列表（§2.3 / §7.4）。"""

from __future__ import annotations

from typing import Any

from ..errors import E_NOT_FOUND, DocMindError
from ..index.store import IndexStore, extract_terms
from .citation import build_citations
from .fusion import rrf_fuse

MIN_SIMILARITY = 0.5  # 兜底值：config.rag.min_score 缺省时才使用（§11-D）


class Retriever:
    """无状态检索器；融合逻辑在此，候选来自 IndexStore 两路查询。"""

    def __init__(self, store: IndexStore, encoder: Any | None = None) -> None:
        self.store = store
        self.encoder = encoder

    def search(
        self,
        question: str,
        root_ids: list[str],
        top_k: int,
        min_score: float = MIN_SIMILARITY,
    ) -> list[dict[str, Any]]:
        terms = extract_terms(question)
        if not terms:
            raise DocMindError(E_NOT_FOUND, "问题里没有可检索的关键词")
        limit = max(1, top_k)

        # 1) 向量路：模型就绪才走；不可用/无向量时自然为空（FTS 兜底，P1-2 验收）
        vec_candidates: list[dict[str, Any]] = []
        if self.encoder is not None:
            qvec = self.encoder.embed([question])
            if qvec:
                vec_candidates = self.store.vector_search(
                    qvec[0], root_ids, limit, min_similarity=min_score
                )

        # 2) 关键词路：FTS5 BM25 + 覆盖率守卫
        fts_candidates = self.store.keyword_search(terms, root_ids, limit)

        # 3) RRF 融合（各路内部已按相关度排序）
        rankings = [
            [c["chunk_id"] for c in vec_candidates],
            [c["chunk_id"] for c in fts_candidates],
        ]
        fused = rrf_fuse([r for r in rankings if r])
        if not fused:
            return []

        by_id = {c["chunk_id"]: c for c in (*vec_candidates, *fts_candidates)}
        ordered_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)[:limit]
        max_score = fused[ordered_ids[0]] or 1.0
        candidates: list[dict[str, Any]] = []
        for cid in ordered_ids:
            cand = dict(by_id[cid])
            cand["score"] = fused[cid] / max_score
            candidates.append(cand)
        return build_citations(candidates)

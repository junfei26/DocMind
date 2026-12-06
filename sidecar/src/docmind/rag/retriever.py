"""检索编排：向量 + 关键词两路候选 → RRF 融合 → 引用列表（§2.3 / §7.4）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import E_NOT_FOUND, DocMindError
from ..index.store import IndexStore, extract_terms
from .citation import build_citations
from .fusion import rrf_fuse

MIN_SIMILARITY = 0.5  # 兜底值：config.rag.min_score 缺省时才使用（§11-D）
# S-12：自然问句（"图片里写了什么"）的向量相似度常低于 min_score，但用户明确
# 点名了模态；常规两路为空时只在该模态文件里回退，且保留 0.2 下限避免乱答。
MODALITY_FLOOR = 0.2
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".m4a"})
IMAGE_WORDS = ("图片", "图像", "照片", "截图", "图里", "图上", "图中", "画面")
AUDIO_WORDS = ("音频", "录音", "语音", "声音", "听力")


def modality_exts(question: str) -> frozenset[str]:
    """问题里明确提到的文件模态（扩展名集合）；未提到返回空集（S-12）。"""
    lowered = question.lower()
    exts: set[str] = set()
    if any(word in lowered for word in IMAGE_WORDS):
        exts |= IMAGE_EXTS
    if any(word in lowered for word in AUDIO_WORDS):
        exts |= AUDIO_EXTS
    return frozenset(exts)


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
            return self._modality_fallback(question, root_ids, limit, min_score)

        by_id = {c["chunk_id"]: c for c in (*vec_candidates, *fts_candidates)}
        ordered_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)[:limit]
        max_score = fused[ordered_ids[0]] or 1.0
        candidates: list[dict[str, Any]] = []
        for cid in ordered_ids:
            cand = dict(by_id[cid])
            cand["score"] = fused[cid] / max_score
            candidates.append(cand)
        citations = build_citations(candidates)
        if citations:
            return citations
        return self._modality_fallback(question, root_ids, limit, min_score)

    def _modality_fallback(
        self, question: str, root_ids: list[str], limit: int, min_score: float
    ) -> list[dict[str, Any]]:
        """S-12：问题点名模态但常规检索为空时，只在该模态文件里取向量候选。"""
        exts = modality_exts(question)
        if not exts or self.encoder is None:
            return []
        qvec = self.encoder.embed([question])
        if not qvec:
            return []
        # min_similarity=0 取全量池，再按模态 + 下限过滤；不改变常规检索的阈值。
        pool = self.store.vector_search(qvec[0], root_ids, max(limit * 8, 32), min_similarity=0.0)
        picked = [
            cand
            for cand in pool
            if Path(str(cand.get("rel_path", ""))).suffix.lower() in exts
            and float(cand.get("score", 0.0)) >= MODALITY_FLOOR
        ]
        picked.sort(key=lambda cand: float(cand["score"]), reverse=True)
        return build_citations(picked[:limit])

"""检索编排：向量 + 关键词两路候选 → RRF 融合 → 引用列表（§2.3 / §7.4）。"""

from __future__ import annotations

import re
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
# S-12 后续：总结/概括类问句没有稳定内容词，常规 strict 检索会被单个高分文件占满；
# 识别到强总结意图时，直接在选中 root 内做多文件多样性回退。
GENERIC_FLOOR = 0.25
GENERIC_MARKERS = (
    "讲了什么",
    "说了什么",
    "写了什么",
    "讲的是什么",
    "说的是什么",
    "写的是什么",
    "讲了啥",
    "说了啥",
    "写了啥",
    "都讲了什么",
    "都说了什么",
    "主要内容",
    "大概内容",
    "大致内容",
    "全文内容",
    "文档内容",
    "文件内容",
    "主要讲",
    "主要说",
    "主要写",
    "总结",
    "概括",
    "归纳",
)
# 用于判断“泛化问句里还有没有内容词”；只做检测，不改写用户问题。
GENERIC_STRIP = (
    "这个文件",
    "这份文件",
    "这个文档",
    "这份文档",
    "这里面",
    "这里",
    "里面",
    "其中",
    "全文内容",
    "文档内容",
    "文件内容",
    "主要内容",
    "大概内容",
    "大致内容",
    "讲了什么",
    "说了什么",
    "写了什么",
    "讲的是什么",
    "说的是什么",
    "写的是什么",
    "讲了啥",
    "说了啥",
    "写了啥",
    "都讲了什么",
    "都说了什么",
    "主要讲",
    "主要说",
    "主要写",
    "总结",
    "概括",
    "归纳",
    "帮我",
    "帮忙",
    "一下",
    "请问",
    "请",
    "哪些",
    "什么",
    "啥",
    "怎么",
    "如何",
    "内容",
    "主要",
    "大概",
    "大致",
    "文件",
    "文档",
    "资料",
    "材料",
    "这里",
    "里",
    "这",
    "那",
    "个",
    "些",
    "的",
    "了",
    "是",
    "有",
    "都",
    "我",
    "你",
    "它",
    "吗",
    "呢",
    "吧",
    "啊",
)
_CONTENT_RE = re.compile(r"[\u4e00-\u9fff]+|[a-z0-9_]{2,}")
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".m4a"})
IMAGE_WORDS = ("图片", "图像", "照片", "截图", "图里", "图上", "图中", "画面")
AUDIO_WORDS = ("音频", "录音", "语音", "声音", "听力")


def is_generic_question(question: str) -> bool:
    """是否“总结/讲了什么”类泛化问句（S-12 后续）。"""
    lowered = question.lower()
    return any(marker in lowered for marker in GENERIC_MARKERS)


def has_content_terms(question: str) -> bool:
    """泛化问句里是否仍带内容词（如「合同里讲了什么」的“合同”）。"""
    stripped = question.lower()
    for phrase in sorted(GENERIC_STRIP, key=len, reverse=True):
        stripped = stripped.replace(phrase, " ")
    return any(token.strip() for token in _CONTENT_RE.findall(stripped))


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
        generic_tried = False
        # 无内容词的强总结意图：先做多文件多样性回退，避免被单个 >min_score 的文件独占引用。
        # 有内容词（如「合同里讲了什么」）仍先走常规检索，不把总结退化成全库。
        if (
            is_generic_question(question)
            and not modality_exts(question)
            and not has_content_terms(question)
        ):
            generic_tried = True
            citations = self._generic_fallback(question, root_ids, limit)
            if citations:
                return citations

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
            return self._fallback(question, root_ids, limit, min_score, generic_tried)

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
        return self._fallback(question, root_ids, limit, min_score, generic_tried)

    def _fallback(
        self,
        question: str,
        root_ids: list[str],
        limit: int,
        min_score: float,
        generic_tried: bool,
    ) -> list[dict[str, Any]]:
        """常规检索为空时的兜底：模态优先；泛化问句只走一次多样性回退。"""
        if modality_exts(question):
            return self._modality_fallback(question, root_ids, limit, min_score)
        if is_generic_question(question) and not generic_tried:
            return self._generic_fallback(question, root_ids, limit)
        return []

    def _generic_fallback(
        self, question: str, root_ids: list[str], limit: int
    ) -> list[dict[str, Any]]:
        """S-12 后续：总结类问句按文件多样性取向量候选，避免只引用一个文件。"""
        if self.encoder is None:
            return []
        qvec = self.encoder.embed([question])
        if not qvec:
            return []
        pool = self.store.vector_search(qvec[0], root_ids, max(limit * 8, 48), min_similarity=0.0)
        candidates = [cand for cand in pool if float(cand.get("score", 0.0)) >= GENERIC_FLOOR]
        candidates.sort(key=lambda cand: float(cand["score"]), reverse=True)
        if not candidates:
            return []

        picked: list[dict[str, Any]] = []
        seen_files: set[str] = set()
        seen_chunks: set[str] = set()
        # 第一轮：每个文件先取最高分 chunk，保证总结覆盖多个文件。
        for cand in candidates:
            rel_path = str(cand.get("rel_path", ""))
            chunk_id = str(cand["chunk_id"])
            if rel_path in seen_files or chunk_id in seen_chunks:
                continue
            picked.append(cand)
            seen_files.add(rel_path)
            seen_chunks.add(chunk_id)
            if len(picked) >= limit:
                break
        # 第二轮：文件数不足时，用剩余高分 chunk 补满。
        for cand in candidates:
            if len(picked) >= limit:
                break
            chunk_id = str(cand["chunk_id"])
            if chunk_id in seen_chunks:
                continue
            picked.append(cand)
            seen_chunks.add(chunk_id)
        return build_citations(picked[:limit])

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

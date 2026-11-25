"""引用构建（AGENTS.md §7.4）：编号 → citation 的映射由后端生成。

发给 LLM 的 prompt 只包含 别名 + locator（abs_path 绝不进 prompt，§8.2-14）；
abs_path 只在本地 JSON 中流转用于"打开/定位"。
"""

from __future__ import annotations

from typing import Any


def build_citations(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把检索候选转成 §7.4 引用结构，index 从 1 开始（即模型角标 [n]）。"""
    citations: list[dict[str, Any]] = []
    for i, cand in enumerate(candidates, start=1):
        citations.append(
            {
                "index": i,
                "chunk_id": cand["chunk_id"],
                "root_id": cand["root_id"],
                "rel_path": cand["rel_path"],
                "abs_path": cand["abs_path"],
                "display_name": cand["abs_path"].replace("\\", "/").rsplit("/", 1)[-1],
                "locator": cand["locator"],
                "title_path": cand["title_path"],
                "snippet": cand["snippet"],
                "score": round(min(cand.get("score", 0.0), 1.0), 3),
            }
        )
    return citations


def format_context(
    citations: list[dict[str, Any]], max_tokens: int = 6000
) -> str:
    """prompt 上下文：[n] 文件别名 · locator + 片段（无 abs_path）。

    max_tokens 来自 config.rag.max_context_tokens（§7.5 上下文预算）；
    超出预算时从低分（尾部）开始丢弃，至少保留 1 条。
    """
    from ..chunking.tokenizer import count_tokens

    lines: list[str] = []
    used = 0
    for cite in citations:
        entry = [
            f"[{cite['index']}] {cite['display_name']} · {cite['locator']}",
            cite["snippet"],
            "",
        ]
        block = "\n".join(entry)
        cost = count_tokens(block)
        if lines and used + cost > max_tokens:
            break
        lines.extend(entry)
        used += cost
    return "\n".join(lines).rstrip()

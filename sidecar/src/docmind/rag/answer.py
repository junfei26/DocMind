"""答案组装（M0：检索摘要，不调用大模型）。

M1 用 LLM 生成回答，但引用映射仍由后端生成（AGENTS.md §7.4）。
"""

from __future__ import annotations

from typing import Any

NO_HIT_TEXT = "未在所选文件中找到相关内容。"
M0_NOTICE = "M0 说明：以上为本地关键词检索摘要，尚未接入大模型；接入后此处为模型生成的回答。"


def build_answer(question: str, citations: list[dict[str, Any]]) -> tuple[str, bool]:
    """返回 (回答正文, 是否无命中)。"""
    if not citations:
        return NO_HIT_TEXT, True

    lines: list[str] = [
        f"在已选文件中找到 {len(citations)} 处与「{question.strip()}」相关的内容：",
        "",
    ]
    for cite in citations:
        lines.append(f"[{cite['index']}] {cite['display_name']} · {cite['locator']}")
        lines.append(f"「{cite['snippet']}」")
        lines.append("")
    lines.append("——")
    lines.append(M0_NOTICE)
    return "\n".join(lines), False


def stream_pieces(text: str, size: int = 24) -> list[str]:
    """把整段回答切成小块，模拟流式输出（前端按 seq 拼接）。"""
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]

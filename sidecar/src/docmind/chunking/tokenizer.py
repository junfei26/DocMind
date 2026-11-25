"""轻量 tokenizer：把文本切成带字符区间的 token（切块预算用）。

这是启发式近似（CJK 单字计 1、拉丁连续串计 1），只用于确定切块边界与
chunk_id 的稳定性；真正送入嵌入模型的文本由模型自带 tokenizer 处理。
确定性是硬要求：同一文本两次 tokenize 结果必须完全一致（§7.3 chunk_id 可复现）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# CJK 统一表意文字 + 扩展A（常用汉字区间）
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
# 连续拉丁字母/数字/下划线记一个 token
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")


@dataclass(frozen=True)
class Token:
    """一个 token 及其在原文中的字符区间 [start, end)。"""

    start: int
    end: int


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    for match in _WORD_RE.finditer(text):
        tokens.append(Token(match.start(), match.end()))
    for match in _CJK_RE.finditer(text):
        tokens.append(Token(match.start(), match.end()))
    tokens.sort(key=lambda t: (t.start, t.end))
    return tokens


def count_tokens(text: str) -> int:
    return len(tokenize(text))

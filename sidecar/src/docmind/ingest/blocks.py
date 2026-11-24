"""解析块模型：所有解析器的统一输出（AGENTS.md §7.3）。

chunk_id 用 sha1(rel_path|locator|start|end)，同一文件重复索引必须得到相同 id。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    """一个结构块：locator 在原文中定位，title_path 提供可读上下文。"""

    locator: str            # p12 / para12 / sheet:S1!r1:r30 / slide:7 / line:N
    title_path: str         # 如 "采购合同 > 第三条 违约责任"
    text: str
    start_off: int = 0      # 块内文本偏移；纯文本类为相对整个文件的字符偏移
    end_off: int = 0

    def is_empty(self) -> bool:
        return not self.text.strip()


def chunk_id_for(rel_path: str, locator: str, start_off: int, end_off: int) -> str:
    """§7.3：sha1(rel_path|locator|start|end)，稳定可复现（非加密用途）。"""
    raw = f"{rel_path}|{locator}|{start_off}|{end_off}".encode()
    return hashlib.sha1(raw).hexdigest()  # noqa: S324

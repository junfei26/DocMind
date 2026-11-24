"""轻量 ID 生成：UUIDv7 风格（时间有序），与 Go 侧保持同构。"""

from __future__ import annotations

import os
import time
import uuid


def new_id() -> str:
    """生成 UUIDv7；Python 3.14 已原生支持，低版本退化为 uuid4。"""
    try:
        return str(uuid.uuid7())  # type: ignore[attr-defined]
    except AttributeError:
        millis = int(time.time() * 1000)
        rand = int.from_bytes(os.urandom(10), "big")
        value = (millis << 80) | (0x7 << 76) | (rand & ((1 << 76) - 1))
        return str(uuid.UUID(int=value))

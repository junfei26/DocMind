"""HTTP 层的共享类型（避免 routes 与 server 循环 import）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable


@dataclass
class RequestContext:
    """一次请求的上下文。body 已解析为 dict，params 来自路径占位符。"""

    method: str
    path: str
    params: dict[str, str]
    body: dict[str, Any]
    trace_id: str
    state: Any = None


@dataclass
class SseStream:
    """把事件流交给 HTTP 层逐条写出的包装。"""

    events: Iterable[dict[str, Any]] = field(default_factory=list)


# 路由： (method, pattern, handler)；pattern 内 `{name}` 为路径参数
Route = tuple[str, str, Callable[[RequestContext], Any]]

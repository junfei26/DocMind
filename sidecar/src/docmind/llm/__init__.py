"""LLM 接入：OpenAI 兼容 SSE 流式客户端（P1-3）。"""

from .client import stream_chat

__all__ = ["stream_chat"]

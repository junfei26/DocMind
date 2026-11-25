"""OpenAI 兼容 /chat/completions 流式客户端（AGENTS.md §2.3 / §5.4）。

- 只对"流开始前"的可重试失败做退避重试（最多 2 次，0.5s×2^n + jitter）；
- **一旦开始输出，任何失败都不重试**，直接抛出，由路由层转成 SSE error 事件；
- 所有出站请求显式 timeout；错误一律映射到 §5.2 错误码，禁止把 str(e) 当文案。
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator
from typing import Any

from ..errors import (
    E_LLM_RATE_LIMIT,
    E_LLM_TIMEOUT,
    E_LLM_UNAUTHORIZED,
    E_LLM_UPSTREAM,
    DocMindError,
)

MAX_ATTEMPTS = 3  # 1 次首发 + 最多 2 次重试
_RETRYABLE = {E_LLM_RATE_LIMIT, E_LLM_TIMEOUT, E_LLM_UPSTREAM}


def _error_for_status(status: int) -> DocMindError:
    if status in (401, 403):
        return DocMindError(E_LLM_UNAUTHORIZED, "LLM 鉴权失败", hint="请打开设置检查 API Key")
    if status == 429:
        return DocMindError(E_LLM_RATE_LIMIT, "LLM 供应商限流")
    if status == 408:
        return DocMindError(E_LLM_TIMEOUT, "LLM 上游超时")
    return DocMindError(E_LLM_UPSTREAM, "LLM 上游不可用")


async def stream_chat(
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 2048,
    timeout_seconds: int = 120,
    api_key: str = "",
) -> AsyncIterator[str]:
    """流式拉取回答增量；连接/HTTP 错误按 §5.4 重试，流开始后不重试。

    httpx 懒加载：引擎冷启动（握手）不 import 重型依赖。
    """
    import httpx  # 延迟导入，见 docstring

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    for attempt in range(MAX_ATTEMPTS):
        stream_started = False
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_seconds)
            ) as client, client.stream(
                "POST", url, json=payload, headers=headers
            ) as resp:
                if resp.status_code != 200:
                    await resp.aread()
                    raise _error_for_status(resp.status_code)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        return
                    event = json.loads(data)
                    if event.get("error"):
                        # 上游在流内报告错误：已开始输出，不重试
                        stream_started = True
                        raise DocMindError(E_LLM_UPSTREAM, "LLM 流式响应中断")
                    choices = event.get("choices") or [{}]
                    delta = (choices[0] or {}).get("delta") or {}
                    text = delta.get("content")
                    if text:
                        stream_started = True
                        yield text
            return
        except DocMindError as exc:
            if stream_started or exc.code not in _RETRYABLE:
                raise
            if attempt == MAX_ATTEMPTS - 1:
                raise
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            err = (
                DocMindError(E_LLM_TIMEOUT, "LLM 上游超时")
                if isinstance(exc, httpx.TimeoutException)
                else DocMindError(E_LLM_UPSTREAM, "LLM 上游不可用")
            )
            if stream_started or attempt == MAX_ATTEMPTS - 1:
                raise err from exc
        await asyncio.sleep(0.5 * (2**attempt) + random.random() * 0.1)  # noqa: S311 —— 抖动非加密用途

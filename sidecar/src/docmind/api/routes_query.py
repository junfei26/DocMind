"""问答接口：POST /v1/query，SSE 流式返回。

P1-3：配置 llm 时走 RAG → OpenAI 兼容流式回答（模型只输出 [n] 角标，引用映射
由后端生成）；未配置时回退 M0 本地检索摘要（done.m0=true）。
无命中直接返回固定话术，不调用 LLM（§7.4）。
流开始后的 LLM 失败不重试，转成 SSE `error` 事件（§5.4）。
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..errors import E_INPUT_INVALID, DocMindError
from ..llm.client import stream_chat
from ..rag.answer import build_answer, stream_pieces
from ..rag.citation import format_context
from ..rag.prompt import build_answer_prompt
from ..rag.retriever import Retriever
from ..schemas import QueryRequest
from ..state import AppState

router = APIRouter()

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _error_event(exc: DocMindError, trace_id: str) -> dict[str, Any]:
    envelope = exc.to_envelope(trace_id)
    return {"type": "error", "error": envelope["error"]}


@router.post("/v1/query", response_class=StreamingResponse)
async def query(request: Request, body: QueryRequest) -> StreamingResponse:
    state: AppState = request.app.state.docmind
    question = body.question.strip()
    if not question:
        raise DocMindError(E_INPUT_INVALID, "问题不能为空")

    # 检索涉及 sqlite 与模型推理，放线程池避免阻塞事件循环（§7.6）
    retriever = Retriever(state.index, state.encoder)
    citations = await run_in_threadpool(
        retriever.search, question, body.root_ids, body.top_k, body.rag.min_score
    )
    no_hit = not citations
    use_llm = body.llm is not None and not no_hit

    if no_hit:
        # 无命中：固定话术 + 空引用，不调用 LLM（§7.4）
        def no_hit_gen() -> Iterator[str]:
            yield _sse({"type": "status", "message": "检索完成，未找到相关内容"})
            yield _sse({"type": "delta", "text": "未在所选文件中找到相关内容。"})
            yield _sse({"type": "citations", "citations": []})
            yield _sse(
                {
                    "type": "done",
                    "finish_reason": "stop",
                    "no_hit": True,
                    "m0": body.llm is None,
                }
            )

        state.logger.info(
            "问答完成（无命中）",
            extra={"extra_fields": {"trace_id": body.trace_id, "no_hit": True}},
        )
        return StreamingResponse(no_hit_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    if not use_llm or body.llm is None:
        # M0 回退：本地检索摘要
        answer, _ = build_answer(question, citations)

        def summary_gen() -> Iterator[str]:
            yield _sse({"type": "status", "message": "检索完成，正在整理"})
            for piece in stream_pieces(answer):
                yield _sse({"type": "delta", "text": piece})
                time.sleep(0.012)
            yield _sse({"type": "citations", "citations": citations})
            yield _sse(
                {"type": "done", "finish_reason": "stop", "no_hit": False, "m0": True}
            )

        state.logger.info(
            "问答完成（本地摘要）",
            extra={"extra_fields": {"trace_id": body.trace_id, "citations": len(citations)}},
        )
        return StreamingResponse(
            summary_gen(), media_type="text/event-stream", headers=_SSE_HEADERS
        )

    # LLM 流式：先发引用（映射由后端生成），再逐字转发模型输出
    llm = body.llm
    api_key = request.headers.get("X-LLM-Key", "")
    messages = [
        {
            "role": "user",
            "content": build_answer_prompt(
                question, format_context(citations, body.rag.max_context_tokens)
            ),
        }
    ]

    async def llm_gen() -> AsyncIterator[str]:
        yield _sse({"type": "status", "message": "正在生成回答"})
        yield _sse({"type": "citations", "citations": citations})
        try:
            async for text in stream_chat(
                base_url=llm.base_url,
                model=llm.model,
                messages=messages,
                temperature=llm.temperature,
                max_tokens=llm.max_tokens,
                timeout_seconds=llm.timeout_seconds,
                api_key=api_key,
            ):
                yield _sse({"type": "delta", "text": text})
        except DocMindError as exc:
            # 流开始后不重试（§5.4）；错误转 SSE 事件，前端提供"重试"按钮
            yield _sse(_error_event(exc, body.trace_id))
            return
        yield _sse({"type": "done", "finish_reason": "stop", "no_hit": False})

    state.logger.info(
        "问答完成（LLM）",
        extra={"extra_fields": {"trace_id": body.trace_id, "citations": len(citations)}},
    )
    return StreamingResponse(llm_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

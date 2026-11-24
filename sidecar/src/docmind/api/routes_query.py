"""问答接口：POST /v1/query，SSE 流式返回。"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..errors import E_INPUT_INVALID, DocMindError
from ..rag.answer import build_answer, stream_pieces
from ..schemas import QueryRequest
from ..state import AppState

router = APIRouter()

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/v1/query", response_class=StreamingResponse)
async def query(request: Request, body: QueryRequest) -> StreamingResponse:
    state: AppState = request.app.state.docmind
    question = body.question.strip()
    if not question:
        raise DocMindError(E_INPUT_INVALID, "问题不能为空")

    # 检索涉及 sqlite 连接与文件 IO，放线程池避免阻塞事件循环（AGENTS.md §7.6）
    citations = await run_in_threadpool(state.index.search, question, body.root_ids, body.top_k)
    answer, no_hit = build_answer(question, citations)
    pieces = stream_pieces(answer)

    def gen() -> Iterator[str]:
        yield _sse({"type": "status", "message": "检索完成，正在整理"})
        for piece in pieces:
            yield _sse({"type": "delta", "text": piece})
            time.sleep(0.012)
        yield _sse({"type": "citations", "citations": citations})
        yield _sse({"type": "done", "finish_reason": "stop", "no_hit": no_hit, "m0": True})

    state.logger.info(
        "问答完成",
        extra={
            "extra_fields": {
                "trace_id": body.trace_id,
                "citations": len(citations),
                "no_hit": no_hit,
            }
        },
    )
    return StreamingResponse(gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

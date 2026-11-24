"""问答接口：POST /v1/query，SSE 流式返回。"""

from __future__ import annotations

import time

from ..errors import E_INPUT_INVALID, DocMindError
from ..http_types import RequestContext, SseStream
from ..rag.answer import build_answer, stream_pieces


def query(ctx: RequestContext) -> SseStream:
    state = ctx.state
    question = str(ctx.body.get("question") or "").strip()
    if not question:
        raise DocMindError(E_INPUT_INVALID, "问题不能为空")

    root_ids = [str(x) for x in (ctx.body.get("root_ids") or [])]
    try:
        top_k = int(ctx.body.get("top_k") or 8)
    except (TypeError, ValueError):
        top_k = 8

    citations = state.index.search(question, root_ids, top_k)
    answer, no_hit = build_answer(question, citations)
    pieces = stream_pieces(answer)

    def gen():
        yield {"type": "status", "message": "检索完成，正在整理"}
        for piece in pieces:
            yield {"type": "delta", "text": piece}
            time.sleep(0.012)
        yield {"type": "citations", "citations": citations}
        yield {
            "type": "done",
            "finish_reason": "stop",
            "no_hit": no_hit,
            "m0": True,
        }

    state.logger.info(
        "问答完成",
        extra={"extra_fields": {"trace_id": ctx.trace_id, "citations": len(citations), "no_hit": no_hit}},
    )
    return SseStream(gen())


ROUTES = [
    ("POST", "/v1/query", query),
]

"""内部管理接口：优雅退出。"""

from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Request

from ..schemas import ShutdownResponse, TraceOnlyRequest
from ..state import AppState

router = APIRouter()


@router.post("/v1/admin/shutdown", response_model=ShutdownResponse)
async def shutdown(request: Request, body: TraceOnlyRequest | None = None) -> ShutdownResponse:
    state: AppState = request.app.state.docmind
    trace_id = body.trace_id if body is not None else ""

    def trigger() -> None:
        time.sleep(0.2)  # 先让响应写回，再停服务
        state.shutdown_event.set()

    threading.Thread(target=trigger, name="shutdown", daemon=True).start()
    state.logger.info("收到退出请求", extra={"extra_fields": {"trace_id": trace_id}})
    return ShutdownResponse(status="shutting_down")

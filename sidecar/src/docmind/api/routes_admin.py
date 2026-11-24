"""内部管理接口：优雅退出。"""

from __future__ import annotations

import threading
import time

from ..http_types import RequestContext


def shutdown(ctx: RequestContext) -> dict:
    state = ctx.state

    def trigger() -> None:
        time.sleep(0.2)  # 先让响应写回，再停服务
        state.shutdown_event.set()

    threading.Thread(target=trigger, name="shutdown", daemon=True).start()
    state.logger.info("收到退出请求", extra={"extra_fields": {"trace_id": ctx.trace_id}})
    return {"status": "shutting_down"}


ROUTES = [
    ("POST", "/v1/admin/shutdown", shutdown),
]

"""健康检查与能力自述。"""

from __future__ import annotations

import os
import time

from ..http_types import RequestContext
from ..ingest.text import MEDIA_EXTS, PENDING_EXTS, TEXT_EXTS


def health(ctx: RequestContext) -> dict:
    state = ctx.state
    return {
        "status": "ok",
        "pid": os.getpid(),
        "version": state.version,
        "uptime_s": round(time.time() - state.started_at, 1),
    }


def capabilities(ctx: RequestContext) -> dict:
    state = ctx.state
    return {
        "api": "v1",
        "version": state.version,
        "extensions": sorted(TEXT_EXTS | PENDING_EXTS | MEDIA_EXTS),
        "model_state": "not_loaded",
        "llm_configured": False,
        "indexed_files": state.index.stats()["files"],
    }


ROUTES = [
    ("GET", "/healthz", health),
    ("GET", "/v1/capabilities", capabilities),
]

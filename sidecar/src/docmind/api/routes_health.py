"""健康检查与能力自述（必须轻量，不触发模型加载，AGENTS.md §6.7）。"""

from __future__ import annotations

import os
import time

from fastapi import APIRouter, Request

from ..ingest.text import AUDIO_EXTS, DOC_EXTS, IMAGE_EXTS, TEXT_EXTS
from ..schemas import CapabilitiesResponse, HealthResponse
from ..state import AppState

router = APIRouter()


@router.get("/healthz", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    state: AppState = request.app.state.docmind
    return HealthResponse(
        status="ok",
        pid=os.getpid(),
        version=state.version,
        uptime_s=round(time.time() - state.started_at, 1),
    )


@router.get("/v1/capabilities", response_model=CapabilitiesResponse)
async def capabilities(request: Request) -> CapabilitiesResponse:
    state: AppState = request.app.state.docmind
    return CapabilitiesResponse(
        version=state.version,
        extensions=sorted(TEXT_EXTS | DOC_EXTS | AUDIO_EXTS | IMAGE_EXTS),
        model_state=state.encoder.state,
        audio_model_state=state.audio.state,
        ocr_state=state.ocr_state,
        indexed_files=state.index.stats()["files"],
    )

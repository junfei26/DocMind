"""音频模型管理（S-11）：状态查询与后台下载。"""

from __future__ import annotations

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from ..schemas import AudioModelDownloadRequest, AudioModelStatusResponse
from ..state import AppState

router = APIRouter()


@router.get("/v1/models/audio", response_model=AudioModelStatusResponse)
async def audio_model_status(request: Request, name: str = "") -> AudioModelStatusResponse:
    """查询档位状态；name 缺省 = 当前配置档位。不触发下载/加载。"""
    state: AppState = request.app.state.docmind
    result = state.audio.download_status(state.data_dir, name.strip() or None)
    return AudioModelStatusResponse(**result)


@router.post("/v1/models/audio/download", response_model=AudioModelStatusResponse)
async def download_audio_model(
    request: Request, body: AudioModelDownloadRequest | None = None
) -> AudioModelStatusResponse:
    """后台下载指定档位；立即返回 downloading 状态，前端轮询 GET。"""
    state: AppState = request.app.state.docmind
    name = (body.name if body else "").strip() or None
    result = await run_in_threadpool(state.audio.start_download, state.data_dir, name)
    state.logger.info("音频模型下载请求", extra={"extra_fields": {"model": result["name"]}})
    return AudioModelStatusResponse(**result)

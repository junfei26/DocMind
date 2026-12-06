"""响应模型：形状与 docs/openapi.yaml 保持一致。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    pid: int
    version: str
    uptime_s: float


class CapabilitiesResponse(BaseModel):
    api: str = "v1"
    version: str
    extensions: list[str] = Field(default_factory=list)
    model_state: str = "not_loaded"
    audio_model_state: str = "not_loaded"  # not_loaded | loading | ready | unavailable（P1-5）
    ocr_state: str = "unavailable"  # ready | unavailable（P1-5）
    llm_configured: bool = False
    indexed_files: int = 0


class IndexStartResponse(BaseModel):
    job_id: str


class JobStatusResponse(BaseModel):
    """GET /v1/jobs/{job_id} 响应（字段名即 JSON 契约）。"""

    job_id: str
    state: str
    stage: str
    done: int = 0
    total: int = 0
    indexed: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    reasons: list[str] = Field(default_factory=list)
    file: str = ""
    error: str = ""


class JobCancelResponse(BaseModel):
    """POST /v1/jobs/{job_id}/cancel 响应（P2-2 §3.3）。"""

    job_id: str
    state: str


class ShutdownResponse(BaseModel):
    status: str = "shutting_down"


class CompactResponse(BaseModel):
    """POST /v1/index/compact 响应（S-13）。"""

    chunks_purged: int
    files_purged: int


class AudioModelStatusResponse(BaseModel):
    """GET /v1/models/audio 与 POST /v1/models/audio/download 响应（S-11）。"""

    name: str
    state: str  # not_downloaded | downloading | downloaded | ready | error
    done: int = 0
    total: int = 0
    error: str = ""

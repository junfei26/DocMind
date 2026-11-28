"""索引相关接口：POST /v1/index 建任务、GET /v1/jobs/{job_id} 查进度。"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Request

from ..errors import E_NOT_FOUND, DocMindError
from ..id_util import new_id
from ..index.store import RootSpec
from ..schemas import IndexOptions, IndexStartRequest, IndexStartResponse, JobStatusResponse
from ..state import AppState

router = APIRouter()


@router.post("/v1/index", response_model=IndexStartResponse)
async def start_index(request: Request, body: IndexStartRequest) -> IndexStartResponse:
    state: AppState = request.app.state.docmind
    roots = [item.to_spec() for item in body.roots]

    job_id = new_id()
    state.jobs.create(job_id)
    options = body.options
    thread = threading.Thread(
        target=_run_scan,
        args=(state, roots, job_id, options),
        name=f"index-{job_id[:8]}",
        daemon=True,
    )
    thread.start()
    state.logger.info(
        "索引任务已创建",
        extra={
            "extra_fields": {
                "job_id": job_id,
                "roots": len(roots),
                "chunk_size": options.chunk_size,
                "chunk_overlap": options.chunk_overlap,
                "max_file_mb": options.max_file_mb,
                "audio_max_minutes": options.audio_max_minutes,
                "trace_id": body.trace_id,
            }
        },
    )
    return IndexStartResponse(job_id=job_id)


def _run_scan(
    state: AppState, roots: list[RootSpec], job_id: str, options: IndexOptions
) -> None:
    try:
        state.index.scan(
            roots,
            state.jobs,
            job_id,
            chunk_size=options.chunk_size,
            chunk_overlap=options.chunk_overlap,
            max_file_mb=options.max_file_mb,
            audio_max_minutes=options.audio_max_minutes,
        )
    except DocMindError as exc:
        state.jobs.update(job_id, state="failed", error=exc.message)
        state.logger.error("索引失败: %s", exc.message, extra={"extra_fields": {"job_id": job_id}})
    except Exception:
        state.jobs.update(job_id, state="failed", error="索引过程发生未预期错误")
        state.logger.exception("索引异常", extra={"extra_fields": {"job_id": job_id}})


@router.get("/v1/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job(request: Request, job_id: str) -> JobStatusResponse:
    state: AppState = request.app.state.docmind
    job = state.jobs.get(job_id)
    if job is None:
        raise DocMindError(E_NOT_FOUND, "任务不存在")
    return JobStatusResponse(**job)

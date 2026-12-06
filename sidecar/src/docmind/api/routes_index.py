"""索引相关接口：建任务 / 查进度 / 取消（P2-2）。"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from ..errors import E_JOB_CANCELLED, E_NOT_FOUND, DocMindError
from ..id_util import new_id
from ..index.store import RootSpec
from ..schemas import (
    CompactResponse,
    IndexOptions,
    IndexStartRequest,
    IndexStartResponse,
    JobCancelResponse,
    JobStatusResponse,
    TraceOnlyRequest,
)
from ..state import AppState

router = APIRouter()


@router.post("/v1/index", response_model=IndexStartResponse)
async def start_index(request: Request, body: IndexStartRequest) -> IndexStartResponse:
    state: AppState = request.app.state.docmind
    roots = [item.to_spec() for item in body.roots]

    job_id = new_id()
    state.jobs.create(job_id, [root.id for root in roots])
    try:
        state.jobs.register_roots(job_id)  # 任一 root 已有 running job → E_CONFLICT（P2-2 §4）
    except Exception:
        state.jobs.remove(job_id)  # 登记失败时回收任务壳，避免孤儿记录
        raise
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


def _run_scan(state: AppState, roots: list[RootSpec], job_id: str, options: IndexOptions) -> None:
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
        if exc.code == E_JOB_CANCELLED or state.jobs.is_cancelled(job_id):
            # 用户取消：保留已完成部分，状态保持 cancelled（P2-2 §3.3）
            state.jobs.update(job_id, stage="done")
            state.logger.info("索引已取消", extra={"extra_fields": {"job_id": job_id}})
            return
        state.jobs.update(job_id, state="failed", error=exc.message)
        state.logger.error("索引失败: %s", exc.message, extra={"extra_fields": {"job_id": job_id}})
    except Exception:
        state.jobs.update(job_id, state="failed", error="索引过程发生未预期错误")
        state.logger.exception("索引异常", extra={"extra_fields": {"job_id": job_id}})


@router.post("/v1/index/compact", response_model=CompactResponse)
async def compact_index(request: Request, body: TraceOnlyRequest | None = None) -> CompactResponse:
    """清理软删索引并 VACUUM（S-13）；无软删数据时幂等空操作。"""
    _ = body  # 允许空体；trace_id 走 X-Trace-Id 头
    state: AppState = request.app.state.docmind
    result = await run_in_threadpool(state.index.compact)
    state.logger.info("索引压缩完成", extra={"extra_fields": result})
    return CompactResponse(**result)


@router.get("/v1/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job(request: Request, job_id: str) -> JobStatusResponse:
    state: AppState = request.app.state.docmind
    job = state.jobs.get(job_id)
    if job is None:
        raise DocMindError(E_NOT_FOUND, "任务不存在")
    return JobStatusResponse(**job)


@router.post("/v1/jobs/{job_id}/cancel", response_model=JobCancelResponse)
async def cancel_job(
    request: Request, job_id: str, body: TraceOnlyRequest | None = None
) -> JobCancelResponse:
    """取消索引任务（P2-2 §3.3）：未知 → 404；已结束 → 幂等 200。"""
    _ = body  # 允许空体；trace_id 走 X-Trace-Id 头
    state: AppState = request.app.state.docmind
    if state.jobs.get(job_id) is None:
        raise DocMindError(E_NOT_FOUND, "任务不存在")
    final_state = state.jobs.cancel(job_id)  # 幂等：已结束返回当前状态
    state.logger.info(
        "索引任务取消",
        extra={"extra_fields": {"job_id": job_id, "state": final_state}},
    )
    return JobCancelResponse(job_id=job_id, state=final_state)

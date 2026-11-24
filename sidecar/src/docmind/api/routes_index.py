"""索引相关接口：POST /v1/index 建任务、GET /v1/jobs/{job_id} 查进度。"""

from __future__ import annotations

import threading
import traceback

from ..errors import E_INPUT_INVALID, E_NOT_FOUND, DocMindError
from ..http_types import RequestContext
from ..id_util import new_id
from ..index.store import RootSpec


def start_index(ctx: RequestContext) -> dict:
    state = ctx.state
    raw_roots = ctx.body.get("roots") or []
    if not isinstance(raw_roots, list) or not raw_roots:
        raise DocMindError(E_INPUT_INVALID, "缺少 roots", hint="请先在界面添加文件或文件夹")

    roots = []
    for item in raw_roots:
        if not isinstance(item, dict) or not item.get("path"):
            raise DocMindError(E_INPUT_INVALID, "roots 格式不正确")
        roots.append(
            RootSpec(
                id=str(item.get("id") or ""),
                path=str(item["path"]),
                display_name=str(item.get("display_name") or ""),
                is_dir=bool(item.get("is_dir", True)),
            )
        )

    job_id = new_id()
    state.jobs.create(job_id)
    thread = threading.Thread(
        target=_run_scan, args=(state, roots, job_id), name=f"index-{job_id[:8]}", daemon=True
    )
    thread.start()
    state.logger.info("索引任务已创建", extra={"extra_fields": {"job_id": job_id, "roots": len(roots)}})
    return {"job_id": job_id}


def _run_scan(state, roots, job_id: str) -> None:
    try:
        state.index.scan(roots, state.jobs, job_id)
    except DocMindError as exc:
        state.jobs.update(job_id, state="failed", error=exc.message)
        state.logger.error("索引失败: %s", exc.message, extra={"extra_fields": {"job_id": job_id}})
    except Exception:
        state.jobs.update(job_id, state="failed", error="索引过程发生未预期错误")
        state.logger.exception("索引异常", extra={"extra_fields": {"job_id": job_id}})
        _ = traceback.format_exc()


def get_job(ctx: RequestContext) -> dict:
    job = ctx.state.jobs.get(ctx.params["job_id"])
    if job is None:
        raise DocMindError(E_NOT_FOUND, "任务不存在")
    return job


ROUTES = [
    ("POST", "/v1/index", start_index),
    ("GET", "/v1/jobs/{job_id}", get_job),
]

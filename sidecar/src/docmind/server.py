"""FastAPI 应用工厂：路由注册、token 校验、统一错误信封、SSE（AGENTS.md §5/§6）。

所有业务在 api/ 与 index/ 里；本文件只负责 HTTP 外壳与 §5.1 信封。
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import VERSION
from .api import routes_admin, routes_health, routes_index, routes_models, routes_query
from .errors import (
    E_AUTH_TOKEN,
    E_INPUT_INVALID,
    E_INPUT_TOO_LARGE,
    E_INTERNAL,
    E_NOT_FOUND,
    DocMindError,
)
from .state import AppState

MAX_BODY = 8 * 1024 * 1024


def create_app(state: AppState) -> FastAPI:
    app = FastAPI(
        title="DocMind Sidecar",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.docmind = state

    # ---- 鉴权与请求体上限（含 /healthz，与 M0 行为一致） --------------------
    @app.middleware("http")
    async def authorize(request: Request, call_next: Any) -> Any:
        request.state.trace_id = request.headers.get("X-Trace-Id", "")
        token = request.headers.get("X-Sidecar-Token", "").encode("utf-8", "replace")
        if not token or not hmac.compare_digest(token, state.token.encode("utf-8")):
            err = DocMindError(E_AUTH_TOKEN, "引擎鉴权失败", hint="请重启应用")
            return _envelope_response(request, err)
        length = request.headers.get("Content-Length")
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                err = DocMindError(E_INPUT_INVALID, "Content-Length 非法")
                return _envelope_response(request, err)
            if size > MAX_BODY:
                return _envelope_response(request, DocMindError(E_INPUT_TOO_LARGE, "请求体过大"))
        return await call_next(request)

    # ---- 统一错误信封（AGENTS.md §5.1） -------------------------------------
    @app.exception_handler(DocMindError)
    async def docmind_error_handler(request: Request, exc: DocMindError) -> JSONResponse:
        return _envelope_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # details 只放 loc/msg/type，禁止回显用户输入（可能含完整路径，§8.2-14）
        details = {
            "errors": [
                {
                    "loc": "/".join(str(part) for part in item.get("loc", ())),
                    "msg": str(item.get("msg", "")),
                    "type": str(item.get("type", "")),
                }
                for item in exc.errors()[:20]
            ]
        }
        err = DocMindError(E_INPUT_INVALID, "请求参数不合法", details=details)
        return _envelope_response(request, err)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _envelope_response(request, DocMindError(E_NOT_FOUND, "资源不存在"))
        if exc.status_code in (400, 405):
            err = DocMindError(E_INPUT_INVALID, "请求不合法")
            err.http_status = exc.status_code
            return _envelope_response(request, err)
        err = DocMindError(E_INTERNAL, "请求处理失败")
        err.http_status = exc.status_code
        return _envelope_response(request, err)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        state.logger.exception(
            "未处理异常",
            extra={"extra_fields": {"trace_id": _trace_of(request), "path": request.url.path}},
        )
        return _envelope_response(request, DocMindError(E_INTERNAL, "引擎内部错误"))

    # ---- 路由 ----------------------------------------------------------------
    for module in (routes_health, routes_index, routes_models, routes_query, routes_admin):
        app.include_router(module.router)
    return app


def _trace_of(request: Request) -> str:
    trace = getattr(request.state, "trace_id", "")
    return trace or request.headers.get("X-Trace-Id", "")


def _envelope_response(request: Request, exc: DocMindError) -> JSONResponse:
    return JSONResponse(status_code=exc.http_status, content=exc.to_envelope(_trace_of(request)))

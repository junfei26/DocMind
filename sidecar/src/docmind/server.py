"""HTTP 服务：路由、token 校验、JSON 信封、SSE。

刻意保持"薄"：所有业务在 api/ 与 index/ 里，M1 换成 FastAPI 时只替换本文件。
"""

from __future__ import annotations

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from . import VERSION
from .api import routes_admin, routes_health, routes_index, routes_query
from .errors import (
    E_AUTH_TOKEN,
    E_INPUT_INVALID,
    E_INPUT_TOO_LARGE,
    E_INTERNAL,
    E_NOT_FOUND,
    DocMindError,
)
from .http_types import RequestContext, Route, SseStream
from .state import AppState

MAX_BODY = 8 * 1024 * 1024


class SidecarServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, server_address: tuple[str, int], state: AppState, routes: list[Route]):
        self.state = state
        self.routes = routes
        super().__init__(server_address, SidecarHandler)


class SidecarHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"DocMindSidecar/{VERSION}"
    sys_version = ""

    # ---- 入口 -----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # 由自己的结构化日志接管，屏蔽 BaseHTTPRequestHandler 的裸打日志
        return

    def _handle(self, method: str) -> None:
        trace_id = self.headers.get("X-Trace-Id", "")
        state: AppState = self.server.state  # type: ignore[attr-defined]
        try:
            self._authorize(state, trace_id)

            parsed = urlparse(self.path)
            matched = self._match(method, parsed.path)
            if matched is None:
                raise DocMindError(E_NOT_FOUND, f"未知接口 {method} {parsed.path}")

            handler, params = matched
            body = self._read_body() if method in {"POST", "PUT", "PATCH"} else {}
            ctx = RequestContext(
                method=method,
                path=parsed.path,
                params=params,
                body=body,
                trace_id=trace_id,
                state=state,
            )
            result = handler(ctx)
            if isinstance(result, SseStream):
                self._send_sse(result)
            else:
                self._send_json(200, result)
        except DocMindError as exc:
            self._send_json(exc.http_status, exc.to_envelope(trace_id))
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            state.logger.exception("未处理异常")
            try:
                self._send_json(500, DocMindError(E_INTERNAL, "引擎内部错误").to_envelope(trace_id))
            except Exception:
                return

    # ---- 鉴权 -----------------------------------------------------------
    def _authorize(self, state: AppState, trace_id: str) -> None:
        token = self.headers.get("X-Sidecar-Token", "")
        if not token or not hmac.compare_digest(token, state.token):
            raise DocMindError(E_AUTH_TOKEN, "引擎鉴权失败", hint="请重启应用")

    # ---- 路由 -----------------------------------------------------------
    def _match(self, method: str, path: str) -> tuple[Any, dict[str, str]] | None:
        routes: list[Route] = self.server.routes  # type: ignore[attr-defined]
        for route_method, pattern, handler in routes:
            if route_method != method:
                continue
            params = _match_pattern(pattern, path)
            if params is not None:
                return handler, params
        return None

    # ---- 读写 -----------------------------------------------------------
    def _read_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise DocMindError(E_INPUT_INVALID, "Content-Length 非法") from None
        if length > MAX_BODY:
            raise DocMindError(E_INPUT_TOO_LARGE, "请求体过大")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DocMindError(E_INPUT_INVALID, "请求体不是合法 JSON") from exc
        if not isinstance(parsed, dict):
            raise DocMindError(E_INPUT_INVALID, "请求体必须是 JSON 对象")
        return parsed

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _send_sse(self, stream: SseStream) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        for event in stream.events:
            data = json.dumps(event, ensure_ascii=False)
            try:
                self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return


def _match_pattern(pattern: str, path: str) -> dict[str, str] | None:
    if pattern == path:
        return {}
    pattern_parts = [p for p in pattern.strip("/").split("/") if p]
    path_parts = [p for p in path.strip("/").split("/") if p]
    if len(pattern_parts) != len(path_parts):
        return None

    params: dict[str, str] = {}
    for expected, actual in zip(pattern_parts, path_parts):
        if expected.startswith("{") and expected.endswith("}"):
            params[expected[1:-1]] = unquote(actual)
            continue
        if expected != actual:
            return None
    return params


def build_routes() -> list[Route]:
    routes: list[Route] = []
    for module in (routes_health, routes_index, routes_query, routes_admin):
        routes.extend(module.ROUTES)
    return routes


def create_server(host: str, port: int, state: AppState) -> SidecarServer:
    server = SidecarServer((host, port), state, build_routes())
    server.state.logger.info(
        "引擎已绑定端口",
        extra={"extra_fields": {"host": host, "port": server.server_address[1], "pid": os.getpid()}},
    )
    return server

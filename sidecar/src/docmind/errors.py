"""统一错误信封（AGENTS.md §5.1 / §5.2）。

新增错误码前必须先登记到 AGENTS.md 的错误码表。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ---- 错误码常量 -------------------------------------------------------------
E_INPUT_INVALID = "E_INPUT_INVALID"
E_INPUT_TOO_LARGE = "E_INPUT_TOO_LARGE"
E_INPUT_UNSUPPORTED = "E_INPUT_UNSUPPORTED"
E_AUTH_TOKEN = "E_AUTH_TOKEN"  # noqa: S105 —— 错误码常量，不是密码（§5.2）
E_NOT_FOUND = "E_NOT_FOUND"
E_CONFLICT = "E_CONFLICT"
E_JOB_CANCELLED = "E_JOB_CANCELLED"
E_INGEST_PARSE_FAILED = "E_INGEST_PARSE_FAILED"
E_INGEST_ENCRYPTED = "E_INGEST_ENCRYPTED"
E_MODEL_NOT_READY = "E_MODEL_NOT_READY"
E_LLM_UNAUTHORIZED = "E_LLM_UNAUTHORIZED"
E_LLM_RATE_LIMIT = "E_LLM_RATE_LIMIT"
E_LLM_TIMEOUT = "E_LLM_TIMEOUT"
E_LLM_UPSTREAM = "E_LLM_UPSTREAM"
E_SIDECAR_DOWN = "E_SIDECAR_DOWN"
E_STORAGE_FULL = "E_STORAGE_FULL"
E_NOT_IMPLEMENTED = "E_NOT_IMPLEMENTED"
E_INTERNAL = "E_INTERNAL"

_HTTP_STATUS: dict[str, int] = {
    E_INPUT_INVALID: 400,
    E_INPUT_TOO_LARGE: 413,
    E_INPUT_UNSUPPORTED: 422,
    E_AUTH_TOKEN: 401,
    E_NOT_FOUND: 404,
    E_CONFLICT: 409,
    E_JOB_CANCELLED: 409,
    E_INGEST_PARSE_FAILED: 422,
    E_INGEST_ENCRYPTED: 422,
    E_MODEL_NOT_READY: 503,
    E_LLM_UNAUTHORIZED: 502,
    E_LLM_RATE_LIMIT: 429,
    E_LLM_TIMEOUT: 504,
    E_LLM_UPSTREAM: 502,
    E_SIDECAR_DOWN: 503,
    E_STORAGE_FULL: 507,
    E_NOT_IMPLEMENTED: 501,
    E_INTERNAL: 500,
}

_RETRYABLE = {E_MODEL_NOT_READY, E_LLM_RATE_LIMIT, E_LLM_TIMEOUT, E_LLM_UPSTREAM, E_SIDECAR_DOWN}


@dataclass
class DocMindError(Exception):
    """所有业务异常必须用本类型，禁止把 str(e) 直接返回前端。"""

    code: str
    message: str
    hint: str = ""
    http_status: int = 0
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__(self.message)
        if not self.http_status:
            self.http_status = _HTTP_STATUS.get(self.code, 500)

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE

    def to_envelope(self, trace_id: str = "") -> dict[str, Any]:
        err: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.hint:
            err["hint"] = self.hint
        if trace_id:
            err["trace_id"] = trace_id
        if self.details:
            err["details"] = self.details
        return {"error": err}


def envelope(code: str, message: str, trace_id: str = "", hint: str = "") -> dict[str, Any]:
    return DocMindError(code=code, message=message, hint=hint).to_envelope(trace_id)

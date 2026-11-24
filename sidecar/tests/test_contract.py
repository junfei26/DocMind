"""契约测试：只验证 HTTP 外壳（鉴权 / 信封 / 路由），不启动真实 socket。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docmind.errors import E_AUTH_TOKEN, E_NOT_FOUND, DocMindError
from docmind.server import _match_pattern, build_routes


def test_match_pattern_extracts_job_id() -> None:
    params = _match_pattern("/v1/jobs/{job_id}", "/v1/jobs/0193abc")
    assert params == {"job_id": "0193abc"}


def test_match_pattern_rejects_wrong_shape() -> None:
    assert _match_pattern("/v1/jobs/{job_id}", "/v1/jobs/abc/extra") is None
    assert _match_pattern("/healthz", "/healthz2") is None


def test_routes_are_unique() -> None:
    seen = set()
    for method, pattern, _ in build_routes():
        key = (method, pattern)
        assert key not in seen, f"重复路由 {key}"
        seen.add(key)


def test_error_envelope_shape(tmp_path: Path) -> None:
    err = DocMindError(E_NOT_FOUND, "任务不存在")
    env = err.to_envelope("trace-1")
    payload = json.loads(json.dumps(env))
    assert payload["error"]["code"] == E_NOT_FOUND
    assert payload["error"]["message"] == "任务不存在"
    assert payload["error"]["retryable"] is False
    assert payload["error"]["trace_id"] == "trace-1"
    assert err.http_status == 404


def test_auth_error_is_401() -> None:
    err = DocMindError(E_AUTH_TOKEN, "引擎鉴权失败")
    assert err.http_status == 401
    assert not err.retryable


def test_retryable_codes() -> None:
    assert DocMindError("E_MODEL_NOT_READY", "x").retryable is True
    assert DocMindError("E_INPUT_INVALID", "x").http_status == 400
    with pytest.raises(DocMindError):
        raise DocMindError("E_INPUT_INVALID", "bad")

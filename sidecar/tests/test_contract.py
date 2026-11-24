"""契约测试：FastAPI HTTP 外壳（鉴权 / 信封 / 路由 / 校验 / SSE），不占真实端口。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from docmind.errors import E_AUTH_TOKEN, E_NOT_FOUND, DocMindError
from docmind.index.store import JobRegistry, RootSpec
from docmind.server import create_app
from docmind.state import AppState

TOKEN = "contract-token"  # noqa: S105 —— 测试用假 token
AUTH = {"X-Sidecar-Token": TOKEN, "X-Trace-Id": "trace-1"}


def make_client(tmp_path: Path) -> TestClient:
    logger = logging.getLogger("docmind-test")
    logger.addHandler(logging.NullHandler())
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger)
    return TestClient(create_app(state))


def _make_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    text = "第三条 违约责任\n违约金按合同总额的 0.5%/日 计算。\n"
    (corpus / "合同.txt").write_text(text, encoding="utf-8")
    return corpus


def test_routes_are_unique(tmp_path: Path) -> None:
    app = create_app(
        AppState.build(token=TOKEN, data_dir=tmp_path, logger=logging.getLogger("docmind-test"))
    )
    seen: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in route.methods:
                key = (method, route.path)
                assert key not in seen, f"重复路由 {key}"
                seen.add(key)


def test_missing_token_is_401_envelope(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    resp = client.get("/healthz", headers={"X-Trace-Id": "trace-9"})
    assert resp.status_code == 401
    err = resp.json()["error"]
    assert err["code"] == E_AUTH_TOKEN
    assert err["trace_id"] == "trace-9"
    assert err["retryable"] is False


def test_healthz_shape(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    resp = client.get("/healthz", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"]
    assert isinstance(body["pid"], int)
    assert body["uptime_s"] >= 0


def test_unknown_path_returns_envelope_404(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    resp = client.get("/v1/definitely-not-a-route", headers=AUTH)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == E_NOT_FOUND


def test_invalid_body_maps_to_400_envelope(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    # 缺 question 字段
    resp = client.post("/v1/query", json={}, headers=AUTH)
    assert resp.status_code == 400
    err = resp.json()["error"]
    assert err["code"] == "E_INPUT_INVALID"
    assert err["details"]["errors"]


def test_top_k_out_of_range_rejected(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    resp = client.post("/v1/query", json={"question": "hi", "top_k": 0}, headers=AUTH)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "E_INPUT_INVALID"


def test_empty_question_is_rejected(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    resp = client.post("/v1/query", json={"question": "   "}, headers=AUTH)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "E_INPUT_INVALID"


def test_query_sse_stream_and_citations(tmp_path: Path) -> None:
    logger = logging.getLogger("docmind-test")
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger)
    jobs = JobRegistry()
    jobs.create("job-1")
    state.index.scan([RootSpec(id="r1", path=str(_make_corpus(tmp_path)))], jobs, "job-1")

    client = TestClient(create_app(state))
    payload = {"question": "违约金比例", "root_ids": ["r1"]}
    resp = client.post("/v1/query", json=payload, headers=AUTH)
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]

    events = []
    for line in resp.text.splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: "):]))
    types = [ev["type"] for ev in events]
    assert "status" in types and "delta" in types and "citations" in types and "done" in types
    answer = "".join(ev["text"] for ev in events if ev["type"] == "delta")
    assert "违约金" in answer
    citations = next(ev["citations"] for ev in events if ev["type"] == "citations")
    assert len(citations) >= 1
    assert citations[0]["abs_path"].endswith("合同.txt")
    done = next(ev for ev in events if ev["type"] == "done")
    assert done["no_hit"] is False


def test_query_no_hit_contract(tmp_path: Path) -> None:
    logger = logging.getLogger("docmind-test")
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger)
    jobs = JobRegistry()
    jobs.create("job-1")
    state.index.scan([RootSpec(id="r1", path=str(_make_corpus(tmp_path)))], jobs, "job-1")

    client = TestClient(create_app(state))
    resp = client.post("/v1/query", json={"question": "完全不存在的主题zzz"}, headers=AUTH)
    assert resp.status_code == 200
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    done = next(ev for ev in events if ev["type"] == "done")
    assert done["no_hit"] is True
    assert next(ev["citations"] for ev in events if ev["type"] == "citations") == []


def test_error_envelope_shape() -> None:
    err = DocMindError(E_NOT_FOUND, "任务不存在")
    env = json.loads(json.dumps(err.to_envelope("trace-1")))
    assert env["error"]["code"] == E_NOT_FOUND
    assert env["error"]["message"] == "任务不存在"
    assert env["error"]["retryable"] is False
    assert env["error"]["trace_id"] == "trace-1"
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

"""契约测试：FastAPI HTTP 外壳（鉴权 / 信封 / 路由 / 校验 / SSE / LLM 流），不占真实端口。"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


class NullEncoder:
    """测试替身：embed 恒为 None → 向量路关闭，FTS 兜底（不触网、不下载模型）。"""

    state = "not_loaded"

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        return None


def make_client(tmp_path: Path) -> TestClient:
    logger = logging.getLogger("docmind-test")
    logger.addHandler(logging.NullHandler())
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
    return TestClient(create_app(state))


def _make_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    text = "第三条 违约责任\n违约金按合同总额的 0.5%/日 计算。\n"
    (corpus / "合同.txt").write_text(text, encoding="utf-8")
    return corpus


class _StubLLMHandler(BaseHTTPRequestHandler):
    """OpenAI 兼容 SSE stub：固定回答含 [1]；记录请求数。"""

    requests = 0

    def do_POST(self) -> None:  # noqa: N802
        _ = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(_)
        type(self).requests += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        for piece in ("根据检索到的合同条款，", "违约金按合同总额的 0.5%/日 计算 [1]。"):
            event = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture()
def llm_stub() -> Iterator[tuple[str, type]]:
    handler = type("StubLLM", (_StubLLMHandler,), {"requests": 0})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1", handler
    server.shutdown()
    server.server_close()


def test_routes_are_unique(tmp_path: Path) -> None:
    app = create_app(
        AppState.build(
            token=TOKEN,
            data_dir=tmp_path,
            logger=logging.getLogger("docmind-test"),
            encoder=NullEncoder(),
        )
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
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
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
            events.append(json.loads(line[len("data: ") :]))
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
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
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


def _index_corpus(state: AppState, tmp_path: Path) -> None:
    jobs = JobRegistry()
    jobs.create("job-1")
    state.index.scan([RootSpec(id="r1", path=str(_make_corpus(tmp_path)))], jobs, "job-1")


def test_query_llm_stream_maps_citations(tmp_path: Path, llm_stub: tuple[str, type]) -> None:
    """P1-3：LLM 流式回答含 [1] 角标，引用先于 done，且不再带 m0 标记。"""
    base, handler = llm_stub
    logger = logging.getLogger("docmind-test")
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
    _index_corpus(state, tmp_path)
    client = TestClient(create_app(state))
    payload = {
        "question": "违约金比例",
        "root_ids": ["r1"],
        "llm": {"base_url": base, "model": "stub-model"},
    }
    resp = client.post("/v1/query", json=payload, headers=AUTH)
    assert resp.status_code == 200
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    types = [ev["type"] for ev in events]
    assert "citations" in types and "delta" in types and "done" in types
    assert types.index("citations") < types.index("done"), "引用必须在 done 之前"
    answer = "".join(ev["text"] for ev in events if ev["type"] == "delta")
    assert "[1]" in answer, "答案应含模型输出的角标"
    citations = next(ev["citations"] for ev in events if ev["type"] == "citations")
    assert len(citations) >= 1
    assert citations[0]["abs_path"].endswith("合同.txt")
    done = next(ev for ev in events if ev["type"] == "done")
    assert done["no_hit"] is False
    assert done.get("m0") is not True, "LLM 回答不应再标 m0"
    assert handler.requests == 1


def test_query_no_hit_skips_llm(tmp_path: Path, llm_stub: tuple[str, type]) -> None:
    """无命中：固定话术 + 空引用，绝不调用 LLM（§7.4）。"""
    base, handler = llm_stub
    logger = logging.getLogger("docmind-test")
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
    _index_corpus(state, tmp_path)
    client = TestClient(create_app(state))
    payload = {
        "question": "完全不存在的主题zzz",
        "llm": {"base_url": base, "model": "stub-model"},
    }
    resp = client.post("/v1/query", json=payload, headers=AUTH)
    assert resp.status_code == 200
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    done = next(ev for ev in events if ev["type"] == "done")
    assert done["no_hit"] is True
    assert next(ev["citations"] for ev in events if ev["type"] == "citations") == []
    assert handler.requests == 0, "无命中不得调用 LLM"


def test_prompt_never_contains_abs_path(tmp_path: Path, llm_stub: tuple[str, type]) -> None:
    """P1-3 必须：发给 LLM 的 prompt 不含 abs_path（只给别名 + locator）。"""
    from docmind.rag.citation import format_context
    from docmind.rag.prompt import build_answer_prompt
    from docmind.rag.retriever import Retriever

    logger = logging.getLogger("docmind-test")
    state = AppState.build(token=TOKEN, data_dir=tmp_path, logger=logger, encoder=NullEncoder())
    _index_corpus(state, tmp_path)
    citations = Retriever(state.index, state.encoder).search("违约金比例", ["r1"], 5)
    assert citations
    prompt = build_answer_prompt("违约金比例是多少", format_context(citations))
    assert "[1]" in prompt and "合同.txt" in prompt
    for cite in citations:
        assert cite["abs_path"] not in prompt, "abs_path 绝不能进 prompt"

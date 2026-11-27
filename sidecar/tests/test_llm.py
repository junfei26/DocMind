"""llm 客户端单测：本地 SSE stub 验证流式、错误码与重试语义（§5.4）。"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from docmind.errors import E_LLM_UNAUTHORIZED, E_LLM_UPSTREAM, DocMindError
from docmind.llm.client import stream_chat


class _StubHandler(BaseHTTPRequestHandler):
    """按脚本逐请求响应：每个元素为 (status, chunks, abort_after_n_chunks)。"""

    script: list[tuple[int, list[str], int | None]] = []
    lock = threading.Lock()
    requests = 0

    def do_POST(self) -> None:  # noqa: N802
        _ = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(_)
        cls = type(self)
        with cls.lock:
            cls.requests += 1
            index = cls.requests - 1
        status, chunks, abort_after = (
            cls.script[index] if index < len(cls.script) else (500, [], None)
        )

        self.send_response(status)
        if status != 200:
            body = b'{"error": {"message": "boom"}}'
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if abort_after is not None:
            # 中途断连模拟：谎报 Content-Length，写一部分就断（httpx 会抛
            # RemoteProtocolError → E_LLM_UPSTREAM，且流已开始不重试）
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Content-Length", "65536")
            self.end_headers()
            for piece in chunks[:abort_after]:
                event = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
            self.close_connection = True
            return
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            for piece in chunks:
                event = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture()
def stub_server() -> Iterator[tuple[str, type]]:
    handler_cls = type(
        "Handler", (_StubHandler,), {"script": [], "requests": 0, "lock": threading.Lock()}
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1", handler_cls
    server.shutdown()
    server.server_close()


def _collect(**kwargs: object) -> str:
    async def run() -> str:
        parts: list[str] = []
        async for text in stream_chat(**kwargs):  # type: ignore[arg-type]
            parts.append(text)
        return "".join(parts)

    return asyncio.run(run())


def test_stream_chat_happy_path(stub_server: tuple[str, type]) -> None:
    base, handler = stub_server
    handler.script.append((200, ["第一段。", "第二段 [1]。"], None))
    text = _collect(
        base_url=base,
        model="stub",
        messages=[{"role": "user", "content": "hi"}],
        timeout_seconds=5,
        api_key="",
    )
    assert text == "第一段。第二段 [1]。"


def test_stream_chat_omits_authorization_without_key(stub_server: tuple[str, type]) -> None:
    """S-10：无 Key（ollama 语义）时不携带 Authorization 头。"""
    base, handler = stub_server
    seen_auth: list[str | None] = []
    original = _StubHandler.do_POST

    def spy(self):  # type: ignore[no-untyped-def]
        seen_auth.append(self.headers.get("Authorization"))
        original(self)

    handler.do_POST = spy
    handler.script.append((200, ["ok"], None))
    _ = _collect(
        base_url=base,
        model="stub",
        messages=[{"role": "user", "content": "hi"}],
        timeout_seconds=5,
    )
    assert seen_auth == [None], f"无 Key 不得携带 Authorization 头，得到 {seen_auth}"


def test_401_is_not_retried(stub_server: tuple[str, type]) -> None:
    base, handler = stub_server
    handler.script.append((401, [], None))
    with pytest.raises(DocMindError) as excinfo:
        _collect(
            base_url=base,
            model="stub",
            messages=[{"role": "user", "content": "hi"}],
            timeout_seconds=5,
        )
    assert excinfo.value.code == E_LLM_UNAUTHORIZED
    assert handler.requests == 1, "401 不可重试（§5.4）"


def test_500_is_retried_then_succeeds(stub_server: tuple[str, type]) -> None:
    base, handler = stub_server
    handler.script.extend([(500, [], None), (500, [], None), (200, ["重试成功 [1]。"], None)])
    text = _collect(
        base_url=base,
        model="stub",
        messages=[{"role": "user", "content": "hi"}],
        timeout_seconds=10,
    )
    assert text == "重试成功 [1]。"
    assert handler.requests == 3


def test_persistent_500_raises_upstream(stub_server: tuple[str, type]) -> None:
    base, handler = stub_server
    handler.script.extend([(500, [], None)] * 3)
    with pytest.raises(DocMindError) as excinfo:
        _collect(
            base_url=base,
            model="stub",
            messages=[{"role": "user", "content": "hi"}],
            timeout_seconds=10,
        )
    assert excinfo.value.code == E_LLM_UPSTREAM
    assert handler.requests == 3, "最多 3 次尝试（1 首发 + 2 重试）"


def test_midstream_failure_does_not_retry(stub_server: tuple[str, type]) -> None:
    """流开始后断连：不重试（§5.4），直接抛 E_LLM_UPSTREAM。"""
    base, handler = stub_server
    handler.script.append((200, ["开头", "中断前"], 2))
    with pytest.raises(DocMindError) as excinfo:
        _collect(
            base_url=base,
            model="stub",
            messages=[{"role": "user", "content": "hi"}],
            timeout_seconds=5,
        )
    assert excinfo.value.code == E_LLM_UPSTREAM
    assert handler.requests == 1, "流已开始，禁止重试"

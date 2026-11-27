"""smoke / GUI 手测用的本地 OpenAI 兼容 stub（P1-3、P2-1 验收）。

- `GET /v1/models`：返回模型列表，供 `TestLLM` 的主探活路径使用；
- `POST /v1/chat/completions`：`stream=true` 时按 OpenAI SSE 分三段输出
  （含 `[1]` 角标）；`stream=false` 时返回普通 JSON（`TestLLM` 的回退探活）；
- 客户端提前断开（用户取消、切页、探活读完状态码就关连接）属正常现象，
  直接静默返回，不打印 traceback —— 否则 GUI 手测时会被误认成产品故障。

只依赖标准库；stderr 输出请求计数供排障。
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER_PIECES = [
    "根据所选文件中的合同条款，",
    "违约金按合同总额的 0.5%/日 计算",
    "，逾期超过 30 日甲方可解除合同 [1]。",
]

MODELS = [{"id": "stub-model", "object": "model", "owned_by": "docmind-stub"}]

# 客户端中止连接时 Windows 抛 ConnectionAbortedError，类 Unix 抛 BrokenPipe/Reset
_DISCONNECT_ERRORS = (ConnectionAbortedError, BrokenPipeError, ConnectionResetError)


class StubHandler(BaseHTTPRequestHandler):
    request_count = 0

    # ---- 通用 ---------------------------------------------------------------
    def _note(self, method: str) -> None:
        StubHandler.request_count += 1
        print(
            f"stub #{StubHandler.request_count} {method} {self.path}",
            file=sys.stderr,
            flush=True,
        )

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except _DISCONNECT_ERRORS:
            return

    # ---- 路由 ---------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._note("GET")
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(200, {"object": "list", "data": MODELS})
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        self._note("POST")

        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": "not found"}})
            return

        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            payload = {}

        if payload.get("stream") is True:
            self._stream_sse()
            return

        # TestLLM 的回退探活（stream=false）：普通 JSON，不能开 SSE 流
        self._send_json(
            200,
            {
                "id": "stub-completion",
                "object": "chat.completion",
                "model": payload.get("model", "stub-model"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "".join(ANSWER_PIECES)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    def _stream_sse(self) -> None:
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for piece in ANSWER_PIECES:
                event = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
                )
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except _DISCONNECT_ERRORS:
            # 正常现象：客户端取消/断开。不要往 stderr 打 traceback。
            return

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def main() -> int:
    parser = argparse.ArgumentParser(description="DocMind smoke / GUI LLM stub")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), StubHandler)
    print(f"llm-stub listening on {args.host}:{args.port}", file=sys.stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""smoke 用的本地 OpenAI 兼容 stub（P1-3 验收）：仅 /v1/chat/completions。

按 OpenAI SSE 格式分三段流式输出固定回答（含 [1] 角标），用于验证
P2 的 LLM 客户端、prompt 组装、引用映射与 SSE 转发的真实链路。
只依赖标准库；stderr 输出请求计数供排障。
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER_PIECES = [
    "根据所选文件中的合同条款，",
    "违约金按合同总额的 0.5%/日 计算",
    "，逾期超过 30 日甲方可解除合同 [1]。",
]


class StubHandler(BaseHTTPRequestHandler):
    request_count = 0

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        _ = self.rfile.read(length)
        StubHandler.request_count += 1
        print(f"stub request #{StubHandler.request_count}", file=__import__("sys").stderr, flush=True)

        if not self.path.endswith("/chat/completions"):
            body = json.dumps({"error": {"message": "not found"}}).encode()
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for piece in ANSWER_PIECES:
            event = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def main() -> int:
    parser = argparse.ArgumentParser(description="DocMind smoke LLM stub")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), StubHandler)
    print(f"llm-stub listening on {args.host}:{args.port}", file=__import__("sys").stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())

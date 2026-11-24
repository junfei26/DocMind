"""引擎入口：解析参数 → 绑定端口 → 打印握手 → 服务 → 优雅退出。

stdout 只允许输出协议行（握手），其余日志一律走 stderr / 文件（AGENTS.md §6.4）。
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from pathlib import Path

from . import VERSION
from . import logging_setup, parent_watch, server
from .state import AppState

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="docmind-sidecar", description="DocMind 本地引擎")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示由系统分配")
    parser.add_argument("--token", required=True, help="P1 生成的一次性 token")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--log-level", default="info")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.host not in LOOPBACK:
        print(f"拒绝绑定非回环地址: {args.host}", file=sys.stderr, flush=True)
        return 3

    data_dir = Path(args.data_dir).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    logger = logging_setup.setup(args.log_level, data_dir / "logs")
    logging_setup.install_excepthook(logger)

    state = AppState.build(token=args.token, data_dir=data_dir, logger=logger)

    try:
        httpd = server.create_server(args.host, args.port, state)
    except OSError as exc:
        print(f"端口绑定失败: {exc}", file=sys.stderr, flush=True)
        return 2

    port = httpd.server_address[1]
    # 握手：P1 读取这一行确认就绪（必须 flush）
    print(
        json.dumps(
            {"event": "ready", "pid": os.getpid(), "port": port, "version": VERSION, "api": "v1"},
            ensure_ascii=False,
        ),
        flush=True,
    )

    def stop_server() -> None:
        httpd.shutdown()

    def on_parent_exit() -> None:
        logger.info("父进程已退出，引擎自杀")
        stop_server()

    parent_watch.watch(args.parent_pid, on_parent_exit)

    threading.Thread(target=_wait_shutdown, args=(httpd, state), name="shutdown-watch", daemon=True).start()

    def handle_signal(signum, frame) -> None:  # noqa: ANN001
        logger.info("收到信号，准备退出", extra={"extra_fields": {"signal": signum}})
        stop_server()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, handle_signal)
        except (ValueError, OSError):
            pass

    try:
        httpd.serve_forever(poll_interval=0.2)
    finally:
        httpd.server_close()
        logger.info("引擎已退出")
    return 0


def _wait_shutdown(httpd, state: AppState) -> None:
    state.shutdown_event.wait()
    httpd.shutdown()


if __name__ == "__main__":
    sys.exit(main())

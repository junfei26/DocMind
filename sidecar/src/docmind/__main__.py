"""引擎入口：解析参数 → 绑定端口 → 打印握手 → uvicorn 服务 → 优雅退出。

stdout 只允许输出协议行（握手），其余日志一律走 stderr / 文件（AGENTS.md §6.4）。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from . import VERSION, logging_setup, parent_watch, server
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
    logging_setup.attach_uvicorn(logger)

    state = AppState.build(token=args.token, data_dir=data_dir, logger=logger)
    app = server.create_app(state)

    # 先绑定再握手：端口被占用立即失败退出（AGENTS.md §6.4/§6.5），TOCTOU 窗口不存在。
    try:
        sock = socket.create_server((args.host, args.port))
    except OSError as exc:
        print(f"端口绑定失败: {exc}", file=sys.stderr, flush=True)
        return 2

    port = int(sock.getsockname()[1])
    srv = uvicorn.Server(
        uvicorn.Config(app, log_config=None, access_log=False, lifespan="off")
    )

    def request_stop(reason: str) -> None:
        logger.info("准备退出", extra={"extra_fields": {"reason": reason}})
        srv.should_exit = True

    def watch_shutdown() -> None:
        state.shutdown_event.wait()
        request_stop("admin-shutdown")

    threading.Thread(target=watch_shutdown, name="shutdown-watch", daemon=True).start()
    parent_watch.watch(args.parent_pid, lambda: request_stop("parent-exit"))

    # 握手：P1 读取这一行确认就绪（必须 flush；socket 已监听，连接会在 backlog 排队）
    print(
        json.dumps(
            {"event": "ready", "pid": os.getpid(), "port": port, "version": VERSION, "api": "v1"},
            ensure_ascii=False,
        ),
        flush=True,
    )

    try:
        srv.run(sockets=[sock])
    finally:
        sock.close()
        state.index.close()
        logger.info("引擎已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())

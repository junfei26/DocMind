"""结构化日志：一行一条 JSON，写 <data>/logs/sidecar.log 并同步到 stderr。"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import Any


class JsonFormatter(logging.Formatter):
    def __init__(self, proc: str) -> None:
        super().__init__()
        self.proc = proc

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "proc": self.proc,
            "module": record.name,
            "msg": record.getMessage(),
        }
        for key, value in getattr(record, "extra_fields", {}).items():
            payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup(level: str, log_dir: Path) -> logging.Logger:
    logger = logging.getLogger("docmind")
    logger.handlers.clear()
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "sidecar.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter("sidecar"))
    logger.addHandler(file_handler)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(JsonFormatter("sidecar"))
    logger.addHandler(stderr_handler)

    return logger


def attach_uvicorn(logger: logging.Logger) -> None:
    """让 uvicorn 的内部日志走同一条结构化通道；stdout 仍只用于握手协议行。"""
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = list(logger.handlers)
        uv_logger.setLevel(logger.level)
        uv_logger.propagate = False


def install_excepthook(logger: logging.Logger) -> None:
    def hook(exc_type: type[BaseException], exc: BaseException, tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.error("未捕获异常", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook
    os.environ.setdefault("PYTHONFAULTHANDLER", "1")

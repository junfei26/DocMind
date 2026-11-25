"""进程级共享状态。"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import VERSION
from .embedding.encoder import Encoder, get_encoder
from .index.store import IndexStore, JobRegistry


@dataclass
class AppState:
    token: str
    data_dir: Path
    logger: logging.Logger
    index: IndexStore
    encoder: Encoder
    jobs: JobRegistry = field(default_factory=JobRegistry)
    started_at: float = field(default_factory=time.time)
    shutdown_event: threading.Event = field(default_factory=threading.Event)
    version: str = VERSION

    @classmethod
    def build(
        cls,
        token: str,
        data_dir: Path,
        logger: logging.Logger,
        encoder: Encoder | None = None,
    ) -> AppState:
        # encoder=None → 进程内单例真实模型（懒加载）；测试可注入替身
        resolved_encoder = encoder if encoder is not None else get_encoder(data_dir, logger)
        return cls(
            token=token,
            data_dir=data_dir,
            logger=logger,
            index=IndexStore(data_dir, encoder=resolved_encoder, logger=logger),
            encoder=resolved_encoder,
        )

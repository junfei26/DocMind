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
from .ingest.audio_model import AudioModelManager, get_audio_model
from .ingest.image import ocr_available


@dataclass
class AppState:
    token: str
    data_dir: Path
    logger: logging.Logger
    index: IndexStore
    encoder: Encoder
    audio: AudioModelManager
    jobs: JobRegistry = field(default_factory=JobRegistry)
    started_at: float = field(default_factory=time.time)
    shutdown_event: threading.Event = field(default_factory=threading.Event)
    version: str = VERSION
    # OCR 可用性：启动时后台探测一次（工作单 §4.4，不阻塞握手）
    ocr_state: str = "unavailable"  # ready | unavailable
    _ocr_probed: bool = field(default=False, repr=False)

    def probe_ocr_async(self) -> None:
        """后台探测系统 OCR；探测异常按 unavailable（§4.4）。幂等：只探测一次。"""
        if self._ocr_probed:
            return
        self._ocr_probed = True

        def _probe() -> None:
            try:
                self.ocr_state = "ready" if ocr_available() else "unavailable"
            except Exception:
                self.ocr_state = "unavailable"

        threading.Thread(target=_probe, name="ocr-probe", daemon=True).start()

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
        state = cls(
            token=token,
            data_dir=data_dir,
            logger=logger,
            index=IndexStore(data_dir, encoder=resolved_encoder, logger=logger),
            encoder=resolved_encoder,
            audio=get_audio_model(data_dir, logger),
        )
        state.probe_ocr_async()
        return state

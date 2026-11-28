"""bge-small-zh-v1.5（512 维）嵌入编码器。

- 进程内单例：get_encoder() 全局共享一个实例，模型对象绝不重复构建（§7.6）。
- 懒加载：首次 embed/ensure_loaded 才 import fastembed 并加载权重；
  加载状态机 not_loaded → loading → ready / unavailable，供 /v1/capabilities 上报。
- 不可用时静默返回 None 由调用方降级为纯 FTS 检索（岗位红线：不许沉默——
  状态会反映在 capabilities.model_state 与 job reasons 里）。
- 模型缓存目录默认 <data>/models/fastembed，可用 DOCMIND_MODELS_DIR 覆盖
  （开发/冒烟把缓存指向仓库 .cache，避免重复下载，§2.5 模型不打进安装包）。
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

EMBED_MODEL = "BAAI/bge-small-zh-v1.5"
EMBED_DIM = 512


class Encoder:
    """懒加载的嵌入模型；线程安全。"""

    def __init__(self, data_dir: Path, logger: logging.Logger) -> None:
        # DOCMIND_MODELS_DIR 是 models 根（与 whisper 共用），嵌入缓存固定在其 fastembed/ 子目录
        override = os.environ.get("DOCMIND_MODELS_DIR")
        if override:
            self.cache_dir = str(Path(override) / "fastembed")
        else:
            self.cache_dir = str(data_dir / "models" / "fastembed")
        self._log = logger
        self._lock = threading.Lock()
        self._model: Any | None = None
        self._state = "not_loaded"

    @property
    def state(self) -> str:
        return self._state

    def ensure_loaded(self) -> bool:
        """加载模型（幂等）；失败返回 False 并标记 unavailable。"""
        with self._lock:
            if self._state == "ready":
                return True
            if self._state == "unavailable":
                return False
            self._state = "loading"
            try:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    model_name=EMBED_MODEL,
                    cache_dir=self.cache_dir,
                    threads=2,
                )
                self._state = "ready"
                self._log.info("嵌入模型就绪", extra={"extra_fields": {"model": EMBED_MODEL}})
                return True
            except Exception as exc:
                self._state = "unavailable"
                self._log.error(
                    "嵌入模型加载失败，降级为关键词检索",
                    extra={"extra_fields": {"model": EMBED_MODEL, "err": type(exc).__name__}},
                )
                return False

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        """批量嵌入；模型不可用返回 None。fastembed 已做归一化，可直接算余弦。"""
        if not texts:
            return []
        if not self.ensure_loaded() or self._model is None:
            return None
        vectors: list[list[float]] = []
        for vec in self._model.embed(texts):
            vectors.append([float(x) for x in vec])
        return vectors


_SINGLETON: Encoder | None = None
_SINGLETON_LOCK = threading.Lock()


def get_encoder(data_dir: Path, logger: logging.Logger) -> Encoder:
    """进程内单例（§7.6：模型对象禁止每次调用重建）。"""
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = Encoder(data_dir, logger)
        return _SINGLETON

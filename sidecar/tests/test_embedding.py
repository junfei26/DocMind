"""embedding 单测：进程内单例（§7.6）+ 真实模型集成（模型已缓存才跑）。"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from docmind.embedding.encoder import EMBED_DIM, Encoder, get_encoder


def test_encoder_is_process_singleton() -> None:
    logger = logging.getLogger("docmind-test")
    logger.addHandler(logging.NullHandler())
    a = get_encoder(Path("data-a"), logger)
    b = get_encoder(Path("data-b"), logger)
    assert a is b, "get_encoder 必须返回同一实例（模型对象禁止重建）"


def test_unavailable_encoder_degrades_to_none(tmp_path: Path) -> None:
    """加载失败（如离线无模型）时 embed 返回 None，由调用方降级 FTS。"""
    enc = Encoder(tmp_path, logging.getLogger("docmind-test"))
    # 直接把状态钉成 unavailable，绕过真实下载（慢路径由真实模型测试覆盖）
    enc._state = "unavailable"
    assert enc.embed(["你好"]) is None


def test_real_model_outputs_512d_when_cached(tmp_path: Path) -> None:
    """真实 bge-small-zh-v1.5 集成：仅在模型已缓存时运行（离线 CI 自动跳过）。"""
    default_cache = Path(__file__).resolve().parents[2] / ".cache" / "models"
    cache = Path(os.environ.get("DOCMIND_MODELS_DIR", str(default_cache))) / "fastembed"
    model_dir = cache / "models--Qdrant--bge-small-zh-v1.5"
    if not model_dir.exists():
        pytest.skip("bge-small-zh-v1.5 未缓存（首次运行需联网下载），跳过真实模型测试")

    enc = Encoder(tmp_path, logging.getLogger("docmind-test"))
    # 缓存目录显式指到已缓存位置（绕过默认 <data>/models）
    enc.cache_dir = str(cache)
    vectors = enc.embed(["违约金比例是多少", "采购合同"])
    assert vectors is not None, "模型已缓存，加载不应失败"
    assert enc.state == "ready"
    assert len(vectors) == 2
    assert len(vectors[0]) == EMBED_DIM == 512
    # 单例复用：同一实例再次调用走缓存路径，不重复加载
    again = enc.embed(["warm"])
    assert again is not None and len(again[0]) == 512

"""音频解析单测（P1-5）：真实样本 + 真实模型；模型缺失则 SKIP 并说明。"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import pytest

from docmind.errors import E_INGEST_PARSE_FAILED, E_INPUT_TOO_LARGE, DocMindError
from docmind.ingest.dispatch import IngestContext, parse_blocks

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "testdata" / "docs"

MODEL_NAME = os.environ.get("DOCMIND_WHISPER_MODEL", "base").strip().lower() or "base"


def _model_dir() -> Path | None:
    override = os.environ.get("DOCMIND_MODELS_DIR")
    candidates = []
    if override:
        candidates.append(Path(override) / "whisper")
    home = Path(os.environ.get("DOCMIND_HOME", str(REPO / ".devdata")))
    candidates.append(home / "models" / "whisper")
    for directory in candidates:
        candidate = directory / f"ggml-{MODEL_NAME}.bin"
        if candidate.exists():
            return directory
    return None


@pytest.fixture()
def ingest_context() -> IngestContext:
    model_dir = _model_dir()
    if model_dir is None:
        pytest.skip(f"whisper 模型 ggml-{MODEL_NAME}.bin 未下载（先跑 scripts/fetch-models.ps1）")
    # 模型在 DOCMIND_MODELS_DIR（或默认目录）下：把 data_dir 指向其父目录
    return IngestContext(data_dir=model_dir.parent.parent)


def test_download_status_and_background_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-11：状态机 + 后台下载 + 同档位幂等 + 不同档位冲突。"""
    import threading
    import time

    from docmind.errors import E_CONFLICT
    from docmind.ingest.audio_model import AudioModelManager

    monkeypatch.delenv("DOCMIND_MODELS_DIR", raising=False)
    monkeypatch.delenv("DOCMIND_WHISPER_MODEL", raising=False)
    manager = AudioModelManager(tmp_path, logging.getLogger("test"))
    assert manager.download_status(tmp_path, "base")["state"] == "not_downloaded"

    started = threading.Event()
    release = threading.Event()

    def fake_stream(data_dir: Path, name: str) -> None:
        started.set()
        assert release.wait(5), "测试下载未被释放"
        flat = data_dir / "models" / "whisper" / f"ggml-{name}.bin"
        flat.parent.mkdir(parents=True, exist_ok=True)
        flat.write_bytes(b"x" * 1024)

    monkeypatch.setattr(manager, "_download_stream", fake_stream)
    first = manager.start_download(tmp_path, "base")
    assert first["state"] == "downloading"
    assert started.wait(2)
    assert manager.start_download(tmp_path, "base")["state"] == "downloading"
    with pytest.raises(DocMindError) as exc:
        manager.start_download(tmp_path, "small")
    assert exc.value.code == E_CONFLICT

    release.set()
    deadline = time.time() + 5
    status = manager.download_status(tmp_path, "base")
    while status["state"] == "downloading" and time.time() < deadline:
        time.sleep(0.02)
        status = manager.download_status(tmp_path, "base")
    assert status["state"] == "downloaded"
    assert status["done"] == status["total"] == 1024


def test_audio_segments_have_valid_locator_and_duration(ingest_context: IngestContext) -> None:
    blocks = parse_blocks(DOCS / "sample.mp3", ingest_context)
    assert blocks, "音频应产出至少一个转写块"
    pattern = re.compile(r"^t\d{2}:\d{2}:\d{2}\.\d{3}-t\d{2}:\d{2}:\d{2}\.\d{3}$")
    for block in blocks:
        assert pattern.match(block.locator), f"locator 形状不符: {block.locator}"
        assert block.text.strip()
        assert block.title_path.startswith("sample.mp3 > ")
    # t1 不得超过音频时长（以 miniaudio 解码实测为准；mp3 编码器会补帧）
    import miniaudio

    decoded = miniaudio.decode(
        (DOCS / "sample.mp3").read_bytes(),
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=16000,
    )
    duration_s = len(decoded.samples) / 16000
    last = blocks[-1].locator.split("-")[1][1:]  # 去掉 t 前缀
    hh, mm, ss_ms = last.split(":")
    seconds = int(hh) * 3600 + int(mm) * 60 + float(ss_ms)
    assert seconds <= duration_s + 0.001, f"t1 超出音频时长 {duration_s:.3f}s: {last}"


def test_audio_transcription_contains_contract_keywords(ingest_context: IngestContext) -> None:
    blocks = parse_blocks(DOCS / "sample.mp3", ingest_context)
    text = "".join(block.text for block in blocks)
    assert "违约金" in text, f"转写应含「违约金」: {text!r}"
    assert "百分之零点五" in text, f"转写应含「百分之零点五」: {text!r}"


def test_audio_chunk_ids_are_reproducible(ingest_context: IngestContext) -> None:
    first = parse_blocks(DOCS / "sample.mp3", ingest_context)
    second = parse_blocks(DOCS / "sample.mp3", ingest_context)
    assert [(b.locator, b.start_off, b.end_off) for b in first] == [
        (b.locator, b.start_off, b.end_off) for b in second
    ]


def test_audio_file_size_limit_comes_from_context(tmp_path: Path) -> None:
    """ingest.max_file_mb 经 IngestContext 生效（不为 0 即拒绝，早于解码/模型加载）。"""
    context = IngestContext(data_dir=tmp_path, max_file_mb=0)
    with pytest.raises(DocMindError) as excinfo:
        parse_blocks(DOCS / "sample.mp3", context)
    assert excinfo.value.code == E_INPUT_TOO_LARGE


def test_audio_duration_limit_comes_from_context(tmp_path: Path) -> None:
    """ingest.audio_max_minutes 经 IngestContext 生效（0 分钟 → 第一批帧即拒绝）。"""
    context = IngestContext(data_dir=tmp_path, audio_max_minutes=0)
    with pytest.raises(DocMindError) as excinfo:
        parse_blocks(DOCS / "sample.mp3", context)
    assert excinfo.value.code == E_INPUT_TOO_LARGE


def test_download_materializes_flat_model_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """hf_hub_download 返回嵌套缓存路径，download 必须落成平铺文件（下次启动直接命中）。"""
    import huggingface_hub

    from docmind.ingest.audio_model import AudioModelManager

    monkeypatch.delenv("DOCMIND_MODELS_DIR", raising=False)
    target = tmp_path / "models" / "whisper"
    nested = target / "models--ggerganov--whisper.cpp" / "snapshots" / "rev"
    nested.mkdir(parents=True)
    src = nested / "ggml-base.bin"
    src.write_bytes(b"model-bytes" * 512)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda **_kw: str(src))

    manager = AudioModelManager(tmp_path, logging.getLogger("test"))
    path = manager.download(tmp_path, "base")
    assert path == target / "ggml-base.bin"
    assert path.read_bytes() == src.read_bytes()

    # 第二次必须直接命中平铺文件，不再调用下载
    calls: list[int] = []

    def fail_download(**_kw: object) -> str:
        calls.append(1)
        raise AssertionError("不应再次下载")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fail_download)
    assert manager.download(tmp_path, "base") == path
    assert calls == []


def test_corrupt_audio_maps_to_parse_failed(ingest_context: IngestContext, tmp_path: Path) -> None:
    bad = tmp_path / "broken.mp3"
    bad.write_bytes(b"not an audio file at all" * 10)
    with pytest.raises(DocMindError) as excinfo:
        parse_blocks(bad, ingest_context)
    assert excinfo.value.code == E_INGEST_PARSE_FAILED


def test_download_follows_symlinked_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """HF 在允许符号链接的 Windows 上返回相对 symlink；平铺落盘必须是真实文件。"""
    import os

    import huggingface_hub

    from docmind.ingest.audio_model import AudioModelManager

    monkeypatch.delenv("DOCMIND_MODELS_DIR", raising=False)
    data = tmp_path / "data"
    target = data / "models" / "whisper"
    blob = target / "blobs" / "ggml-base.bin"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"model-bytes" * 512)
    link = target / "snapshots" / "rev" / "ggml-base.bin"
    link.parent.mkdir(parents=True)
    try:
        os.symlink(os.path.relpath(blob, link.parent), link)
    except OSError:
        pytest.skip("当前文件系统不允许创建符号链接（需 Developer Mode/管理员）")
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda **_kw: str(link))

    manager = AudioModelManager(data, logging.getLogger("test"))
    flat = manager.download(data, "base")
    assert flat == target / "ggml-base.bin"
    assert flat.exists() and not flat.is_symlink()
    assert flat.read_bytes() == blob.read_bytes()

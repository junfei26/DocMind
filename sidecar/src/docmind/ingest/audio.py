"""音频解析：miniaudio 流式解码 → whisper.cpp 转写 → 按 segment 生成 t..-.. 块。

实现要点（工作单 P1-5 §4.1，逐条落实）：
- 重依赖懒加载（打包 spike：模块级 import 会 +207ms 启动）；
- ``miniaudio.stream_file`` 流式解码 16kHz 单声道 s16，**禁止一次性解整段**
  （120 分钟 ≈ 460MB float32，超 §7.6 内存上限；结构断言禁一次性 decode API）；
- 按 5 分钟切片转写，每片结束检查取消；
- whisper 的 t1 会补到 30000ms 窗口：必须裁到音频时长（spike §4 已定位）；
- 时长上限 ingest.audio_max_minutes（默认 120，§11-D）→ E_INPUT_TOO_LARGE。
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

from ..errors import (
    E_INGEST_PARSE_FAILED,
    E_INPUT_TOO_LARGE,
    E_INTERNAL,
    E_JOB_CANCELLED,
    E_MODEL_NOT_READY,
    DocMindError,
)
from .audio_model import get_audio_model
from .blocks import Block

SAMPLE_RATE = 16000
CHUNK_SECONDS = 300  # 5 分钟一片（工作单 §4.1-3）
MAX_MINUTES = 120  # §11-D ingest.audio_max_minutes 的默认值（限制可由 IngestContext 覆盖）
MAX_FILE_MB = 500  # §11-D ingest.max_file_mb 的默认值
TRANSCRIBE_PROMPT = (
    "以下是普通话的合同/会议内容，涉及采购合同、违约金、甲方、乙方、金额、期限、百分之。"
)

_LOCATOR_RE = re.compile(r"^t\d{2}:\d{2}:\d{2}\.\d{3}-t\d{2}:\d{2}:\d{2}\.\d{3}$")


def _format_ts(ms: int) -> str:
    ms = max(0, int(ms))
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def parse(path: Path, context: Any | None = None) -> list[Block]:
    """解析音频为按时间戳分块的结构块；失败按 §5.2 转译。"""
    data_dir = context.data_dir if context is not None else None
    logger = context.logger if context is not None else None
    should_cancel = context.should_cancel if context is not None else None
    max_file_mb = context.max_file_mb if context is not None else MAX_FILE_MB
    max_minutes = context.audio_max_minutes if context is not None else MAX_MINUTES
    if data_dir is None:
        # 无上下文时退回默认数据目录（DOCMIND_HOME 优先，§6.3）
        data_dir = Path(
            os.environ.get("DOCMIND_HOME", Path(os.environ.get("LOCALAPPDATA", ".")) / "DocMind")
        )

    # 文件大小上限（§4.1-9，来自 ingest.max_file_mb，缺省 500MB）
    max_bytes = max_file_mb * 1024 * 1024
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise DocMindError(E_INGEST_PARSE_FAILED, "音频文件不可读") from exc
    if size > max_bytes:
        raise DocMindError(E_INPUT_TOO_LARGE, f"音频文件超过 {max_file_mb}MB 上限")

    import miniaudio  # type: ignore[import-untyped]  # 延迟导入（工作单 §4.1-1）
    import numpy as np

    frames_per_yield = SAMPLE_RATE * 10  # 每次 yield 约 10s
    chunk_frames_limit = CHUNK_SECONDS * SAMPLE_RATE

    # 流式解码 + 5 分钟切片（§4.1-2/3）；frame 计数即时长，超限立即终止
    total_frames = 0
    chunks: list[np.ndarray] = []
    current: list[Any] = []
    current_frames = 0
    try:
        stream = miniaudio.stream_file(
            str(path),
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1,
            sample_rate=SAMPLE_RATE,
            frames_to_read=frames_per_yield,
        )
        for batch in stream:
            total_frames += len(batch) // 1  # array('h') 单声道，每个元素 1 帧
            if total_frames > max_minutes * 60 * SAMPLE_RATE:
                raise DocMindError(E_INPUT_TOO_LARGE, f"音频时长超过 {max_minutes} 分钟上限")
            current.append(np.array(batch, dtype=np.int16))
            current_frames += len(batch)
            if current_frames >= chunk_frames_limit:
                chunks.append(np.concatenate(current))
                current = []
                current_frames = 0
                if should_cancel is not None and should_cancel():
                    raise DocMindError(E_JOB_CANCELLED, "音频转写已取消")
    except DocMindError:
        raise
    except (miniaudio.MiniaudioError, OSError, ValueError) as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "音频解码失败", details={"ext": path.suffix}
        ) from exc

    if total_frames <= 0:
        raise DocMindError(E_INGEST_PARSE_FAILED, "音频为空或无法解码")
    if current:
        chunks.append(np.concatenate(current))

    duration_ms = int(total_frames / SAMPLE_RATE * 1000)

    # 转写：模型单例 + 状态机（audio_model）；不可用 → E_MODEL_NOT_READY
    manager = get_audio_model(data_dir, logger or logging.getLogger("docmind"))
    model = manager.get_model(data_dir)
    if model is None:
        raise DocMindError(
            E_MODEL_NOT_READY,
            "whisper 模型不可用",
            hint="请重试，或离线导入模型到 models/whisper 目录",
        )

    blocks: list[Block] = []
    segment_index = 0
    chunk_offset_ms = 0
    for pcm in chunks:
        if should_cancel is not None and should_cancel():
            raise DocMindError(E_JOB_CANCELLED, "音频转写已取消")
        chunk_duration_ms = int(len(pcm) / SAMPLE_RATE * 1000)
        pcm_f32 = pcm.astype("float32") / 32768.0
        segments = model.transcribe(
            pcm_f32,
            language="zh",
            n_threads=4,
            max_len=40,
            initial_prompt=TRANSCRIBE_PROMPT,
        )
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            # whisper 的 t0/t1 单位是 10ms tick，且 t1 会补满 30s 窗口：裁到音频时长（spike §4）
            t0_ms = min(int(segment.t0) * 10 + chunk_offset_ms, duration_ms)
            t1_ms = min(int(segment.t1) * 10 + chunk_offset_ms, duration_ms)
            if t1_ms <= t0_ms:
                t1_ms = min(t0_ms + 1, duration_ms)
            locator = f"t{_format_ts(t0_ms)}-t{_format_ts(t1_ms)}"
            if not _LOCATOR_RE.match(locator):
                raise DocMindError(
                    E_INTERNAL, "音频时间戳格式异常", details={"locator": locator}
                )
            blocks.append(
                Block(
                    locator=locator,
                    title_path=f"{path.name} > {_format_ts(t0_ms)[:8]}",
                    text=text,
                    start_off=segment_index,
                    end_off=segment_index,
                )
            )
            segment_index += 1
        chunk_offset_ms += chunk_duration_ms

    if not blocks:
        raise DocMindError(
            E_INGEST_PARSE_FAILED,
            "音频中没有可识别的语音内容",
            hint="确认音频包含清晰的中文语音",
        )
    return blocks

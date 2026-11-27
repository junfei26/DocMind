"""P1-5 打包验证 spike 入口：验证 PyInstaller 能否收集 pywhispercpp + miniaudio。

打包命令（onedir）：
    pyinstaller --noconfirm --clean --onedir --name spike-whisper ^
        --collect-all pywhispercpp --collect-all miniaudio ^
        --hidden-import _miniaudio --hidden-import _cffi_backend ^
        scripts/spike-audio-pack.py

运行：
    spike-whisper.exe <audio> <model.bin> [initial_prompt]

依赖（仅评估用，不进安装包）：uv pip install pywhispercpp miniaudio
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import miniaudio
import numpy as np
from pywhispercpp.model import Model

SAMPLE_RATE = 16000


def decode_audio(path: Path) -> np.ndarray:
    """miniaudio 解码为 16kHz 单声道 float32（避免 PyAV 的 80MB）。"""
    decoded = miniaudio.decode(
        bytes(path.read_bytes()),
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=SAMPLE_RATE,
    )
    pcm = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32)
    return pcm / 32768.0


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: spike-audio-pack.exe <audio> <model.bin> [initial_prompt]")
        return 2
    audio_path, model_path = Path(sys.argv[1]), sys.argv[2]
    prompt = sys.argv[3] if len(sys.argv) > 3 else None

    started = time.perf_counter()
    audio = decode_audio(audio_path)
    decode_ms = 1000 * (time.perf_counter() - started)

    started = time.perf_counter()
    model = Model(model_path, print_progress=False, n_threads=4)
    load_ms = 1000 * (time.perf_counter() - started)

    kwargs: dict[str, object] = {"language": "zh", "n_threads": 4, "max_len": 40}
    if prompt:
        kwargs["initial_prompt"] = prompt

    started = time.perf_counter()
    segments = model.transcribe(audio, **kwargs)
    transcribe_ms = 1000 * (time.perf_counter() - started)

    duration_ms = round(len(audio) / SAMPLE_RATE * 1000)
    payload = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "meipass": getattr(sys, "_MEIPASS", None),
        "audio_s": round(len(audio) / SAMPLE_RATE, 2),
        "decode_ms": round(decode_ms),
        "load_ms": round(load_ms),
        "transcribe_ms": round(transcribe_ms),
        "rtf": round(transcribe_ms / max(1, duration_ms), 3),
        "segments": [
            {
                "t0_ms": min(segment.t0 * 10, duration_ms),
                "t1_ms": min(segment.t1 * 10, duration_ms),
                "text": segment.text.strip(),
            }
            for segment in segments
        ],
        "text": "".join(segment.text for segment in segments).strip(),
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

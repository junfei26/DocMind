"""P1-5 audio spike：miniaudio 解码 + pywhispercpp 转写，测 RTF / CER / 关键词召回。

依赖（不进安装包，只用于评估）：
    uv pip install miniaudio pywhispercpp

用法：
    python scripts/spike-audio.py <model.bin> <audio.wav|mp3> --reference "标准答案"
        [--prompt "..."] [--max-len 40]

结果同时打印并把 JSON 写到 <audio>.result.json（UTF-8），避免控制台编码影响判读。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import miniaudio
import numpy as np
from pywhispercpp.model import Model

SAMPLE_RATE = 16000


def normalize(text: str) -> str:
    """去掉空白与标点，只保留中文/字母/数字，便于算 CER。"""
    return "".join(ch for ch in text if ch.isalnum())


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]


def decode_audio(path: Path) -> np.ndarray:
    """用 miniaudio 解任意格式为 16kHz 单声道 float32（避免 PyAV 的 80MB）。"""
    decoded = miniaudio.decode(
        bytes(path.read_bytes()),
        output_format=miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=SAMPLE_RATE,
    )
    pcm = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32)
    return pcm / 32768.0


def main() -> int:
    parser = argparse.ArgumentParser(description="DocMind audio ASR spike")
    parser.add_argument("model")
    parser.add_argument("audio")
    parser.add_argument("--reference", default="", help="标准答案文本，给出时计算 CER")
    parser.add_argument("--prompt", default=None, help="whisper initial_prompt")
    parser.add_argument("--max-len", type=int, default=0, help="强制分段长度（0=不限制）")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    model_path, audio_path = Path(args.model), Path(args.audio)

    started = time.perf_counter()
    audio = decode_audio(audio_path)
    decode_ms = 1000 * (time.perf_counter() - started)
    duration = len(audio) / SAMPLE_RATE

    started = time.perf_counter()
    model = Model(str(model_path), print_progress=False, n_threads=args.threads)
    load_ms = 1000 * (time.perf_counter() - started)

    kwargs: dict[str, object] = {"language": "zh", "n_threads": args.threads}
    if args.prompt:
        kwargs["initial_prompt"] = args.prompt
    if args.max_len:
        kwargs["max_len"] = args.max_len

    started = time.perf_counter()
    segments = model.transcribe(audio, **kwargs)
    transcribe_ms = 1000 * (time.perf_counter() - started)

    # whisper 的 t0/t1 单位是 10ms，且末段可能被补到 30s，这里裁到音频时长
    seg_payload = []
    for segment in segments:
        t0 = min(segment.t0 * 10, round(duration * 1000))
        t1 = min(segment.t1 * 10, round(duration * 1000))
        seg_payload.append({"t0_ms": t0, "t1_ms": t1, "text": segment.text.strip()})

    text = "".join(segment.text for segment in segments).strip()
    ref, hyp = normalize(args.reference), normalize(text)
    payload = {
        "model": model_path.name,
        "audio": audio_path.name,
        "prompt": args.prompt,
        "max_len": args.max_len,
        "audio_s": round(duration, 2),
        "decode_ms": round(decode_ms),
        "load_ms": round(load_ms),
        "transcribe_ms": round(transcribe_ms),
        "rtf": round(transcribe_ms / (duration * 1000), 3),
        "segments": seg_payload,
        "hypothesis": text,
        "reference": args.reference,
        "cer": round(levenshtein(ref, hyp) / max(1, len(ref)), 4) if ref else None,
    }
    out = audio_path.with_suffix(".result.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=True, indent=2))
    print(f"result json: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

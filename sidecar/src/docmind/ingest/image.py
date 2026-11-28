"""图片 OCR：Windows.Media.Ocr（方案 C）→ 文本归一化 → page:1 块。

实现要点（工作单 P1-5 §4.2）：
- Pillow 读图 → BGRA8 → SoftwareBitmap（DataWriter → detach_buffer 造 IBuffer）；
- 引擎选择：TryCreateFromUserProfileLanguages → zh-Hans-CN → en-US，全失败 →
  E_INGEST_PARSE_FAILED + hint「系统未安装对应语言的 OCR 语言包」（不静默跳过）；
- 输出归一化：去汉字间空格、全角数字/百分号/句号转半角、连续空白折叠；
- 每个 OCR 行一个块，locator="page:1"，start/end 为该行在归一化文本中的字符偏移；
- 整图无文本 → E_INGEST_PARSE_FAILED。
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from ..errors import E_INGEST_PARSE_FAILED, DocMindError
from .blocks import Block

# WinRT 绑定只在此模块使用；探测/调用全部懒加载，不得阻塞握手（工作单 §4.4）
_OCR_PROBE_LOCK = threading.Lock()
_OCR_PROBE_DONE = False
_OCR_PROBE_OK = False


def _normalize(text: str) -> str:
    """OCR 输出归一化（工作单 §4.2-3，可行性报告实测必须做）。"""
    # 全角数字 / 百分号 / 句号转半角
    table = str.maketrans("０１２３４５６７８９％．", "0123456789%.")
    text = text.translate(table)
    # 去掉汉字之间的空格
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    # 连续空白折叠为单个空格
    text = re.sub(r"[ \t\u3000]+", " ", text)
    return text.strip()


def ocr_available() -> bool:
    """探测系统 OCR 是否可用（启动时后台调用一次，不阻塞握手，工作单 §4.4）。"""
    global _OCR_PROBE_DONE, _OCR_PROBE_OK
    with _OCR_PROBE_LOCK:
        if _OCR_PROBE_DONE:
            return _OCR_PROBE_OK
        try:
            from winrt.windows.media.ocr import OcrEngine

            engine = OcrEngine.try_create_from_user_profile_languages()
            langs = list(OcrEngine.available_recognizer_languages)
            _OCR_PROBE_OK = engine is not None or bool(langs)
        except Exception:
            _OCR_PROBE_OK = False
        finally:
            _OCR_PROBE_DONE = True
        return _OCR_PROBE_OK


def _create_engine() -> Any:
    """引擎选择顺序（工作单 §4.2-2）：Profile → zh-Hans-CN → en-US。"""
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is not None:
        return engine
    for tag in ("zh-Hans-CN", "en-US"):
        try:
            engine = OcrEngine.try_create_from_language(Language(tag))
        except Exception:
            engine = None
        if engine is not None:
            return engine
    raise DocMindError(
        E_INGEST_PARSE_FAILED,
        "系统未安装可用的 OCR 语言包",
        hint="系统未安装对应语言的 OCR 语言包；请在系统设置中添加中文语言的可选功能",
    )


def _recognize(path: Path) -> list[str]:
    """Pillow 读图 → BGRA8 SoftwareBitmap → OCR，返回归一化后的文本行。"""
    from PIL import Image
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap

    try:
        img = Image.open(path)
        rgba = img.convert("RGBA")
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "图片文件无法读取", details={"ext": path.suffix}
        ) from exc

    import numpy as np

    arr = np.asarray(rgba, dtype=np.uint8)
    # RGBA → BGRA8（Windows.Media.Ocr 要求 BGRA 布局）；create_copy_from_buffer
    # 接受任意 buffer 协议对象，bytes 直接可传（无需 DataWriter/IBuffer）
    arr = arr[:, :, [2, 1, 0, 3]]
    raw = arr.tobytes()

    bitmap = SoftwareBitmap.create_copy_from_buffer(
        raw,
        BitmapPixelFormat.BGRA8,
        img.width,
        img.height,
        BitmapAlphaMode.STRAIGHT,
    )

    engine = _create_engine()
    try:
        result = engine.recognize_async(bitmap).get()
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "OCR 识别失败", details={"ext": path.suffix}
        ) from exc

    lines: list[str] = []
    for line in result.lines:
        normalized = _normalize(line.text)
        if normalized:
            lines.append(normalized)
    return lines


def probe() -> bool:
    """供 state 启动探测使用（§4.4）。"""
    return ocr_available()


def parse(path: Path, context: Any | None = None) -> list[Block]:
    """解析图片为逐行结构块（locator=page:1）；失败按 §5.2 转译。"""
    ocr_available()  # 触发探测（幂等），保证 state 上报与实际行为一致

    lines = _recognize(path)
    if not lines:
        raise DocMindError(E_INGEST_PARSE_FAILED, "图片中没有可提取的文字")

    blocks: list[Block] = []
    offset = 0
    for line in lines:
        start = offset
        text = line
        offset += len(text) + 1  # 行间以 \n 连接
        blocks.append(
            Block(
                locator="page:1",
                title_path=path.name,
                text=text,
                start_off=start,
                end_off=start + len(text),
            )
        )
    return blocks

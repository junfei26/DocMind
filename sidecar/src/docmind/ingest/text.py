"""文本文件读取与类型判定。

P1-1 起 PDF / Office 四类由 ingest/pdf.py 与 ingest/office.py 直接解析；
P1-5 起音频（audio.py）与图片（image.py）接入，扩展名以 AGENTS §11-D 为准。
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

# 可直接按纯文本读取的扩展名
TEXT_EXTS: frozenset[str] = frozenset(
    {
        ".txt",
        ".md",
        ".markdown",
        ".csv",
        ".tsv",
        ".json",
        ".jsonl",
        ".log",
        ".html",
        ".htm",
        ".xml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".toml",
        ".sql",
    }
)

# P1-1 已接入解析器的文档类
DOC_EXTS: frozenset[str] = frozenset({".pdf", ".docx", ".xlsx", ".pptx"})

# P1-5 已接入的媒体类
AUDIO_EXTS: frozenset[str] = frozenset({".mp3", ".wav", ".m4a"})
IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg"})

MAX_CHARS = 2_000_000


def kind_of(suffix: str) -> str:
    """返回 text | doc | audio | image | unknown。"""
    s = suffix.lower()
    if s in TEXT_EXTS:
        return "text"
    if s in DOC_EXTS:
        return "doc"
    if s in AUDIO_EXTS:
        return "audio"
    if s in IMAGE_EXTS:
        return "image"
    return "unknown"


def read_text(path: Path) -> tuple[str, str]:
    """按常见编码尝试读取文本，返回 (内容, 编码名)。

    读取失败抛 OSError 由调用方转成 E_INGEST_PARSE_FAILED。
    """
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ValueError("疑似二进制文件")

    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "latin-1"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        return _normalize(text), encoding
    # 兜底：替换非法字节，保证不中断整批索引
    return _normalize(raw.decode("utf-8", errors="replace")), "utf-8/replace"


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS]
    return text

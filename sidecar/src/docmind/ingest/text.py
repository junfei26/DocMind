"""文本文件读取与类型判定（M0 只覆盖纯文本类格式）。

PDF / Office / 音频 / 图片的解析器在 M1 接入（AGENTS.md §2.2），
这里先把"支持 / 待支持 / 不支持"三分，让跳过原因可解释。
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

# M0 可直接读取的纯文本类扩展名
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

# 契约支持但 M0 尚未接入解析器的格式
PENDING_EXTS: frozenset[str] = frozenset({".pdf", ".docx", ".xlsx", ".pptx"})

# 媒体类（需要 ASR / OCR）
MEDIA_EXTS: frozenset[str] = frozenset({".mp3", ".wav", ".m4a", ".png", ".jpg", ".jpeg"})

MAX_CHARS = 2_000_000


def kind_of(suffix: str) -> str:
    """返回 text | pending | media | unknown。"""
    s = suffix.lower()
    if s in TEXT_EXTS:
        return "text"
    if s in PENDING_EXTS:
        return "pending"
    if s in MEDIA_EXTS:
        return "media"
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

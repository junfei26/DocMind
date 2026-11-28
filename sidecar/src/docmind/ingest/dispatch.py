"""解析分发：按扩展名把文件转成结构块（locator + title_path + text）。

所有解析器的唯一入口；索引层不感知具体格式（AGENTS.md §3 ingest 职责边界）。
音频/图片需要数据目录上下文（模型缓存与默认数据目录），由 IngestContext 传入。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import E_INGEST_PARSE_FAILED, E_INPUT_UNSUPPORTED, DocMindError
from . import image, pdf
from . import text as text_ingest
from .audio import parse as parse_audio
from .blocks import Block, chunk_id_for
from .office import parse_docx, parse_pptx, parse_xlsx

__all__ = ["Block", "IngestContext", "chunk_id_for", "default_context", "parse_blocks"]


@dataclass(frozen=True)
class IngestContext:
    """媒体解析所需的运行上下文（数据目录 / 日志 / 取消检查 / 限制）。"""

    data_dir: Path
    logger: Any | None = None
    should_cancel: Any | None = None  # Callable[[], bool]，每片结束检查（P1-5 §4.1-3）
    max_file_mb: int = 500  # ingest.max_file_mb（§11-D）
    audio_max_minutes: int = 120  # ingest.audio_max_minutes（§11-D）


def default_context() -> IngestContext:
    """无显式上下文时的回退：DOCMIND_HOME 优先，其次 %LOCALAPPDATA%/DocMind（§6.3）。"""
    home = os.environ.get(
        "DOCMIND_HOME", str(Path(os.environ.get("LOCALAPPDATA", ".")) / "DocMind")
    )
    return IngestContext(data_dir=Path(home))


def parse_blocks(path: Path, context: IngestContext | None = None) -> list[Block]:
    """把单个文件解析为结构块；失败按 §5.2 转译为 DocMindError。"""
    kind = text_ingest.kind_of(path.suffix)
    if kind == "text":
        return _text_blocks(path)
    if kind == "doc":
        ext = path.suffix.lower()
        if ext == ".pdf":
            return pdf.parse(path)
        if ext == ".docx":
            return parse_docx(path)
        if ext == ".xlsx":
            return parse_xlsx(path)
        if ext == ".pptx":
            return parse_pptx(path)
    if kind == "audio":
        return parse_audio(path, context or default_context())
    if kind == "image":
        return image.parse(path, context or default_context())
    raise DocMindError(
        E_INPUT_UNSUPPORTED,
        f"不支持的文件类型：{path.suffix or '（无扩展名）'}",
        hint="支持 pdf / docx / xlsx / pptx / txt / md / csv / html / mp3 / wav / png / jpg 等",
    )


def _text_blocks(path: Path) -> list[Block]:
    """纯文本类：每个非空行一块，locator=line:N（§7.3，P1-1 登记）。"""
    try:
        text, _encoding = text_ingest.read_text(path)
    except (OSError, ValueError) as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "文本文件读取失败", details={"ext": path.suffix}
        ) from exc

    blocks: list[Block] = []
    offset = 0
    for line_no, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip()
        if stripped:
            blocks.append(
                Block(
                    locator=f"line:{line_no}",
                    title_path=path.name,
                    text=stripped,
                    start_off=offset,
                    end_off=offset + len(line),
                )
            )
        offset += len(line) + 1
    return blocks

"""解析分发：按扩展名把文件转成结构块（locator + title_path + text）。

所有解析器的唯一入口；索引层不感知具体格式（AGENTS.md §3 ingest 职责边界）。
"""

from __future__ import annotations

from pathlib import Path

from ..errors import E_INGEST_PARSE_FAILED, E_INPUT_UNSUPPORTED, DocMindError
from . import pdf
from . import text as text_ingest
from .blocks import Block, chunk_id_for
from .office import parse_docx, parse_pptx, parse_xlsx

__all__ = ["Block", "chunk_id_for", "parse_blocks"]


def parse_blocks(path: Path) -> list[Block]:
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
    raise DocMindError(
        E_INPUT_UNSUPPORTED,
        f"不支持的文件类型：{path.suffix or '（无扩展名）'}",
        hint="支持 pdf / docx / xlsx / pptx / txt / md / csv / html 等；音视频与图片在 P1-5 接入",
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

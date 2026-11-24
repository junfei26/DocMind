"""Office 解析：python-docx / openpyxl / python-pptx（AGENTS.md §2.2）。

locator 规范（§7.3，P1-1 登记）：Word→para:N；Excel→sheet:S{i}!r1:r{n}；PPT→slide:N。
重型依赖延迟导入，理由同 pdf.py。
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import E_INGEST_PARSE_FAILED, DocMindError
from .blocks import Block

_HEADING_RE = re.compile(r"^(?:Heading|标题)\s*(\d+)$")


# ---- Word -------------------------------------------------------------------
def parse_docx(path: Path) -> list[Block]:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "Word 文档无法读取", details={"ext": ".docx"}
        ) from exc

    blocks: list[Block] = []
    heading: list[str | None] = [None] * 9
    para_no = 0
    cur_start = 1
    cur_title = path.name
    cur_lines: list[str] = []

    def flush() -> None:
        text = "\n".join(cur_lines).strip()
        if text:
            blocks.append(
                Block(
                    locator=f"para:{cur_start}",
                    title_path=cur_title,
                    text=text,
                    start_off=0,
                    end_off=len(text),
                )
            )
        cur_lines.clear()

    for item in document.iter_inner_content():
        if isinstance(item, Table):
            for row in item.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    cur_lines.append(" | ".join(cells))
            continue

        assert isinstance(item, Paragraph)
        para_no += 1
        text = item.text.strip()
        level = _heading_level(item)
        if level:
            flush()
            heading[level - 1] = text
            for k in range(level, 9):
                heading[k] = None
            cur_start = para_no
            cur_title = " > ".join(t for t in heading[:level] if t) or path.name
            cur_lines.append(text)  # 标题本身参与检索与引用
            continue
        if not text:
            continue
        if not cur_lines:
            cur_start = para_no
        cur_lines.append(text)
    flush()
    return blocks


def _heading_level(paragraph: object) -> int | None:
    style = getattr(paragraph, "style", None)
    name = getattr(style, "name", "") or ""
    match = _HEADING_RE.match(name.strip())
    return int(match.group(1)) if match else None


# ---- Excel ------------------------------------------------------------------
def parse_xlsx(path: Path) -> list[Block]:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "Excel 工作簿无法读取", details={"ext": ".xlsx"}
        ) from exc

    blocks: list[Block] = []
    try:
        for s_idx, ws in enumerate(wb.worksheets, start=1):
            lines: list[str] = []
            last_row = 0
            # data_only=True：公式缓存缺失的单元格读出 None，按 §2.2 跳过
            for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                last_row = r_idx
                cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if cells:
                    lines.append(" | ".join(cells))
            text = "\n".join(lines).strip()
            if not text:
                continue
            blocks.append(
                Block(
                    locator=f"sheet:S{s_idx}!r1:r{max(last_row, 1)}",
                    title_path=str(ws.title),
                    text=text,
                    start_off=0,
                    end_off=len(text),
                )
            )
    finally:
        wb.close()
    return blocks


# ---- PowerPoint -------------------------------------------------------------
def parse_pptx(path: Path) -> list[Block]:
    from pptx import Presentation

    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "PowerPoint 无法读取", details={"ext": ".pptx"}
        ) from exc

    blocks: list[Block] = []
    for i, slide in enumerate(prs.slides, start=1):
        lines: list[str] = []
        title = ""
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            text = shape.text_frame.text.strip()
            if not text:
                continue
            if not title and shape == slide.shapes.title:
                title = text
            lines.append(text)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"[备注] {notes}")
        text = "\n".join(lines).strip()
        if not text:
            continue
        blocks.append(
            Block(
                locator=f"slide:{i}",
                title_path=title or path.name,
                text=text,
                start_off=0,
                end_off=len(text),
            )
        )
    return blocks

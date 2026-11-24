"""PDF 解析：pypdf 做加密检测与文本兜底，pdfplumber 做页级文本提取（AGENTS.md §2.2）。

重型依赖延迟导入：引擎冷启动路径（握手）不加载 pdfminer，只在真正解析时加载。
"""

from __future__ import annotations

from pathlib import Path

from ..errors import E_INGEST_ENCRYPTED, E_INGEST_PARSE_FAILED, DocMindError
from .blocks import Block


def parse(path: Path) -> list[Block]:
    import pdfplumber
    import pypdf

    try:
        reader = pypdf.PdfReader(str(path))
    except Exception as exc:
        raise DocMindError(
            E_INGEST_PARSE_FAILED, "PDF 文件无法读取", details={"ext": ".pdf"}
        ) from exc
    if reader.is_encrypted:
        raise DocMindError(E_INGEST_ENCRYPTED, "PDF 已加密", hint="请先解除密码保护再索引")

    blocks: list[Block] = []
    try:
        with pdfplumber.open(str(path)) as pdf:
            for i, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                if not text.strip():
                    # pdfplumber 对个别版式提取失败时退回 pypdf（§2.2 双库用途）
                    text = reader.pages[i - 1].extract_text() or ""
                text = _clean(text)
                if not text:
                    continue
                blocks.append(
                    Block(
                        locator=f"p{i}",
                        title_path=path.name,
                        text=text,
                        start_off=0,
                        end_off=len(text),
                    )
                )
    except DocMindError:
        raise
    except Exception as exc:
        raise DocMindError(E_INGEST_PARSE_FAILED, "PDF 解析失败", details={"ext": ".pdf"}) from exc

    if not blocks:
        raise DocMindError(
            E_INGEST_PARSE_FAILED,
            "PDF 没有可提取的文本层（可能是扫描件）",
            hint="扫描件需要 OCR，当前版本尚未接入",
        )
    return blocks


def _clean(text: str) -> str:
    return text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()

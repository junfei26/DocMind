"""解析器验收（P1-1）：真实样本断言「文本非空 + locator 形状 + 页码递增」。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docmind.errors import E_INGEST_ENCRYPTED, E_INGEST_PARSE_FAILED, DocMindError
from docmind.ingest import dispatch
from docmind.ingest.blocks import chunk_id_for

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "testdata" / "docs"


# ---- PDF --------------------------------------------------------------------
def test_pdf_blocks_have_text_and_increasing_pages() -> None:
    blocks = dispatch.parse_blocks(DOCS / "sample-spec.pdf")
    assert blocks, "PDF 至少解析出一个块"
    locators = [b.locator for b in blocks]
    assert locators == ["p1", "p2"], "locator 应为 p1/p2 且页码递增"
    numbers = [int(re.fullmatch(r"p(\d+)", b.locator).group(1)) for b in blocks]  # type: ignore[union-attr]
    assert numbers == sorted(set(numbers)), "页码严格递增且不重复"
    for block in blocks:
        assert block.text.strip(), "每页文本非空"
        assert block.title_path, "每块带 title_path"
    assert "Penalty clause" in blocks[1].text


# ---- PDF（中文 / ToUnicode）--------------------------------------------------
def test_cn_pdf_extracts_chinese_via_tounicode() -> None:
    """S-8：CJK 文本提取（ToUnicode CMap 非平凡映射）必须还原中文。"""
    blocks = dispatch.parse_blocks(DOCS / "采购合同-中文.pdf")
    assert blocks, "中文 PDF 至少解析出一个块"
    assert [b.locator for b in blocks] == ["p1"]
    text = blocks[0].text
    assert "违约金按合同总额的 0.5%/日" in text, "中文条款必须完整提取"
    assert "采购合同" in text and "合同编号" in text
    assert "(cid:" not in text, "ToUnicode 必须生效，不得回退到 CID 标签"
    assert blocks[0].title_path


def test_cn_pdf_pypdf_fallback_also_decodes_chinese() -> None:
    """S-8 双路径：pdfplumber 提取为空时走的 pypdf 回退，也必须还原中文。

    dispatch 优先用 pdfplumber，只有它返回空页才落到 pypdf；这条直接调 pypdf，
    避免"回退路径从未被执行"的假覆盖。
    """
    import pypdf

    reader = pypdf.PdfReader(str(DOCS / "采购合同-中文.pdf"))
    text = reader.pages[0].extract_text() or ""
    assert "违约金按合同总额" in text, "pypdf 回退路径必须能还原中文"
    assert "(cid:" not in text, "pypdf 也不得回退到 CID 标签"


# ---- Word -------------------------------------------------------------------
def test_docx_blocks_have_para_locator_and_title_path() -> None:
    blocks = dispatch.parse_blocks(DOCS / "采购合同.docx")
    assert blocks, "docx 至少解析出一个块"
    numbers = []
    for block in blocks:
        match = re.fullmatch(r"para:(\d+)", block.locator)
        assert match, f"locator 形状应为 para:N，得到 {block.locator}"
        numbers.append(int(match.group(1)))
        assert block.text.strip()
        assert block.title_path
    assert numbers == sorted(numbers), "段落序号递增"
    penalty = [b for b in blocks if "违约金按合同总额的 0.5%" in b.text]
    assert penalty, "违约金条款可检索"
    assert any("第三条 违约责任" in b.title_path for b in penalty)


# ---- Excel ------------------------------------------------------------------
def test_xlsx_blocks_have_sheet_locator_and_increasing_sheets() -> None:
    blocks = dispatch.parse_blocks(DOCS / "报价单.xlsx")
    assert blocks, "xlsx 至少解析出一个块"
    sheet_nums = []
    for block in blocks:
        match = re.fullmatch(r"sheet:S(\d+)!r(\d+):r(\d+)", block.locator)
        assert match, f"locator 形状应为 sheet:S1!r1:rN，得到 {block.locator}"
        sheet_nums.append(int(match.group(1)))
        assert int(match.group(2)) <= int(match.group(3)), "行号区间起止有序"
        assert block.text.strip()
        assert block.title_path
    assert sheet_nums == sorted(sheet_nums), "sheet 序号递增"
    assert "服务器" in blocks[0].text


# ---- PowerPoint -------------------------------------------------------------
def test_pptx_blocks_have_slide_locator_and_notes() -> None:
    blocks = dispatch.parse_blocks(DOCS / "项目汇报.pptx")
    assert blocks, "pptx 至少解析出一个块"
    locators = [b.locator for b in blocks]
    assert locators == ["slide:1", "slide:2"], "slide 序号递增"
    for block in blocks:
        assert block.text.strip()
        assert block.title_path
    assert "项目月度汇报" in blocks[0].title_path
    assert "[备注]" in blocks[0].text, "备注参与检索"


# ---- 通用契约 ----------------------------------------------------------------
def test_chunk_id_is_reproducible() -> None:
    """同一文件两次解析，chunk_id 必须一致（§7.3 可复现）。"""
    path = DOCS / "采购合同.docx"
    first = [
        chunk_id_for("采购合同.docx", b.locator, b.start_off, b.end_off)
        for b in dispatch.parse_blocks(path)
    ]
    second = [
        chunk_id_for("采购合同.docx", b.locator, b.start_off, b.end_off)
        for b in dispatch.parse_blocks(path)
    ]
    assert first == second
    assert all(len(cid) == 40 and int(cid, 16) >= 0 for cid in first)


def test_text_blocks_are_per_line(tmp_path: Path) -> None:
    path = tmp_path / "demo.txt"
    path.write_text("第一行\n\n第三行\n", encoding="utf-8")
    blocks = dispatch.parse_blocks(path)
    assert [b.locator for b in blocks] == ["line:1", "line:3"]
    assert blocks[0].start_off == 0
    assert blocks[1].start_off == len("第一行\n\n")
    assert blocks[1].end_off == blocks[1].start_off + len("第三行")


def test_encrypted_pdf_maps_to_dedicated_code(tmp_path: Path) -> None:
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt(user_password="secret")  # noqa: S106 —— 测试用假密码
    encrypted = tmp_path / "encrypted.pdf"
    with encrypted.open("wb") as fh:
        writer.write(fh)

    with pytest.raises(DocMindError) as excinfo:
        dispatch.parse_blocks(encrypted)
    assert excinfo.value.code == E_INGEST_ENCRYPTED


def test_corrupt_docx_maps_to_parse_failed(tmp_path: Path) -> None:
    path = tmp_path / "broken.docx"
    path.write_bytes(b"this is not a zip archive")
    with pytest.raises(DocMindError) as excinfo:
        dispatch.parse_blocks(path)
    assert excinfo.value.code == E_INGEST_PARSE_FAILED


def test_unsupported_extension_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "movie.xyz"
    path.write_text("irrelevant", encoding="utf-8")
    with pytest.raises(DocMindError):
        dispatch.parse_blocks(path)

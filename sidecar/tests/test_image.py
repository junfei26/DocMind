"""图片 OCR 单测（P1-5）：真实样本；系统语言包缺失则 SKIP 并说明。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from docmind.errors import E_INGEST_PARSE_FAILED, DocMindError
from docmind.ingest.dispatch import parse_blocks

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "testdata" / "docs"


@pytest.fixture()
def ocr_ready() -> None:
    # CI（GitHub Windows runner）只有非中文 OCR 引擎：能"识别"但输出乱码，
    # 与 smoke 同一开关整体跳过；本机默认仍跑真实中文 OCR 断言。
    if os.environ.get("DOCMIND_SMOKE_SKIP_IMAGE") == "1":
        pytest.skip("CI 跳过图片 OCR（runner 无中文 OCR 语言包）")
    from docmind.ingest.image import ocr_available

    if not ocr_available():
        pytest.skip("系统未安装 OCR 语言包（Windows.Media.OCR 不可用）")


def test_png_lines_have_page_locator_and_contract_keywords(ocr_ready: None) -> None:
    blocks = parse_blocks(DOCS / "sample.png")
    assert blocks, "图片应产出至少一个 OCR 块"
    for block in blocks:
        assert block.locator == "page:1"
        assert block.text.strip()
        assert block.title_path == "sample.png"
    text = "".join(block.text for block in blocks)
    assert "违约金" in text, f"OCR 文本应含「违约金」: {text!r}"
    # 归一化：汉字之间不得有空格（§4.2-3）
    for block in blocks:
        import re

        assert not re.search(r"[\u4e00-\u9fff]\s+[\u4e00-\u9fff]", block.text), (
            f"汉字间空格未归一化: {block.text!r}"
        )


def test_png_chunk_ids_are_reproducible(ocr_ready: None) -> None:
    first = parse_blocks(DOCS / "sample.png")
    second = parse_blocks(DOCS / "sample.png")
    assert [(b.locator, b.start_off, b.end_off) for b in first] == [
        (b.locator, b.start_off, b.end_off) for b in second
    ]


def test_blank_image_maps_to_parse_failed(ocr_ready: None, tmp_path: Path) -> None:
    from PIL import Image

    blank = tmp_path / "blank.png"
    Image.new("RGB", (200, 100), "white").save(blank)
    with pytest.raises(DocMindError) as excinfo:
        parse_blocks(blank)
    assert excinfo.value.code == E_INGEST_PARSE_FAILED


def test_corrupt_image_maps_to_parse_failed(tmp_path: Path) -> None:
    bad = tmp_path / "broken.png"
    bad.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage")
    with pytest.raises(DocMindError) as excinfo:
        parse_blocks(bad)
    assert excinfo.value.code == E_INGEST_PARSE_FAILED

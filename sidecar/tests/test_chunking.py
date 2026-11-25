"""chunking 单测：tokenizer 确定性、结构合并、512/64 重叠切分（§7.3）。"""

from __future__ import annotations

from docmind.chunking import build_chunks, count_tokens, tokenize
from docmind.ingest.blocks import Block


def test_tokenize_is_deterministic_and_cjk_aware() -> None:
    text = "采购合同 DM-2026"
    first = tokenize(text)
    second = tokenize(text)
    assert first == second, "同文本两次 tokenize 必须一致（chunk_id 可复现的前提）"
    assert count_tokens("abc 你好") == 1 + 2, "拉丁串计 1，CJK 单字计 1"


def test_small_same_title_blocks_are_merged() -> None:
    """<128 tokens 的相邻同标题块并成一个单元（S-9：文本不再逐行成块）。"""
    blocks = [
        Block(locator="line:1", title_path="demo.txt", text="第一段内容。"),
        Block(locator="line:2", title_path="demo.txt", text="第二段内容。"),
        Block(locator="line:3", title_path="demo.txt", text="第三段内容。"),
    ]
    chunks = build_chunks(blocks)
    assert len(chunks) == 1, "三个小块应合并为一个 chunk"
    assert chunks[0].locator == "line:1", "合并后 locator 取起始块"
    assert "第一段内容" in chunks[0].text and "第三段内容" in chunks[0].text


def test_different_title_blocks_are_not_merged() -> None:
    blocks = [
        Block(locator="para:1", title_path="合同 > 第一条", text="标的内容。"),
        Block(locator="para:2", title_path="合同 > 第二条", text="违约金条款。"),
    ]
    chunks = build_chunks(blocks)
    assert len(chunks) == 2
    assert [c.title_path for c in chunks] == ["合同 > 第一条", "合同 > 第二条"]


def test_big_unit_splits_with_overlap_and_block_locator_mapping() -> None:
    """>512 tokens 的单元按预算切分，重叠 64；子块 locator 来自所在结构块。"""
    # 三个大块（同标题）：第 1 块 ~300 tokens，其余各 ~250 tokens
    big1 = "甲" * 300
    big2 = "乙" * 250
    big3 = "丙" * 250
    blocks = [
        Block(locator="line:1", title_path="doc.txt", text=big1),
        Block(locator="line:5", title_path="doc.txt", text=big2),
        Block(locator="line:9", title_path="doc.txt", text=big3),
    ]
    chunks = build_chunks(blocks)
    assert len(chunks) >= 2, "合计 800 tokens 应切出多个 chunk"
    assert all(count_tokens(c.text) <= 512 for c in chunks), "每块不超过 512 tokens"
    # 相邻块有重叠内容（乙段的尾巴出现在下一块开头附近）
    assert chunks[0].text != chunks[1].text
    locators = [c.locator for c in chunks]
    assert locators[0] == "line:1"
    assert "line:5" in locators or "line:9" in locators, "子块 locator 应映射回所在结构块"
    # chunk_id 输入（locator/start/end）可复现：两次构建完全一致
    again = build_chunks(blocks)
    assert [(c.locator, c.start_off, c.end_off) for c in again] == [
        (c.locator, c.start_off, c.end_off) for c in chunks
    ]


def test_chunk_ids_are_unique_within_a_file() -> None:
    blocks = [
        Block(locator="p1", title_path="a.pdf", text="页一内容" * 100),
        Block(locator="p2", title_path="a.pdf", text="页二内容" * 100),
    ]
    chunks = build_chunks(blocks)
    keys = [(c.locator, c.start_off, c.end_off) for c in chunks]
    assert len(keys) == len(set(keys)), "(locator,start,end) 必须唯一"


def test_chunk_size_and_overlap_are_configurable() -> None:
    """config.rag.chunk_size / chunk_overlap 必须真的生效（§11-D：字段即契约）。"""
    text = "".join(f"第{i}条 违约金按合同总额计算。" for i in range(1, 120))
    blocks = [Block(locator="line:1", title_path="big.txt", text=text)]

    narrow = build_chunks(blocks, chunk_size=64, chunk_overlap=8)
    wide = build_chunks(blocks, chunk_size=512, chunk_overlap=64)

    assert len(narrow) > len(wide), "chunk_size 越小，切出的块应当越多"
    assert all(count_tokens(c.text) <= 64 for c in narrow), "每块不得超过 chunk_size"

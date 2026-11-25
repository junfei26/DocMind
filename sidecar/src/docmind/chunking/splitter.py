"""结构优先切块（AGENTS.md §7.3）：

1. 合并：相邻同 title_path 且合计 < 128 tokens 的结构块并成一个单元；
2. 切分：单元超过 512 tokens 时按 token 预算切分，重叠 64 tokens，
   边界优先落在换行/空白处，避免语义截断；
3. 每个最终块的 locator 取"起始字符所在结构块"的 locator（页码/段落仍然可定位），
   chunk_id 由 store 按 sha1(rel|locator|start|end) 生成，天然可复现。

这同时解决 backlog S-9：文本类不再"每行一块"，而是按段落累积。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..ingest.blocks import Block
from .tokenizer import Token, count_tokens, tokenize

CHUNK_SIZE = 512
CHUNK_OVERLAP = 64
MERGE_TARGET = 128

# 只有行/段落类 locator 允许合并（S-9 的目标场景）；
# 页/sheet/slide 的边界本身是引用语义（页码、工作表、幻灯片），必须保持独立。
_MERGEABLE_RE = re.compile(r"^(line|para):\d+")


@dataclass(frozen=True)
class _Unit:
    """合并后的结构单元。"""

    title_path: str
    text: str
    # unit 文本内每个结构块的 (字符起点, locator)，用于把 token 位置映射回 locator
    block_anchors: list[tuple[int, str]]


def build_chunks(
    blocks: list[Block], chunk_size: int = CHUNK_SIZE, chunk_overlap: int = CHUNK_OVERLAP
) -> list[Block]:
    """切块入口；chunk_size/overlap 由调用方按 config.rag 传入（§11-D）。"""
    units = _merge_blocks(blocks)
    out: list[Block] = []
    for unit in units:
        out.extend(_split_unit(unit, chunk_size, chunk_overlap))
    return out


# ---- 1. 合并 ----------------------------------------------------------------
def _merge_blocks(blocks: list[Block]) -> list[_Unit]:
    units: list[_Unit] = []
    cur_lines: list[str] = []
    cur_anchors: list[tuple[int, str]] = []
    cur_title = ""
    cur_tokens = 0

    def flush() -> None:
        nonlocal cur_lines, cur_anchors, cur_tokens
        if cur_lines:
            units.append(
                _Unit(
                    title_path=cur_title,
                    text="\n".join(cur_lines),
                    block_anchors=cur_anchors,
                )
            )
        cur_lines = []
        cur_anchors = []
        cur_tokens = 0

    for block in blocks:
        if block.is_empty():
            continue
        mergeable = _MERGEABLE_RE.match(block.locator) is not None
        same_title = cur_lines and block.title_path == cur_title
        small_enough = cur_tokens + count_tokens(block.text) <= MERGE_TARGET
        if mergeable and same_title and cur_tokens and small_enough:
            pass  # 继续并入当前单元
        elif cur_lines:
            flush()
        if not cur_lines:
            cur_title = block.title_path
        offset = sum(len(line) + 1 for line in cur_lines)
        cur_anchors.append((offset, block.locator))
        cur_lines.append(block.text)
        cur_tokens += count_tokens(block.text)
    flush()
    return units


# ---- 2. 切分 ----------------------------------------------------------------
def _split_unit(unit: _Unit, chunk_size: int, chunk_overlap: int) -> list[Block]:
    tokens = tokenize(unit.text)
    if not tokens:
        return []
    return _chunks_from_tokens(unit, tokens, chunk_size, chunk_overlap)


def _chunks_from_tokens(
    unit: _Unit, tokens: list[Token], chunk_size: int, chunk_overlap: int
) -> list[Block]:
    chunks: list[Block] = []
    start = 0
    total = len(tokens)
    while start < total:
        end = min(start + chunk_size, total)
        cut = _prefer_natural_boundary(unit.text, tokens, start, end)
        first, last = tokens[start], tokens[cut - 1]
        text = unit.text[first.start : last.end].strip()
        if text:
            chunks.append(
                Block(
                    locator=_locator_at(unit, first.start),
                    title_path=unit.title_path,
                    text=text,
                    start_off=first.start,
                    end_off=last.end,
                )
            )
        if cut >= total:
            break
        # 重叠：下一个窗口回退 chunk_overlap 个 token，至少前进 1
        start = max(cut - chunk_overlap, start + 1)
    return chunks


def _prefer_natural_boundary(text: str, tokens: list[Token], start: int, end: int) -> int:
    """在 [start, end) 内找更好的切点：末段换行 > 空白 > 原始硬切。"""
    if end >= len(tokens):
        return end
    hard = end
    window_start = tokens[start].start
    # 从窗口后半段往前找最后一个换行
    tail_start = tokens[(start + end) // 2].start
    nl = text.rfind("\n", tail_start, tokens[end - 1].end)
    if nl > window_start:
        # 切在换行处：最后一个完整 token 的 end <= nl
        cut = start
        for i in range(start, end):
            if tokens[i].end <= nl:
                cut = i + 1
            else:
                break
        if cut > start:
            return cut
    sp = text.rfind(" ", tail_start, tokens[end - 1].end)
    if sp > window_start:
        for i in range(start, end):
            if tokens[i].start >= sp:
                return max(i, start + 1)
    return hard


def _locator_at(unit: _Unit, char_pos: int) -> str:
    locator = unit.block_anchors[0][1]
    for anchor_pos, anchor_locator in unit.block_anchors:
        if anchor_pos <= char_pos:
            locator = anchor_locator
        else:
            break
    return locator

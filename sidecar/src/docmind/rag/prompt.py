"""Prompt 构建（AGENTS.md §7.5）。

- 模板全部放 rag/prompts/*.md，禁止在 .py 里拼长字面量；
- jinja2.StrictUndefined：变量缺失立刻报错，不允许静默渲染出空提示词；
- 禁止裸 f-string 拼 prompt。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

INSTRUCTIONS = (
    "1. 只依据下方参考资料回答，不得使用资料之外的知识。"
    "2. 如果资料不足以回答，直接说明「未在所选文件中找到相关内容」。"
    "3. 引用资料时在句末标注角标 [n]，n 对应资料条目编号；不得编造编号，不得输出文件路径。"
    "4. 输出语言跟随用户提问的语言。"
)

# 模板目录：开发态在包内；PyInstaller 冻结后数据文件解包到 _MEIPASS/docmind/rag/prompts
_PROMPTS_DIR = (
    Path(str(getattr(sys, "_MEIPASS", ""))) / "docmind" / "rag" / "prompts"
    if getattr(sys, "frozen", False)
    else Path(__file__).parent / "prompts"
)

_templates: dict[str, Any] = {}


def _env() -> Any:
    """jinja2 懒加载（引擎冷启动不 import 重型依赖）。

    autoescape=False：渲染的是提示词纯文本而非 HTML（S701 noqa）。
    """
    from jinja2 import Environment, StrictUndefined  # noqa: S701

    return Environment(  # noqa: S701 —— 提示词纯文本渲染，非 HTML
        undefined=StrictUndefined, autoescape=False, keep_trailing_newline=True
    )


def render_prompt(name: str, **variables: str) -> str:
    """渲染指定模板；模板缺失/变量缺失都会抛错（fail loud）。"""
    template = _templates.get(name)
    if template is None:
        path = _PROMPTS_DIR / name
        template = _env().from_string(path.read_text(encoding="utf-8"))
        _templates[name] = template
    return str(template.render(**variables))


def build_answer_prompt(question: str, context: str) -> str:
    """组装问答模板（question/context/instructions 三个契约变量，§7.5）。"""
    return render_prompt("answer.md", question=question, context=context, instructions=INSTRUCTIONS)

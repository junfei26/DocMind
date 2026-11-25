"""切块：结构优先（§7.3）——小结构块合并、大结构块按 token 预算重叠切分。"""

from .splitter import build_chunks
from .tokenizer import count_tokens, tokenize

__all__ = ["build_chunks", "count_tokens", "tokenize"]

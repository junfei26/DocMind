"""请求体模型：替代 M0 http_types.RequestContext 的手写校验。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..index.store import RootSpec


class RootSpecIn(BaseModel):
    """一个待索引的已授权根（由 P1 传入）。"""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    display_name: str = ""
    is_dir: bool = True

    def to_spec(self) -> RootSpec:
        return RootSpec(
            id=self.id,
            path=self.path,
            display_name=self.display_name,
            is_dir=self.is_dir,
        )


class IndexOptions(BaseModel):
    """切块与解析限制（来自 P1 的 config.yaml rag / ingest 段；缺省用契约默认值）。"""

    model_config = ConfigDict(extra="ignore")

    chunk_size: int = Field(default=512, ge=64, le=4096)
    chunk_overlap: int = Field(default=64, ge=0, le=1024)
    max_file_mb: int = Field(default=500, ge=1, le=10240)
    audio_max_minutes: int = Field(default=120, ge=1, le=600)


class IndexStartRequest(BaseModel):
    """POST /v1/index 请求体。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""
    roots: list[RootSpecIn] = Field(min_length=1)
    options: IndexOptions = Field(default_factory=IndexOptions)


class LLMParams(BaseModel):
    """OpenAI 兼容端点参数（来自 P1 的 config.yaml；Key 走 X-LLM-Key 头）。"""

    model_config = ConfigDict(extra="ignore")

    base_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=1, le=32768)
    timeout_seconds: int = Field(default=120, ge=1, le=600)


class RAGOptions(BaseModel):
    """检索参数（来自 P1 的 config.yaml rag 段）。"""

    model_config = ConfigDict(extra="ignore")

    min_score: float = Field(default=0.5, ge=0.0, le=1.0)
    max_context_tokens: int = Field(default=6000, ge=256, le=32000)


class QueryRequest(BaseModel):
    """POST /v1/query 请求体。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""
    question: str
    root_ids: list[str] = Field(default_factory=list)
    top_k: int = Field(default=8, ge=1, le=100)
    llm: LLMParams | None = None
    rag: RAGOptions = Field(default_factory=RAGOptions)


class TraceOnlyRequest(BaseModel):
    """只带 trace_id 的通用请求体（如 /v1/admin/shutdown，允许缺省）。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""


class AudioModelDownloadRequest(BaseModel):
    """POST /v1/models/audio/download 请求体（name 空 = 当前配置档位）。"""

    model_config = ConfigDict(extra="ignore")

    name: str = ""

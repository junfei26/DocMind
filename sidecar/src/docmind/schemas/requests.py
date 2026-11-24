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


class IndexStartRequest(BaseModel):
    """POST /v1/index 请求体。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""
    roots: list[RootSpecIn] = Field(min_length=1)


class QueryRequest(BaseModel):
    """POST /v1/query 请求体。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""
    question: str
    root_ids: list[str] = Field(default_factory=list)
    top_k: int = Field(default=8, ge=1, le=100)


class TraceOnlyRequest(BaseModel):
    """只带 trace_id 的通用请求体（如 /v1/admin/shutdown，允许缺省）。"""

    model_config = ConfigDict(extra="ignore")

    trace_id: str = ""

"""API 边界的 Pydantic 模型（AGENTS.md §4.3：边界唯一真相）。

请求/响应字段名一律 snake_case（§4.1）；新增字段先同步 docs/openapi.yaml。
"""

from .requests import (
    AudioModelDownloadRequest,
    IndexOptions,
    IndexStartRequest,
    QueryRequest,
    RootSpecIn,
    TraceOnlyRequest,
)
from .responses import (
    AudioModelStatusResponse,
    CapabilitiesResponse,
    CompactResponse,
    HealthResponse,
    IndexStartResponse,
    JobCancelResponse,
    JobStatusResponse,
    ShutdownResponse,
)

__all__ = [
    "AudioModelDownloadRequest",
    "AudioModelStatusResponse",
    "CapabilitiesResponse",
    "CompactResponse",
    "HealthResponse",
    "IndexOptions",
    "IndexStartRequest",
    "IndexStartResponse",
    "JobCancelResponse",
    "JobStatusResponse",
    "QueryRequest",
    "RootSpecIn",
    "ShutdownResponse",
    "TraceOnlyRequest",
]

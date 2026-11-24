"""DocMind 本地引擎（P2 sidecar）。

M0 用标准库实现 HTTP 服务，零第三方依赖；M1 迁移到 FastAPI（docs/adr/0001-m0-scope.md）。
"""

__all__ = ["VERSION"]

VERSION = "0.1.0"

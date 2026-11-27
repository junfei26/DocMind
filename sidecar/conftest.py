"""把 pytest 的临时根目录固定在仓库 `.cache/pytest`。

背景：默认 basetemp 落在 `sidecar/` 时会生成 `pytest-of-<user>` / `tmp*`，它们带异常
ACL，会让 `go build ./...` 报 `open sidecar/pytest-of-*: Access is denied`（2026-11-25、
2026-11-27 两次踩到）。`scripts/env.ps1` 里改 TMP 只在「先 source 再跑」时有效，本文件
不依赖调用方式。

注意：pytest 对 basetemp 只做不带 parents 的 mkdir，所以这里先自己建好父目录。
"""

from __future__ import annotations

from pathlib import Path

_SIDECAR_DIR = Path(__file__).resolve().parent
_BASE_TEMP = _SIDECAR_DIR.parent / ".cache" / "pytest"


def pytest_configure(config) -> None:  # type: ignore[no-untyped-def]
    """未显式传 --basetemp 时，改用仓库内绝对路径。"""
    if config.option.basetemp is None:
        _BASE_TEMP.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(_BASE_TEMP)

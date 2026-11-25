"""index.db 迁移运行器：按 NNNN_<描述>.sql 前缀递增应用（AGENTS.md §4.5）。

与 Go 侧 internal/store 的行为保持同构：schema_migrations 记录版本，
每个迁移一个事务，永不修改已合入的迁移文件。
"""

from __future__ import annotations

import datetime as _dt
import re
import sqlite3
from pathlib import Path
from typing import Any, Final

_MIGRATIONS_DIR: Final[Path] = Path(__file__).parent / "migrations"
_VERSION_RE = re.compile(r"^(\d{4})_")


def now_string() -> str:
    """UTC RFC3339 毫秒（AGENTS.md §4.1）。"""
    now = _dt.datetime.now(_dt.UTC)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def apply_migrations(
    conn: sqlite3.Connection,
    migrations_dir: Path | None = None,
    on_skip: Any | None = None,
) -> None:
    """把 migrations_dir 下未应用的迁移依次应用到 conn。

    约定：conn 处于 autocommit（isolation_level=None）；每个迁移用
    BEGIN/COMMIT 包成单事务，中途失败整体回滚。
    on_skip(name, exc) 用于可跳过的迁移（如 sqlite-vec 扩展缺失时的
    vec_chunks：不记录版本、下次启动重试）；未提供回调则照常抛错。
    """
    directory = migrations_dir or _MIGRATIONS_DIR
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
             version    INTEGER PRIMARY KEY,
             applied_at TEXT NOT NULL
           )"""
    )
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
    current = int(row[0]) if row else 0

    names = sorted(p.name for p in directory.glob("*.sql") if _VERSION_RE.match(p.name))
    for name in names:
        match = _VERSION_RE.match(name)
        assert match is not None  # glob 已按 _VERSION_RE 过滤
        version = int(match.group(1))
        if version <= current:
            continue
        body = (directory / name).read_text(encoding="utf-8")
        # applied_at 只可能是安全字符集（RFC3339），此处内插无注入面
        marker = (
            f"INSERT INTO schema_migrations (version, applied_at) "  # noqa: S608
            f"VALUES ({version}, '{now_string()}');"
        )
        script = f"BEGIN;\n{body}\n{marker}\nCOMMIT;"
        try:
            conn.executescript(script)
        except sqlite3.OperationalError as exc:
            conn.execute("ROLLBACK")
            if "no such module" in str(exc).lower() and on_skip is not None:
                on_skip(name, exc)  # 如 vec0：扩展缺失，跳过且不记录版本
                continue
            raise
        except Exception:
            conn.execute("ROLLBACK")
            raise

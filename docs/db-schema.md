# 数据库结构（规划，M1 落地）

M0 用 `roots.json` 与 `index.json`（见 ADR 0001）。本文件是 M1 的目标结构，
表名/列名遵守 AGENTS.md §4.5。

## app.db（唯一写入方：P1）

```sql
-- 迁移版本
CREATE TABLE schema_migrations (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

-- 已授权根目录（用户选择的文件/文件夹）
CREATE TABLE roots (
  id           TEXT PRIMARY KEY,           -- UUIDv7
  path         TEXT NOT NULL,              -- 绝对路径
  display_name TEXT NOT NULL,
  is_dir       INTEGER NOT NULL,
  file_count   INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  deleted_at   TEXT                        -- 软删
);
CREATE UNIQUE INDEX uq_roots_path ON roots(path);

-- 会话
CREATE TABLE sessions (
  id         TEXT PRIMARY KEY,
  title      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- 消息（含引用快照，避免索引变动后引用失效）
CREATE TABLE messages (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id),
  role       TEXT NOT NULL CHECK (role IN ('user','assistant')),
  content    TEXT NOT NULL,
  citations  TEXT,                         -- JSON 数组快照
  no_hit     INTEGER NOT NULL DEFAULT 0,
  trace_id   TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_messages_session ON messages(session_id, created_at);

-- 设置（非密钥项）
CREATE TABLE settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
```

## index.db（唯一写入方：P2）

```sql
CREATE TABLE files (
  doc_id      TEXT PRIMARY KEY,
  root_id     TEXT NOT NULL,
  rel_path    TEXT NOT NULL,
  abs_path    TEXT NOT NULL,
  ext         TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime_ns    INTEGER NOT NULL,
  sha256      TEXT,
  indexed_at  TEXT NOT NULL,
  deleted_at  TEXT
);
CREATE UNIQUE INDEX uq_files_root_rel ON files(root_id, rel_path);

CREATE TABLE chunks (
  chunk_id    TEXT PRIMARY KEY,             -- sha1(rel|locator|start|end)
  doc_id      TEXT NOT NULL REFERENCES files(doc_id),
  locator     TEXT NOT NULL,                -- p12 / sheet:S1!r4:r30 / t00:01:23-00:01:58
  title_path  TEXT NOT NULL DEFAULT '',
  start_off   INTEGER NOT NULL,
  end_off     INTEGER NOT NULL,
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE INDEX idx_chunks_doc ON chunks(doc_id);

-- sqlite-vec 虚拟表（维度随嵌入模型固定）
CREATE VIRTUAL TABLE vec_chunks USING vec0(
  chunk_id TEXT PRIMARY KEY,
  embedding FLOAT[512]
);

-- 关键词兜底
CREATE VIRTUAL TABLE fts_chunks USING fts5(
  chunk_id UNINDEXED, text, tokenize='unicode61'
);
```

## 规则

- 时间一律 UTC，ISO8601 带毫秒；本地化只在前端做。
- 迁移文件 `NNNN_<描述>.sql` 只增不改；破坏性变更必须先备份。
- 两个库分属两个进程，**禁止跨进程同时写同一个库文件**（AGENTS.md §3.1）。

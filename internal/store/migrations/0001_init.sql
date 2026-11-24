-- 0001: app.db 初始结构（P0-2，对应 docs/db-schema.md）。
-- 注意：path 的唯一索引必须大小写不敏感（Windows 路径不区分大小写，AGENTS.md §4.6）。
CREATE TABLE IF NOT EXISTS roots (
  id           TEXT PRIMARY KEY,           -- UUIDv7
  path         TEXT NOT NULL,              -- 绝对路径（保留用户原始大小写）
  display_name TEXT NOT NULL,
  is_dir       INTEGER NOT NULL DEFAULT 0,
  file_count   INTEGER NOT NULL DEFAULT 0,
  indexed_at   TEXT,                       -- 最近一次索引完成时间
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  deleted_at   TEXT                        -- 预留软删；当前 Remove 为硬删（避免路径唯一索引占用）
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_roots_path ON roots(path COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS sessions (
  id         TEXT PRIMARY KEY,             -- UUIDv7
  title      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- 消息（citations 存 JSON 数组快照，避免索引变动后引用失效）
CREATE TABLE IF NOT EXISTS messages (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id),
  role       TEXT NOT NULL CHECK (role IN ('user','assistant')),
  content    TEXT NOT NULL,
  citations  TEXT,
  no_hit     INTEGER NOT NULL DEFAULT 0,
  trace_id   TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

-- 设置（非密钥项；API Key 只进 Windows 凭据管理器，AGENTS.md §8.2-10）
CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

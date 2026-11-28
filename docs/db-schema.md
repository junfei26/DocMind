# 数据库结构（落地态，P0-2）

两个库分属两个进程：`app.db`（唯一写入方 P1）与 `index.db`（唯一写入方 P2），
**禁止跨进程同时写同一个库文件**（AGENTS.md §3.1）。

迁移文件只增不改（`NNNN_<描述>.sql`，四位递增）：
- P1：`internal/store/migrations/`，经 `store.OpenDB` 的嵌入迁移运行器应用；
- P2：`sidecar/src/docmind/index/migrations/`，经 `index/migrate.py` 应用。
破坏性变更必须先备份。

## app.db（P1，`<data>/db/app.db`）

```sql
-- 迁移版本（由迁移运行器写入）
CREATE TABLE schema_migrations (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

-- 已授权根目录（用户选择的文件/文件夹）
CREATE TABLE roots (
  id           TEXT PRIMARY KEY,           -- UUIDv7
  path         TEXT NOT NULL,              -- 绝对路径（保留用户原始大小写）
  display_name TEXT NOT NULL,
  is_dir       INTEGER NOT NULL,
  file_count   INTEGER NOT NULL DEFAULT 0,
  indexed_at   TEXT,                       -- 最近一次索引完成时间
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  deleted_at   TEXT                        -- 预留软删；当前 Remove 为硬删（避免路径唯一索引被占用）
);
-- Windows 路径不区分大小写，唯一索引必须 NOCASE（AGENTS.md §4.6）
CREATE UNIQUE INDEX uq_roots_path ON roots(path COLLATE NOCASE);

-- 会话（P1-3/P2-1 起写入）
CREATE TABLE sessions (
  id         TEXT PRIMARY KEY,
  title      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- 消息（citations 存 JSON 数组快照，避免索引变动后引用失效；P2-1b 起由 Ask 写入）
CREATE TABLE messages (
  id            TEXT PRIMARY KEY,
  session_id    TEXT NOT NULL REFERENCES sessions(id),
  role          TEXT NOT NULL CHECK (role IN ('user','assistant')),
  content       TEXT NOT NULL,
  citations     TEXT,
  no_hit        INTEGER NOT NULL DEFAULT 0,
  trace_id      TEXT,
  created_at    TEXT NOT NULL,
  finish_reason TEXT NOT NULL DEFAULT 'stop'  -- stop / cancelled / error（P2-1b 迁移 0002）
);
CREATE INDEX idx_messages_session ON messages(session_id, created_at);

-- 设置（非密钥项；API Key 只进 Windows 凭据管理器）
CREATE TABLE settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
```

连接参数：`journal_mode=WAL`、`busy_timeout=5000`、`foreign_keys=ON`。
M0 的 `roots.json` 会在首次启动时一次性导入（`Roots.ImportLegacy`，幂等）。

## index.db（P2，`<data>/index/index.db`）

```sql
CREATE TABLE schema_migrations (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

CREATE TABLE files (
  doc_id      TEXT PRIMARY KEY,           -- sha1(root_id|rel_path)
  root_id     TEXT NOT NULL,
  rel_path    TEXT NOT NULL,              -- '/' 分隔、NFC 归一
  abs_path    TEXT NOT NULL,
  ext         TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime_ns    INTEGER NOT NULL,
  sha256      TEXT,                       -- P1-2 增量校验用，先留空
  indexed_at  TEXT NOT NULL,
  deleted_at  TEXT
);
CREATE UNIQUE INDEX uq_files_root_rel ON files(root_id, rel_path);

-- P1-2 结构化切块的落点；P0-2 只建表不写入
CREATE TABLE chunks (
  chunk_id    TEXT PRIMARY KEY,           -- sha1(rel_path|locator|start|end)
  doc_id      TEXT NOT NULL REFERENCES files(doc_id),
  locator     TEXT NOT NULL,              -- p12 / sheet:S1!r4:r30 / t00:01:23-00:01:58
  title_path  TEXT NOT NULL DEFAULT '',
  start_off   INTEGER NOT NULL,
  end_off     INTEGER NOT NULL,
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE INDEX idx_chunks_doc ON chunks(doc_id);

-- 关键词兜底（BM25，P1-2 起写入）；text 列存 CJK bigram 预处理后的文本
-- （unicode61 分词器下中文不可分词，索引与查询两侧统一 2-gram）
CREATE VIRTUAL TABLE fts_chunks USING fts5(
  chunk_id UNINDEXED, text, tokenize='unicode61'
);

-- 向量检索（P1-2 迁移 0002 创建；需要先加载 sqlite-vec 扩展，
-- 扩展不可用时该迁移被跳过并告警，FTS 兜底仍完整可用）
CREATE VIRTUAL TABLE vec_chunks USING vec0(
  chunk_id TEXT PRIMARY KEY,
  embedding FLOAT[512] distance_metric=cosine
);
```

- `vec_chunks` 维度随默认嵌入模型 bge-small-zh-v1.5（512）；写入格式为
  float32 紧凑 BLOB（`struct.pack`）。同 chunk_id 重复索引不重算（向量缓存）。
- 全文缓存目录 `index/text/` 仅在 M0→P1 升级导入时读取（旧数据转成单个
  line:1 块），新索引不再写该目录。

## 规则

- 时间一律 UTC，ISO8601 带毫秒（`YYYY-MM-DDTHH:MM:SS.mmmZ`）；本地化只在前端做。
- 迁移文件 `NNNN_<描述>.sql` 只增不改；破坏性变更必须先备份。
- 连接必须显式设置 WAL / busy_timeout / foreign_keys（两侧运行器已内置）。

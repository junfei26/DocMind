-- 0001: index.db 初始结构（P0-2，对应 docs/db-schema.md）。
-- vec_chunks（sqlite-vec 虚拟表）在 P1-2 接入 sqlite-vec 后由 0002 迁移创建，
-- 因为 vec0 需要先加载扩展才能建表。
CREATE TABLE IF NOT EXISTS files (
  doc_id      TEXT PRIMARY KEY,           -- sha1(root_id|rel_path)
  root_id     TEXT NOT NULL,
  rel_path    TEXT NOT NULL,              -- '/' 分隔、NFC 归一（AGENTS.md §7.2）
  abs_path    TEXT NOT NULL,
  ext         TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime_ns    INTEGER NOT NULL,
  sha256      TEXT,                       -- P1-2 增量校验用，先留空
  indexed_at  TEXT NOT NULL,
  deleted_at  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_files_root_rel ON files(root_id, rel_path);

-- chunks：P1-2 结构化切块的落点；P0-2 只建表不写入。
CREATE TABLE IF NOT EXISTS chunks (
  chunk_id    TEXT PRIMARY KEY,           -- sha1(rel_path|locator|start|end)
  doc_id      TEXT NOT NULL REFERENCES files(doc_id),
  locator     TEXT NOT NULL,              -- p12 / sheet:S1!r4:r30 / t00:01:23-00:01:58
  title_path  TEXT NOT NULL DEFAULT '',
  start_off   INTEGER NOT NULL,
  end_off     INTEGER NOT NULL,
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

-- 关键词兜底：P1-2 接入 BM25 + RRF；P0-2 只建表不写入。
CREATE VIRTUAL TABLE IF NOT EXISTS fts_chunks USING fts5(
  chunk_id UNINDEXED, text, tokenize='unicode61'
);

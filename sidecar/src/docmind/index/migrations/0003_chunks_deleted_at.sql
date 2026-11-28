-- 0003: chunks 软删列（P2-2 索引增量与取消，工作单 §2.1）。
-- files 表在 0001 已有 deleted_at；chunks 缺失，本迁移补齐并建过滤索引。
ALTER TABLE chunks ADD COLUMN deleted_at TEXT;
CREATE INDEX idx_chunks_deleted ON chunks(deleted_at);

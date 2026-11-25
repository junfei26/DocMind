-- 0002: sqlite-vec 向量表（P1-2）。
-- 前置：必须先加载 sqlite-vec 扩展（store 打开连接时尝试加载）。
-- 扩展不可用时本迁移会被跳过（不记录版本、下次启动重试），
-- FTS5 关键词兜底仍然完整可用（P1-2 验收：向量检索为空时 FTS5 仍能出结果）。
CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(
  chunk_id TEXT PRIMARY KEY,
  embedding FLOAT[512] distance_metric=cosine
);

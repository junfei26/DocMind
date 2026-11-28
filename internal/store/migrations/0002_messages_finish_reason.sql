-- 0002: messages 增加 finish_reason（P2-1b 会话列表与消息持久化）。
-- 取值 stop / cancelled / error（docs/db-schema.md 同步）。
ALTER TABLE messages ADD COLUMN finish_reason TEXT NOT NULL DEFAULT 'stop';

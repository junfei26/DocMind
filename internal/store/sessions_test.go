package store

import (
	"database/sql"
	"errors"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"docmind/internal/model"
)

func newTestSessions(t *testing.T) *Sessions {
	t.Helper()
	db, err := OpenDB(filepath.Join(t.TempDir(), "app.db"))
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return NewSessions(db, nil)
}

func msg(sessionID, role, content string) model.Message {
	return model.Message{
		ID:        "msg-" + content,
		SessionID: sessionID,
		Role:      role,
		Content:   content,
		TraceID:   "trace-x",
	}
}

// 1) CRUD：创建 → 列表 → 重命名 → 删除（级联删消息）。
func TestSessionCRUDAndCascade(t *testing.T) {
	s := newTestSessions(t)

	sess, err := s.CreateSession()
	if err != nil {
		t.Fatalf("CreateSession: %v", err)
	}
	if sess.ID == "" || sess.Title != "" {
		t.Fatalf("新会话应为空标题: %+v", sess)
	}

	// 写两条消息
	if err := s.AppendMessage(msg(sess.ID, "user", "违约金比例是多少？")); err != nil {
		t.Fatalf("AppendMessage user: %v", err)
	}
	if err := s.AppendMessage(msg(sess.ID, "assistant", "按 0.5%/日 计算。")); err != nil {
		t.Fatalf("AppendMessage assistant: %v", err)
	}

	list, err := s.ListSessions(10)
	if err != nil || len(list) != 1 {
		t.Fatalf("ListSessions = (%d, %v)", len(list), err)
	}
	if list[0].MessageCount != 2 {
		t.Fatalf("message_count = %d, want 2", list[0].MessageCount)
	}

	// 自动标题：首次 user 消息触发
	updated, _ := s.GetSession(sess.ID)
	if updated.Title == "" {
		t.Fatal("自动标题未设置")
	}
	if got := []rune(updated.Title); len(got) > 30 {
		t.Fatalf("自动标题应 ≤30 字，得到 %d", len(got))
	}

	// 删除 → 级联删消息
	if err := s.DeleteSession(sess.ID); err != nil {
		t.Fatalf("DeleteSession: %v", err)
	}
	list, _ = s.ListSessions(10)
	if len(list) != 0 {
		t.Fatalf("删除后列表应为空，得到 %d", len(list))
	}
	msgs, err := s.ListMessages(sess.ID, 200)
	if !errors.Is(err, ErrSessionNotFound) || len(msgs) != 0 {
		t.Fatalf("删除后应 ErrSessionNotFound: (%d, %v)", len(msgs), err)
	}
}

// 1b) 未知会话：ListMessages 必须报错而不是返回空列表（§0.4）。
func TestListMessagesUnknownSession(t *testing.T) {
	s := newTestSessions(t)
	if _, err := s.ListMessages("no-such-session", 200); !errors.Is(err, ErrSessionNotFound) {
		t.Fatalf("未知会话应 ErrSessionNotFound，得到 %v", err)
	}
}

// 2) 排序：两个会话先后更新 → ListSessions 按 updated_at 倒序。
func TestListSessionsOrderByUpdatedAt(t *testing.T) {
	s := newTestSessions(t)

	first, _ := s.CreateSession()
	second, _ := s.CreateSession()

	// 更新 first（写入一条消息），使其 updated_at 变化
	if err := s.AppendMessage(msg(first.ID, "user", "第一条会话的问题")); err != nil {
		t.Fatal(err)
	}
	time.Sleep(2 * time.Millisecond) // 时间戳为毫秒精度，确保先后可区分
	// 再更新 second
	if err := s.AppendMessage(msg(second.ID, "user", "第二条会话的问题")); err != nil {
		t.Fatal(err)
	}

	list, err := s.ListSessions(10)
	if err != nil {
		t.Fatal(err)
	}
	if len(list) < 2 {
		t.Fatalf("应有 2 个会话，得到 %d", len(list))
	}
	// second 最后更新 → 应排第一
	if list[0].ID != second.ID {
		t.Fatalf("updated_at 倒序失败: first=%s", list[0].ID)
	}
}

// 3) 自动标题：第二次提问不改标题；空白折叠且截断到 30 字。
func TestAutoTitleOnlyOnFirstUserMessage(t *testing.T) {
	s := newTestSessions(t)
	sess, _ := s.CreateSession()

	_ = s.AppendMessage(msg(sess.ID, "user", "  这是第一个\n问题，用于生成自动标题  "))
	updated, _ := s.GetSession(sess.ID)
	firstTitle := updated.Title
	if firstTitle != "这是第一个 问题，用于生成自动标题" {
		t.Fatalf("自动标题应折叠空白，得到 %q", firstTitle)
	}

	long := strings.Repeat("甲", 40)
	sess2, _ := s.CreateSession()
	_ = s.AppendMessage(msg(sess2.ID, "user", long))
	updated2, _ := s.GetSession(sess2.ID)
	if got := len([]rune(updated2.Title)); got != 30 {
		t.Fatalf("自动标题应截断到 30 字，得到 %d", got)
	}

	_ = s.AppendMessage(msg(sess.ID, "assistant", "回答。"))
	_ = s.AppendMessage(msg(sess.ID, "user", "完全不同的第二个问题标题"))
	updated, _ = s.GetSession(sess.ID)
	if updated.Title != firstTitle {
		t.Fatalf("第二次提问不应改标题: %q → %q", firstTitle, updated.Title)
	}
}

// 4) 消息顺序/上限：写 5 条取 3 条 → 返回最新 3 条且升序。
func TestListMessagesOrderAndLimit(t *testing.T) {
	s := newTestSessions(t)
	sess, _ := s.CreateSession()

	for i := 0; i < 5; i++ {
		role := "user"
		if i%2 == 1 {
			role = "assistant"
		}
		m := model.Message{
			ID:        "msg-" + strconv.Itoa(i),
			SessionID: sess.ID,
			Role:      role,
			Content:   "消息",
			CreatedAt: time.Now().UTC().Add(time.Duration(i) * time.Millisecond).Format(model.TimestampLayout),
		}
		if err := s.AppendMessage(m); err != nil {
			t.Fatal(err)
		}
	}

	msgs, err := s.ListMessages(sess.ID, 3)
	if err != nil {
		t.Fatal(err)
	}
	if len(msgs) != 3 {
		t.Fatalf("limit=3 应返回 3 条，得到 %d", len(msgs))
	}
	// 必须是最新 3 条（msg-2/3/4），且升序
	want := []string{"msg-2", "msg-3", "msg-4"}
	for i, m := range msgs {
		if m.ID != want[i] {
			t.Fatalf("返回消息顺序错误: got %s，want %v", m.ID, want)
		}
		if i > 0 && msgs[i].CreatedAt < msgs[i-1].CreatedAt {
			t.Fatalf("返回应为升序: %v", msgs)
		}
	}
}

// 5) citations 往返 + 损坏 JSON 不 panic。
func TestCitationsRoundtripAndBrokenJSON(t *testing.T) {
	s := newTestSessions(t)
	sess, _ := s.CreateSession()

	m := model.Message{
		ID: "m-with-citations", SessionID: sess.ID, Role: "assistant",
		Content: "回答", NoHit: false,
		Citations: []model.Citation{{Index: 1, RelPath: "a.txt", Locator: "line:1", Score: 0.9}},
	}
	if err := s.AppendMessage(m); err != nil {
		t.Fatal(err)
	}
	got, err := s.ListMessages(sess.ID, 10)
	if err != nil || len(got) != 1 {
		t.Fatalf("ListMessages = (%d, %v)", len(got), err)
	}
	if len(got[0].Citations) != 1 || got[0].Citations[0].RelPath != "a.txt" {
		t.Fatalf("citations 往返不一致: %+v", got[0].Citations)
	}

	// 损坏 JSON：直接写库再读
	if _, err := s.db.Exec(
		"INSERT INTO messages (id, session_id, role, content, citations, no_hit, created_at) VALUES ('broken', ?, 'assistant', 'x', '{broken', 0, '2026-01-01T00:00:00.000Z')",
		sess.ID,
	); err != nil {
		t.Fatal(err)
	}
	got, err = s.ListMessages(sess.ID, 10)
	if err != nil {
		t.Fatalf("损坏 JSON 不应阻塞历史加载: %v", err)
	}
	foundBroken := false
	for _, m := range got {
		if m.ID == "broken" {
			foundBroken = true
			if len(m.Citations) != 0 {
				t.Fatalf("损坏 citations 应按空数组返回，得到 %+v", m.Citations)
			}
		}
	}
	if !foundBroken {
		t.Fatal("未读到 broken 消息")
	}
}

// 6) 校验：空标题 → ErrEmptyTitle；81 字 → 截断到 80。
func TestRenameValidation(t *testing.T) {
	s := newTestSessions(t)
	sess, _ := s.CreateSession()

	if err := s.RenameSession(sess.ID, "   "); !errors.Is(err, ErrEmptyTitle) {
		t.Fatalf("空标题应 ErrEmptyTitle，得到 %v", err)
	}

	long := strings.Repeat("甲", 81)
	if err := s.RenameSession(sess.ID, long); err != nil {
		t.Fatalf("超长标题应截断而非报错: %v", err)
	}
	updated, _ := s.GetSession(sess.ID)
	if got := len([]rune(updated.Title)); got != 80 {
		t.Fatalf("截断后应 80 字，得到 %d", got)
	}

	if err := s.RenameSession("no-such-session", "x"); !errors.Is(err, ErrSessionNotFound) {
		t.Fatalf("不存在的会话应 ErrSessionNotFound，得到 %v", err)
	}
}

// 7) 迁移：旧库（0001 无 finish_reason）应用 0002 → 列存在、旧行 finish_reason='stop'。
func TestMigration0002OnLegacyDatabase(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "app.db")

	// 手工造一个"0001 时代"的库：schema_migrations 记 1，messages 无 finish_reason
	legacy := `
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
INSERT INTO schema_migrations VALUES (1, '2026-01-01T00:00:00.000Z');
CREATE TABLE roots (id TEXT PRIMARY KEY, path TEXT NOT NULL, display_name TEXT NOT NULL,
  is_dir INTEGER NOT NULL DEFAULT 0, file_count INTEGER NOT NULL DEFAULT 0, indexed_at TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE UNIQUE INDEX uq_roots_path ON roots(path COLLATE NOCASE);
CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
  role TEXT NOT NULL CHECK (role IN ('user','assistant')), content TEXT NOT NULL,
  citations TEXT, no_hit INTEGER NOT NULL DEFAULT 0, trace_id TEXT,
  created_at TEXT NOT NULL);
CREATE INDEX idx_messages_session ON messages(session_id, created_at);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
INSERT INTO sessions VALUES ('legacy-session', '旧会话', '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');
INSERT INTO messages VALUES ('legacy-msg', 'legacy-session', 'user', '旧消息', NULL, 0, 't1', '2026-01-01T00:00:00.000Z');
`
	// 用裸连接（绕过 OpenDB 的自动迁移）构造"0001 时代"的旧库
	seed, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	for _, stmt := range splitStatements(legacy) {
		if _, err := seed.Exec(stmt); err != nil {
			t.Fatalf("构造旧库: %v（stmt=%q）", err, stmt)
		}
	}
	_ = seed.Close()

	db, err := OpenDB(dbPath) // 迁移 0002 应平滑应用
	if err != nil {
		t.Fatalf("旧库升级失败: %v", err)
	}
	defer func() { _ = db.Close() }()

	var finish string
	if err := db.QueryRow(
		"SELECT finish_reason FROM messages WHERE id = 'legacy-msg'",
	).Scan(&finish); err != nil {
		t.Fatalf("finish_reason 列缺失: %v", err)
	}
	if finish != "stop" {
		t.Fatalf("旧行 finish_reason = %q, want stop", finish)
	}

	// 升级后可正常写入
	s := NewSessions(db, nil)
	if err := s.AppendMessage(model.Message{
		ID: "new-msg", SessionID: "legacy-session", Role: "assistant", Content: "新回答",
		FinishReason: "stop",
	}); err != nil {
		t.Fatalf("升级后 AppendMessage: %v", err)
	}
}

// sessions.go 会话与消息 CRUD（P2-1b；与 Roots 同库 app.db）。
//
// 所有权：Sessions 与 Roots 共用同一个 *sql.DB；本类型**不提供 Close**，
// 连接由 Roots.Close 统一关闭（工作单 §3.2-7，避免关库顺序问题）。
package store

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"docmind/internal/id"
	"docmind/internal/model"
)

const (
	maxTitleRunes  = 80
	autoTitleRunes = 30
)

// ErrSessionNotFound 表示会话不存在（→ E_NOT_FOUND）。
var ErrSessionNotFound = errors.New("会话不存在")

// ErrEmptyTitle 表示会话标题为空（→ E_INPUT_INVALID）。
var ErrEmptyTitle = errors.New("标题不能为空")

// Sessions 是会话/消息仓储（app.db）。
type Sessions struct {
	db  *sql.DB
	log *slog.Logger
}

// NewSessions 构造仓储（db 由 Roots 持有并统一关闭）。
func NewSessions(db *sql.DB, log *slog.Logger) *Sessions {
	return &Sessions{db: db, log: log}
}

// CreateSession 创建空会话（title=""，§3.2-1）。
func (s *Sessions) CreateSession() (model.Session, error) {
	id := id.New()
	now := time.Now().UTC().Format(model.TimestampLayout)
	if _, err := s.db.Exec(
		"INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, '', ?, ?)",
		id, now, now,
	); err != nil {
		return model.Session{}, fmt.Errorf("创建会话: %w", err)
	}
	return model.Session{ID: id, CreatedAt: now, UpdatedAt: now}, nil
}

// GetSession 按 id 查找；不存在返回 ErrSessionNotFound。
func (s *Sessions) GetSession(id string) (model.Session, error) {
	row := s.db.QueryRow(
		`SELECT id, title, created_at, updated_at,
		        (SELECT COUNT(*) FROM messages WHERE session_id = sessions.id) AS message_count
		 FROM sessions WHERE id = ?`, id,
	)
	var sess model.Session
	var count int
	if err := row.Scan(&sess.ID, &sess.Title, &sess.CreatedAt, &sess.UpdatedAt, &count); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return model.Session{}, ErrSessionNotFound
		}
		return model.Session{}, fmt.Errorf("查询会话: %w", err)
	}
	sess.MessageCount = count
	return sess, nil
}

// ListSessions 按 updated_at 倒序返回，带 message_count 子查询（§3.2-1）。
// 时间戳为毫秒精度，同毫秒内用 rowid 兜底，保证顺序稳定（P2-1b 复查）。
func (s *Sessions) ListSessions(limit int) ([]model.Session, error) {
	if limit <= 0 {
		limit = 100
	}
	rows, err := s.db.Query(
		`SELECT id, title, created_at, updated_at,
		        (SELECT COUNT(*) FROM messages WHERE session_id = sessions.id) AS message_count
		 FROM sessions ORDER BY updated_at DESC, rowid DESC LIMIT ?`, limit,
	)
	if err != nil {
		return nil, fmt.Errorf("列出会话: %w", err)
	}
	defer func() { _ = rows.Close() }()

	out := []model.Session{}
	for rows.Next() {
		var sess model.Session
		var count int
		if err := rows.Scan(&sess.ID, &sess.Title, &sess.CreatedAt, &sess.UpdatedAt, &count); err != nil {
			return nil, fmt.Errorf("扫描会话: %w", err)
		}
		sess.MessageCount = count
		out = append(out, sess)
	}
	return out, rows.Err()
}

// RenameSession 重命名（§3.2-6）：空标题 → ErrEmptyTitle；超长截断到 80 字。
func (s *Sessions) RenameSession(id, title string) error {
	title = strings.TrimSpace(title)
	if title == "" {
		return ErrEmptyTitle
	}
	title = truncateRunes(title, maxTitleRunes)
	now := time.Now().UTC().Format(model.TimestampLayout)
	res, err := s.db.Exec(
		"UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", title, now, id,
	)
	if err != nil {
		return fmt.Errorf("重命名会话: %w", err)
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrSessionNotFound
	}
	return nil
}

// DeleteSession 硬删会话与消息（会话不是用户文件，不适用 §7.1 软删；§3.2-4）。
func (s *Sessions) DeleteSession(id string) error {
	tx, err := s.db.Begin()
	if err != nil {
		return fmt.Errorf("开启删除事务: %w", err)
	}
	if _, err := tx.Exec("DELETE FROM messages WHERE session_id = ?", id); err != nil {
		_ = tx.Rollback()
		return fmt.Errorf("删除消息: %w", err)
	}
	res, err := tx.Exec("DELETE FROM sessions WHERE id = ?", id)
	if err != nil {
		_ = tx.Rollback()
		return fmt.Errorf("删除会话: %w", err)
	}
	if n, _ := res.RowsAffected(); n == 0 {
		_ = tx.Rollback()
		return ErrSessionNotFound
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("提交删除: %w", err)
	}
	return nil
}

// AppendMessage 写入一条消息；同时更新 sessions.updated_at，
// 并在「首次 user 消息且标题为空」时自动设置标题（§3.2-2）。
func (s *Sessions) AppendMessage(m model.Message) error {
	if m.ID == "" || m.SessionID == "" {
		return errors.New("消息 id/session_id 不能为空")
	}
	if m.Role != "user" && m.Role != "assistant" {
		return errors.New("消息 role 非法")
	}
	if m.CreatedAt == "" {
		m.CreatedAt = time.Now().UTC().Format(model.TimestampLayout)
	}
	citationsJSON := "[]"
	if len(m.Citations) > 0 {
		if raw, err := json.Marshal(m.Citations); err == nil {
			citationsJSON = string(raw)
		} else if s.log != nil {
			s.log.Warn("citations 序列化失败，按空数组落库", "err", err.Error())
		}
	}
	finishReason := m.FinishReason
	if finishReason == "" {
		finishReason = "stop"
	}

	tx, err := s.db.Begin()
	if err != nil {
		return fmt.Errorf("开启消息事务: %w", err)
	}
	if _, err := tx.Exec(
		`INSERT INTO messages
		     (id, session_id, role, content, citations, no_hit, trace_id, created_at, finish_reason)
		 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		m.ID, m.SessionID, m.Role, m.Content, citationsJSON,
		boolToInt(m.NoHit), nullString(&m.TraceID), m.CreatedAt, finishReason,
	); err != nil {
		_ = tx.Rollback()
		return fmt.Errorf("写入消息: %w", err)
	}

	// 自动标题：首次 user 消息且 title 为空（§3.2-2）
	var title string
	if err := tx.QueryRow("SELECT title FROM sessions WHERE id = ?", m.SessionID).Scan(&title); err != nil {
		_ = tx.Rollback()
		if errors.Is(err, sql.ErrNoRows) {
			return ErrSessionNotFound
		}
		return fmt.Errorf("查询会话标题: %w", err)
	}
	newTitle := title
	if m.Role == "user" && strings.TrimSpace(title) == "" {
		newTitle = truncateRunes(strings.Join(strings.Fields(m.Content), " "), autoTitleRunes)
	}
	now := time.Now().UTC().Format(model.TimestampLayout)
	if _, err := tx.Exec(
		"UPDATE sessions SET updated_at = ?, title = ? WHERE id = ?", now, newTitle, m.SessionID,
	); err != nil {
		_ = tx.Rollback()
		return fmt.Errorf("更新会话时间: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("提交消息: %w", err)
	}
	return nil
}

// ListMessages 返回某会话最新 N 条消息，按时间升序返回（§3.2-5）。
// 会话不存在 → ErrSessionNotFound（§0.4）；citations 损坏按空数组处理并记 WARN
// （§3.3），不阻塞历史加载。
func (s *Sessions) ListMessages(sessionID string, limit int) ([]model.Message, error) {
	if limit <= 0 {
		limit = 200
	}
	var exists int
	if err := s.db.QueryRow("SELECT 1 FROM sessions WHERE id = ?", sessionID).Scan(&exists); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil, ErrSessionNotFound
		}
		return nil, fmt.Errorf("校验会话: %w", err)
	}
	rows, err := s.db.Query(
		`SELECT id, role, content, citations, no_hit, trace_id, created_at, finish_reason
		 FROM messages WHERE session_id = ?
		 ORDER BY created_at DESC, rowid DESC LIMIT ?`,
		sessionID, limit,
	)
	if err != nil {
		return nil, fmt.Errorf("列出消息: %w", err)
	}
	defer func() { _ = rows.Close() }()

	reversed := []model.Message{}
	for rows.Next() {
		var m model.Message
		var citationsRaw sql.NullString
		var noHit int
		var traceID sql.NullString
		if err := rows.Scan(
			&m.ID, &m.Role, &m.Content, &citationsRaw, &noHit, &traceID, &m.CreatedAt, &m.FinishReason,
		); err != nil {
			return nil, fmt.Errorf("扫描消息: %w", err)
		}
		m.SessionID = sessionID
		m.NoHit = noHit != 0
		m.TraceID = traceID.String
		m.Citations = []model.Citation{}
		if citationsRaw.Valid && citationsRaw.String != "" {
			if err := json.Unmarshal([]byte(citationsRaw.String), &m.Citations); err != nil {
				if s.log != nil {
					s.log.Warn("citations 解析失败，按空数组返回", "err", err.Error())
				}
				m.Citations = []model.Citation{}
			}
		}
		reversed = append(reversed, m)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	// 反转为升序（§3.2-5）
	for i, j := 0, len(reversed)-1; i < j; i, j = i+1, j-1 {
		reversed[i], reversed[j] = reversed[j], reversed[i]
	}
	return reversed, nil
}

func truncateRunes(s string, n int) string {
	runes := []rune(s)
	if len(runes) <= n {
		return s
	}
	return string(runes[:n])
}

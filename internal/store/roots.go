// Package store 是 P1 的持久化层：app.db（schema 迁移）+ 已授权根仓储。
// P0-2 起 roots 从 roots.json 迁移到 SQLite app.db（docs/db-schema.md）。
package store

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"docmind/internal/id"
	"docmind/internal/model"
	"docmind/internal/security"
)

// rootsColumns 是 roots 表 → model.Root 的公共列清单。
const rootsColumns = `id, path, display_name, is_dir, file_count, indexed_at, created_at`

// Roots 是已授权根的仓储（SQLite app.db）。
type Roots struct {
	db *sql.DB
}

// NewRoots 构造仓储；db 必须已经完成迁移（OpenDB/OpenMemoryDB）。
func NewRoots(db *sql.DB) *Roots { return &Roots{db: db} }

// Close 关闭底层连接（app 退出时调用一次）。
func (r *Roots) Close() error { return r.db.Close() }

// fileShape 是 M0 roots.json 的形状，只用于一次性导入。
type fileShape struct {
	Version int          `json:"version"`
	Roots   []model.Root `json:"roots"`
}

// ImportLegacy 把 M0 的 roots.json 导入空库；文件不存在返回 (0, nil)。
// 只做一次、尽力而为：失败不影响应用启动。
func (r *Roots) ImportLegacy(path string) (int, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return 0, nil
		}
		return 0, fmt.Errorf("读取旧版 roots.json: %w", err)
	}
	var legacy fileShape
	if err := json.Unmarshal(b, &legacy); err != nil {
		return 0, fmt.Errorf("解析旧版 roots.json: %w", err)
	}

	count := 0
	for _, root := range legacy.Roots {
		if root.Path == "" {
			continue
		}
		var exists bool
		if err := r.db.QueryRow(
			`SELECT EXISTS(SELECT 1 FROM roots WHERE path = ? COLLATE NOCASE)`, root.Path,
		).Scan(&exists); err != nil {
			return count, fmt.Errorf("查询旧根 %s: %w", security.Redact(root.Path), err)
		}
		if exists {
			continue
		}
		now := nowString()
		created := root.CreatedAt
		if created == "" {
			created = now
		}
		if _, err := r.db.Exec(
			`INSERT INTO roots (id, path, display_name, is_dir, file_count, indexed_at, created_at, updated_at)
			 VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
			root.ID, root.Path, root.DisplayName, boolToInt(root.IsDir), root.FileCount, nullString(root.IndexedAt), created, now,
		); err != nil {
			return count, fmt.Errorf("导入旧根 %s: %w", security.Redact(root.Path), err)
		}
		count++
	}
	return count, nil
}

// List 返回全部根（按创建时间，再按 id 稳定排序）。
func (r *Roots) List() []model.Root {
	rows, err := r.db.Query(
		`SELECT ` + rootsColumns + ` FROM roots WHERE deleted_at IS NULL ORDER BY created_at, id`,
	)
	if err != nil {
		return nil
	}
	defer func() { _ = rows.Close() }()

	out := []model.Root{}
	for rows.Next() {
		root, scanErr := scanRoot(rows)
		if scanErr != nil {
			continue
		}
		out = append(out, root)
	}
	return out
}

// Get 按 ID 查找。
func (r *Roots) Get(rootID string) (model.Root, bool) {
	row := r.db.QueryRow(
		`SELECT `+rootsColumns+` FROM roots WHERE id = ? AND deleted_at IS NULL`, rootID,
	)
	root, err := scanRoot(row)
	if err != nil {
		return model.Root{}, false
	}
	return root, true
}

// Paths 返回全部已授权绝对路径。
func (r *Roots) Paths() []string {
	rows, err := r.db.Query(`SELECT path FROM roots WHERE deleted_at IS NULL`)
	if err != nil {
		return nil
	}
	defer func() { _ = rows.Close() }()

	out := []string{}
	for rows.Next() {
		var p string
		if rows.Scan(&p) == nil {
			out = append(out, p)
		}
	}
	return out
}

// Add 追加根；已存在（大小写不敏感）则跳过，返回最终列表。
func (r *Roots) Add(paths []string) ([]model.Root, error) {
	tx, err := r.db.Begin()
	if err != nil {
		return nil, fmt.Errorf("开启事务: %w", err)
	}

	added := false
	for _, p := range paths {
		abs, err := security.Abs(p)
		if err != nil {
			_ = tx.Rollback()
			return nil, err
		}
		info, err := os.Stat(abs)
		if err != nil {
			_ = tx.Rollback()
			return nil, fmt.Errorf("路径不可访问: %s", security.Redact(abs))
		}
		var exists bool
		if err := tx.QueryRow(
			`SELECT EXISTS(SELECT 1 FROM roots WHERE path = ? COLLATE NOCASE)`, abs,
		).Scan(&exists); err != nil {
			_ = tx.Rollback()
			return nil, fmt.Errorf("查重失败: %w", err)
		}
		if exists {
			continue
		}
		now := nowString()
		if _, err := tx.Exec(
			`INSERT INTO roots (id, path, display_name, is_dir, file_count, created_at, updated_at)
			 VALUES (?, ?, ?, ?, 0, ?, ?)`,
			id.New(), abs, filepath.Base(abs), boolToInt(info.IsDir()), now, now,
		); err != nil {
			_ = tx.Rollback()
			return nil, fmt.Errorf("写入根目录: %w", err)
		}
		added = true
	}
	if err := tx.Commit(); err != nil {
		return nil, fmt.Errorf("提交事务: %w", err)
	}
	if added {
		_, _ = r.db.Exec(`PRAGMA wal_checkpoint(PASSIVE)`) // 尽力落盘，失败不阻塞
	}
	return r.List(), nil
}

// Remove 移除根（只删授权记录，永不触碰用户文件，AGENTS.md §7.1）。
func (r *Roots) Remove(rootID string) error {
	res, err := r.db.Exec(`DELETE FROM roots WHERE id = ?`, rootID)
	if err != nil {
		return fmt.Errorf("移除根目录: %w", err)
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return fmt.Errorf("根不存在")
	}
	return nil
}

// SetIndexed 记录索引结果。
func (r *Roots) SetIndexed(rootID string, fileCount int) error {
	now := nowString()
	_, err := r.db.Exec(
		`UPDATE roots SET file_count = ?, indexed_at = ?, updated_at = ? WHERE id = ?`,
		fileCount, now, now, rootID,
	)
	if err != nil {
		return fmt.Errorf("记录索引结果: %w", err)
	}
	return nil
}

type rowScanner interface {
	Scan(dest ...any) error
}

func scanRoot(row rowScanner) (model.Root, error) {
	var (
		root      model.Root
		isDir     int
		fileCount int
		indexedAt sql.NullString
	)
	if err := row.Scan(&root.ID, &root.Path, &root.DisplayName, &isDir, &fileCount, &indexedAt, &root.CreatedAt); err != nil {
		return model.Root{}, err
	}
	root.IsDir = isDir != 0
	root.FileCount = fileCount
	if indexedAt.Valid {
		root.IndexedAt = &indexedAt.String
	}
	return root, nil
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func nullString(s *string) any {
	if s == nil {
		return nil
	}
	return *s
}

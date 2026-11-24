// db.go 负责 app.db 的打开与迁移：嵌入 migrations/*.sql，按四位版本号递增应用（§4.5）。
package store

import (
	"database/sql"
	"embed"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"

	// 纯 Go SQLite 驱动（CGO_ENABLED=0，AGENTS.md §2.4 白名单）
	_ "modernc.org/sqlite"

	"docmind/internal/model"
)

//go:embed migrations/*.sql
var migrationsFS embed.FS

// OpenDB 打开（或创建）app.db 并应用未执行的迁移。
func OpenDB(path string) (*sql.DB, error) {
	// SQLite 不会自建父目录（M0 roots.json 时代由 saveLocked 负责，这里补上）
	if dir := filepath.Dir(path); dir != "" {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return nil, fmt.Errorf("创建数据库目录: %w", err)
		}
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, fmt.Errorf("打开 app.db: %w", err)
	}
	if err := configure(db); err != nil {
		_ = db.Close()
		return nil, err
	}
	if err := migrate(db); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

// OpenMemoryDB 提供内存库：app.db 打不开时的降级运行（会话内有效，不持久化）。
func OpenMemoryDB() (*sql.DB, error) {
	db, err := sql.Open("sqlite", ":memory:")
	if err != nil {
		return nil, fmt.Errorf("打开内存库: %w", err)
	}
	if err := configure(db); err != nil {
		_ = db.Close()
		return nil, err
	}
	if err := migrate(db); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

// configure 是打开任何 SQLite 连接的公共参数。
func configure(db *sql.DB) error {
	for _, pragma := range []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA busy_timeout=5000",
		"PRAGMA foreign_keys=ON",
	} {
		if _, err := db.Exec(pragma); err != nil {
			return fmt.Errorf("%s: %w", pragma, err)
		}
	}
	return nil
}

// migrate 依次应用版本号大于当前库版本的迁移；每个迁移一个事务。
func migrate(db *sql.DB) error {
	if _, err := db.Exec(
		`CREATE TABLE IF NOT EXISTS schema_migrations (
		   version    INTEGER PRIMARY KEY,
		   applied_at TEXT NOT NULL
		 )`); err != nil {
		return fmt.Errorf("创建 schema_migrations: %w", err)
	}

	names, err := migrationNames()
	if err != nil {
		return err
	}
	var current int
	if err := db.QueryRow(`SELECT COALESCE(MAX(version), 0) FROM schema_migrations`).Scan(&current); err != nil {
		return fmt.Errorf("读取迁移版本: %w", err)
	}

	for _, name := range names {
		version, err := migrationVersion(name)
		if err != nil {
			return err
		}
		if version <= current {
			continue
		}
		body, err := migrationsFS.ReadFile("migrations/" + name)
		if err != nil {
			return fmt.Errorf("读取迁移 %s: %w", name, err)
		}
		tx, err := db.Begin()
		if err != nil {
			return fmt.Errorf("开启迁移事务: %w", err)
		}
		for _, stmt := range splitStatements(string(body)) {
			if _, err := tx.Exec(stmt); err != nil {
				_ = tx.Rollback()
				return fmt.Errorf("应用迁移 %s: %w", name, err)
			}
		}
		if _, err := tx.Exec(
			`INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)`,
			version, nowString(),
		); err != nil {
			_ = tx.Rollback()
			return fmt.Errorf("记录迁移版本 %s: %w", name, err)
		}
		if err := tx.Commit(); err != nil {
			return fmt.Errorf("提交迁移 %s: %w", name, err)
		}
	}
	return nil
}

func migrationNames() ([]string, error) {
	entries, err := migrationsFS.ReadDir("migrations")
	if err != nil {
		return nil, fmt.Errorf("读取迁移目录: %w", err)
	}
	names := make([]string, 0, len(entries))
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".sql") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	return names, nil
}

// migrationVersion 解析文件名前缀 NNNN_<描述>.sql。
// 命名错误返回 error 而不是 panic：这是库代码，禁止 panic（AGENTS.md §8.4-20）。
func migrationVersion(name string) (int, error) {
	base := strings.TrimSuffix(name, ".sql")
	num := base
	if i := strings.IndexByte(base, '_'); i >= 0 {
		num = base[:i]
	}
	version, err := strconv.Atoi(num)
	if err != nil || version <= 0 {
		return 0, fmt.Errorf("store: 迁移文件名必须是 NNNN_<描述>.sql，得到 %q", name)
	}
	return version, nil
}

// splitStatements 按分号拆分；迁移 SQL 不含触发器/存储过程，分号只作语句结束符。
func splitStatements(body string) []string {
	var out []string
	for _, part := range strings.Split(body, ";") {
		stmt := strings.TrimSpace(part)
		// 去掉纯注释片段
		lines := strings.Split(stmt, "\n")
		hasSQL := false
		for _, line := range lines {
			trimmed := strings.TrimSpace(line)
			if trimmed != "" && !strings.HasPrefix(trimmed, "--") {
				hasSQL = true
				break
			}
		}
		if hasSQL {
			out = append(out, stmt)
		}
	}
	return out
}

// nowString 返回传输层统一时间格式（AGENTS.md §4.1）。
func nowString() string {
	return time.Now().UTC().Format(model.TimestampLayout)
}

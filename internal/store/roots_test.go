package store

import (
	"database/sql"
	"os"
	"path/filepath"
	"testing"

	"docmind/internal/model"
)

func openTestDB(t *testing.T) *sql.DB {
	t.Helper()
	db, err := OpenDB(filepath.Join(t.TempDir(), "app.db"))
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return db
}

// TestOpenDBMigrationsCreateAllTables 迁移必须能从空库建出全部表，且版本号为 1。
func TestOpenDBMigrationsCreateAllTables(t *testing.T) {
	db := openTestDB(t)

	for _, table := range []string{"roots", "sessions", "messages", "settings"} {
		var name string
		err := db.QueryRow(
			`SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?`, table,
		).Scan(&name)
		if err != nil {
			t.Errorf("表 %s 未创建: %v", table, err)
		}
	}

	var version int
	if err := db.QueryRow(`SELECT COALESCE(MAX(version), 0) FROM schema_migrations`).Scan(&version); err != nil {
		t.Fatalf("读取迁移版本: %v", err)
	}
	if version < 2 {
		t.Fatalf("schema version = %d, want >= 2（0002 finish_reason）", version)
	}
}

// TestOpenDBIsIdempotent 重复打开同一文件不重复迁移、不报错。
func TestOpenDBIsIdempotent(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "app.db")

	db1, err := OpenDB(path)
	if err != nil {
		t.Fatalf("第一次打开: %v", err)
	}
	roots1 := NewRoots(db1)
	if _, err := roots1.Add([]string{t.TempDir()}); err != nil {
		t.Fatalf("Add: %v", err)
	}
	_ = db1.Close()

	db2, err := OpenDB(path)
	if err != nil {
		t.Fatalf("第二次打开: %v", err)
	}
	defer func() { _ = db2.Close() }()

	var version int
	if err := db2.QueryRow(`SELECT COALESCE(MAX(version), 0) FROM schema_migrations`).Scan(&version); err != nil {
		t.Fatal(err)
	}
	if version < 2 {
		t.Fatalf("重复打开后 schema version = %d, want >= 2", version)
	}
	if got := len(NewRoots(db2).List()); got != 1 {
		t.Fatalf("重启后 roots = %d, want 1（持久化）", got)
	}
}

// TestRootsRoundtrip 覆盖 Add/List/Get/Paths/Remove/SetIndexed 主链路。
func TestRootsRoundtrip(t *testing.T) {
	db := openTestDB(t)
	roots := NewRoots(db)

	dirA := t.TempDir()
	dirB := t.TempDir()

	list, err := roots.Add([]string{dirA, dirB})
	if err != nil {
		t.Fatalf("Add: %v", err)
	}
	if len(list) != 2 {
		t.Fatalf("list len = %d, want 2", len(list))
	}
	// 同毫秒插入时 created_at 相同，顺序不稳定；按路径核对内容。
	byPath := map[string]model.Root{}
	for _, root := range list {
		byPath[root.Path] = root
	}
	first, okA := byPath[filepath.Clean(dirA)]
	if !okA || first.ID == "" || !first.IsDir {
		t.Fatalf("dirA 未正确入库: %+v (%v)", list, okA)
	}
	if _, okB := byPath[filepath.Clean(dirB)]; !okB {
		t.Fatalf("dirB 未正确入库: %+v", list)
	}
	got, ok := roots.Get(first.ID)
	if !ok || got.Path != first.Path {
		t.Fatalf("Get(%s) = %+v, ok=%v", first.ID, got, ok)
	}
	if len(roots.Paths()) != 2 {
		t.Fatalf("Paths = %v", roots.Paths())
	}

	if err := roots.SetIndexed(first.ID, 42); err != nil {
		t.Fatalf("SetIndexed: %v", err)
	}
	updated, _ := roots.Get(first.ID)
	if updated.FileCount != 42 || updated.IndexedAt == nil {
		t.Fatalf("SetIndexed 未生效: %+v", updated)
	}

	if err := roots.Remove(first.ID); err != nil {
		t.Fatalf("Remove: %v", err)
	}
	if _, ok := roots.Get(first.ID); ok {
		t.Fatal("Remove 之后仍能 Get")
	}
	if err := roots.Remove(first.ID); err == nil {
		t.Fatal("Remove 不存在的根应报错")
	}

	// 移除后重新添加同一路径必须成功（不占唯一索引）
	if _, err := roots.Add([]string{dirA}); err != nil {
		t.Fatalf("重新 Add 已移除路径: %v", err)
	}
}

// TestRootsAddDedupesCaseInsensitive Windows 路径大小写不敏感，重复添加必须去重（§4.6）。
func TestRootsAddDedupesCaseInsensitive(t *testing.T) {
	db := openTestDB(t)
	roots := NewRoots(db)

	dir := t.TempDir()
	if _, err := roots.Add([]string{dir}); err != nil {
		t.Fatalf("第一次 Add: %v", err)
	}
	// 同一路径换盘符大小写（D:\... vs d:\...）
	drive := dir[0]
	if drive >= 'A' && drive <= 'Z' {
		drive += 32
	}
	alt := string(drive) + dir[1:]
	if _, err := roots.Add([]string{alt}); err != nil {
		t.Fatalf("第二次 Add: %v", err)
	}
	if got := len(roots.List()); got != 1 {
		t.Fatalf("大小写去重失败：roots = %d, want 1", got)
	}
}

// TestRootsAddRejectsMissingPath 不存在的路径必须报错而不是静默忽略。
func TestRootsAddRejectsMissingPath(t *testing.T) {
	db := openTestDB(t)
	roots := NewRoots(db)

	missing := filepath.Join(t.TempDir(), "不存在", "sub")
	if _, err := roots.Add([]string{missing}); err == nil {
		t.Fatal("不存在的路径应报错")
	}
}

// TestImportLegacy M0 的 roots.json 必须能一次性导入。
func TestImportLegacy(t *testing.T) {
	db := openTestDB(t)
	roots := NewRoots(db)

	dir := t.TempDir()
	legacy := `{"version":1,"roots":[{"id":"0193a1f2-0000-7000-8000-000000000001","path":"` +
		filepath.ToSlash(dir) + `","display_name":"legacy","is_dir":true,"file_count":3,"created_at":"2026-11-24T00:00:00.000Z"}]}`
	legacyPath := filepath.Join(t.TempDir(), "roots.json")
	if err := os.WriteFile(legacyPath, []byte(legacy), 0o644); err != nil {
		t.Fatal(err)
	}

	n, err := roots.ImportLegacy(legacyPath)
	if err != nil {
		t.Fatalf("ImportLegacy: %v", err)
	}
	if n != 1 {
		t.Fatalf("导入数 = %d, want 1", n)
	}
	// 幂等：重复导入不重复插入
	if n, err := roots.ImportLegacy(legacyPath); err != nil || n != 0 {
		t.Fatalf("重复导入 = (%d, %v), want (0, nil)", n, err)
	}
	if got := len(roots.List()); got != 1 {
		t.Fatalf("导入后 roots = %d, want 1", got)
	}
}

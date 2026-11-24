// Package store 是 M0 的持久化层。
// M0 用 roots.json 记录已授权根；M1 迁移到 SQLite app.db（见 docs/adr/0001-m0-scope.md）。
package store

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"sync"
	"time"

	"docmind/internal/id"
	"docmind/internal/model"
	"docmind/internal/security"
)

type fileShape struct {
	Version int          `json:"version"`
	Roots   []model.Root `json:"roots"`
}

// Roots 是已授权根的仓储。
type Roots struct {
	mu   sync.RWMutex
	path string
	data fileShape
}

// OpenRoots 打开（或创建）roots.json。
func OpenRoots(path string) (*Roots, error) {
	r := &Roots{path: path, data: fileShape{Version: 1}}
	b, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return r, nil
	}
	if err != nil {
		return nil, fmt.Errorf("读取根目录清单: %w", err)
	}
	if err := json.Unmarshal(b, &r.data); err != nil {
		return nil, fmt.Errorf("解析根目录清单: %w", err)
	}
	return r, nil
}

// List 返回全部根（按创建时间）。
func (r *Roots) List() []model.Root {
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]model.Root, len(r.data.Roots))
	copy(out, r.data.Roots)
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt < out[j].CreatedAt })
	return out
}

// Get 按 ID 查找。
func (r *Roots) Get(id string) (model.Root, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	for _, x := range r.data.Roots {
		if x.ID == id {
			return x, true
		}
	}
	return model.Root{}, false
}

// Paths 返回全部已授权绝对路径。
func (r *Roots) Paths() []string {
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]string, 0, len(r.data.Roots))
	for _, x := range r.data.Roots {
		out = append(out, x.Path)
	}
	return out
}

// Add 追加根；已存在（大小写不敏感）则跳过，返回最终列表。
func (r *Roots) Add(paths []string) ([]model.Root, error) {
	r.mu.Lock()
	defer r.mu.Unlock()

	for _, p := range paths {
		abs, err := security.Abs(p)
		if err != nil {
			return nil, err
		}
		info, err := os.Stat(abs)
		if err != nil {
			return nil, fmt.Errorf("路径不可访问: %s", security.Redact(abs))
		}
		if r.hasPathLocked(abs) {
			continue
		}
		r.data.Roots = append(r.data.Roots, model.Root{
			ID:          id.New(),
			Path:        abs,
			DisplayName: filepath.Base(abs),
			IsDir:       info.IsDir(),
			CreatedAt:   nowString(),
		})
	}
	if err := r.saveLocked(); err != nil {
		return nil, err
	}
	return r.List(), nil
}

// Remove 移除根（只删索引授权，永不触碰用户文件）。
func (r *Roots) Remove(rootID string) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	kept := r.data.Roots[:0]
	found := false
	for _, x := range r.data.Roots {
		if x.ID == rootID {
			found = true
			continue
		}
		kept = append(kept, x)
	}
	if !found {
		return fmt.Errorf("根不存在")
	}
	r.data.Roots = kept
	return r.saveLocked()
}

// SetIndexed 记录索引结果。
func (r *Roots) SetIndexed(rootID string, fileCount int) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	now := nowString()
	for i := range r.data.Roots {
		if r.data.Roots[i].ID == rootID {
			r.data.Roots[i].FileCount = fileCount
			r.data.Roots[i].IndexedAt = &now
			return r.saveLocked()
		}
	}
	return nil
}

// nowString 返回传输层统一时间格式（AGENTS.md §4.1）。
func nowString() string {
	return time.Now().UTC().Format(model.TimestampLayout)
}

func (r *Roots) hasPathLocked(p string) bool {
	for _, x := range r.data.Roots {
		if equalFold(x.Path, p) {
			return true
		}
	}
	return false
}

func equalFold(a, b string) bool {
	if len(a) != len(b) {
		// 长度不同仍可能大小写等价，交给 strings.EqualFold 更稳妥。
		return false
	}
	for i := 0; i < len(a); i++ {
		ca, cb := a[i], b[i]
		if ca >= 'A' && ca <= 'Z' {
			ca += 'a' - 'A'
		}
		if cb >= 'A' && cb <= 'Z' {
			cb += 'a' - 'A'
		}
		if ca != cb {
			return false
		}
	}
	return true
}

func (r *Roots) saveLocked() error {
	if err := os.MkdirAll(filepath.Dir(r.path), 0o755); err != nil {
		return fmt.Errorf("创建数据目录: %w", err)
	}
	b, err := json.MarshalIndent(r.data, "", "  ")
	if err != nil {
		return fmt.Errorf("序列化根目录清单: %w", err)
	}
	tmp := r.path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o644); err != nil {
		return fmt.Errorf("写入根目录清单: %w", err)
	}
	return os.Rename(tmp, r.path)
}

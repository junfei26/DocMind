// Package logging 提供结构化 JSON 日志 + 按大小滚动。
// 用标准库 log/slog，不引入第三方日志库（见 docs/adr/0001-m0-scope.md）。
package logging

import (
	"fmt"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"sync"
)

const (
	maxSize = 10 * 1024 * 1024 // 单文件 10MB
	maxKeep = 5                // 保留 5 份
)

// Options 是日志初始化参数。
type Options struct {
	Dir   string // 日志目录，例如 <data>/logs
	Level string // debug|info|warn|error
	Proc  string // app|sidecar
	// Stdout 为真时同时输出到标准输出（开发用）。
	Stdout bool
}

// Handle 持有 logger 与文件句柄。
type Handle struct {
	Logger *slog.Logger
	file   *os.File
	path   string
}

// Path 返回当前日志文件路径。
func (h *Handle) Path() string { return h.path }

// Close 关闭底层文件。
func (h *Handle) Close() error {
	if h.file != nil {
		return h.file.Close()
	}
	return nil
}

// New 初始化日志。写文件失败时降级为只写 stdout，不阻塞启动。
func New(o Options) (*Handle, error) {
	level := parseLevel(o.Level)

	var writers []io.Writer
	h := &Handle{}

	if o.Dir != "" {
		if err := os.MkdirAll(o.Dir, 0o755); err != nil {
			return nil, fmt.Errorf("创建日志目录: %w", err)
		}
		p := filepath.Join(o.Dir, o.Proc+".log")
		f, err := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if err != nil {
			return nil, fmt.Errorf("打开日志文件: %w", err)
		}
		h.file = f
		h.path = p
		writers = append(writers, &rotator{f: f, path: p, size: sizeOf(f)})
	}
	if o.Stdout || len(writers) == 0 {
		writers = append(writers, os.Stdout)
	}

	handler := slog.NewJSONHandler(io.MultiWriter(writers...), &slog.HandlerOptions{
		Level: level,
		ReplaceAttr: func(groups []string, a slog.Attr) slog.Attr {
			if a.Key == slog.TimeKey {
				a.Key = "ts"
			}
			return a
		},
	})
	h.Logger = slog.New(handler).With("proc", o.Proc)
	return h, nil
}

func parseLevel(s string) slog.Level {
	switch strings.ToLower(s) {
	case "debug":
		return slog.LevelDebug
	case "warn", "warning":
		return slog.LevelWarn
	case "error":
		return slog.LevelError
	default:
		return slog.LevelInfo
	}
}

func sizeOf(f *os.File) int64 {
	st, err := f.Stat()
	if err != nil {
		return 0
	}
	return st.Size()
}

// rotator 在写入超过阈值时滚动文件（.1 最新，最多 maxKeep 份）。
type rotator struct {
	mu   sync.Mutex
	f    *os.File
	path string
	size int64
}

func (r *rotator) Write(p []byte) (int, error) {
	r.mu.Lock()
	defer r.mu.Unlock()

	if r.size+int64(len(p)) > maxSize {
		r.rotate()
	}
	n, err := r.f.Write(p)
	r.size += int64(n)
	return n, err
}

func (r *rotator) rotate() {
	_ = r.f.Close()
	for i := maxKeep - 1; i >= 1; i-- {
		old := fmt.Sprintf("%s.%d", r.path, i)
		neu := fmt.Sprintf("%s.%d", r.path, i+1)
		_ = os.Rename(old, neu)
	}
	_ = os.Rename(r.path, r.path+".1")
	if f, err := os.OpenFile(r.path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644); err == nil {
		r.f = f
		r.size = 0
	}
}

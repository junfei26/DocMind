package sidecar

import (
	"strings"
	"sync"
)

// ring 保存子进程 stderr 的最后 N 行，用于诊断（AGENTS.md §6.4）。
type ring struct {
	mu    sync.Mutex
	lines []string
	max   int
}

func newRing(max int) *ring {
	if max <= 0 {
		max = 200
	}
	return &ring{max: max}
}

func (r *ring) add(line string) {
	line = strings.TrimRight(line, "\r\n")
	if strings.TrimSpace(line) == "" {
		return
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	r.lines = append(r.lines, line)
	if len(r.lines) > r.max {
		r.lines = r.lines[len(r.lines)-r.max:]
	}
}

// tail 返回最后 n 行（n<=0 表示全部）。
func (r *ring) tail(n int) string {
	r.mu.Lock()
	defer r.mu.Unlock()
	lines := r.lines
	if n > 0 && len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return strings.Join(lines, "\n")
}

// Package security 负责路径授权校验与日志脱敏（AGENTS.md §7.1 / §4.6）。
package security

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Abs 规范化绝对路径：Clean + Abs，Windows 下补长路径前缀的判定。
func Abs(p string) (string, error) {
	if strings.TrimSpace(p) == "" {
		return "", fmt.Errorf("路径为空")
	}
	abs, err := filepath.Abs(p)
	if err != nil {
		return "", fmt.Errorf("解析绝对路径: %w", err)
	}
	return filepath.Clean(abs), nil
}

// Eval 解析符号链接/junction，防穿越。
func Eval(p string) (string, error) {
	abs, err := Abs(p)
	if err != nil {
		return "", err
	}
	real, err := filepath.EvalSymlinks(abs)
	if err != nil {
		// 不存在或无权访问时退回原绝对路径，由调用方决定是否报错。
		return abs, nil
	}
	return real, nil
}

// Within 判断 target 是否位于 roots 中任一目录之内（大小写不敏感，Windows 语义）。
func Within(roots []string, target string) (bool, error) {
	realTarget, err := Eval(target)
	if err != nil {
		return false, err
	}
	for _, r := range roots {
		realRoot, err := Eval(r)
		if err != nil {
			continue
		}
		if sameOrChild(realRoot, realTarget) {
			return true, nil
		}
	}
	return false, nil
}

func sameOrChild(root, target string) bool {
	root = strings.TrimRight(root, string(os.PathSeparator))
	target = strings.TrimRight(target, string(os.PathSeparator))
	if strings.EqualFold(root, target) {
		return true
	}
	return strings.HasPrefix(strings.ToLower(target), strings.ToLower(root)+string(os.PathSeparator))
}

// Redact 把完整路径脱敏成 `…\父目录\文件名`，用于日志。
func Redact(p string) string {
	if p == "" {
		return ""
	}
	name := filepath.Base(p)
	parent := filepath.Base(filepath.Dir(p))
	if parent == "." || parent == string(os.PathSeparator) || parent == "" {
		return name
	}
	return "…" + string(os.PathSeparator) + parent + string(os.PathSeparator) + name
}

// Exists 判断路径是否存在。
func Exists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}

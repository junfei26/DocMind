//go:build !windows

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"time"
)

// markBoot 在非 Windows 平台上同样落一行启动标记。
func markBoot(dataDir string) {
	dir := filepath.Join(dataDir, "logs")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return
	}
	line := fmt.Sprintf("%s boot pid=%d\n", time.Now().Format(time.RFC3339), os.Getpid())
	if f, err := os.OpenFile(filepath.Join(dir, "boot.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644); err == nil {
		_, _ = f.WriteString(line)
		_ = f.Close()
	}
}

// fatal 在非 Windows 平台上只写日志并输出到 stderr。
func fatal(dataDir, stage string, err error) {
	if dataDir == "" {
		dataDir = filepath.Join(os.Getenv("HOME"), ".local", "share", "DocMind")
	}
	logDir := filepath.Join(dataDir, "logs")
	_ = os.MkdirAll(logDir, 0o755)
	logPath := filepath.Join(logDir, "fatal.log")

	msg := fmt.Sprintf("%s [%s] %v\n", time.Now().Format(time.RFC3339), stage, err)
	if f, ferr := os.OpenFile(logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644); ferr == nil {
		_, _ = f.WriteString(msg)
		_ = f.Close()
	}
	fmt.Fprintf(os.Stderr, "%s（日志：%s）\n", msg, logPath)
}

func showErrorBox(title, text string) {}
func showInfoBox(title, text string)  {}

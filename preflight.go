package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// ensureDataDir 选一个真正可写的数据目录。
//
// 契约上的默认位置是 %LOCALAPPDATA%\DocMind。但在受限环境（沙箱进程、受控目录、
// 安全软件）里，%LOCALAPPDATA% 和 %TEMP% 都可能被拒绝；这时退到程序目录旁边，
// 保证应用仍能启动，并把实际使用的位置写进日志（AGENTS.md §5.5 可诊断优先）。
func ensureDataDir() (string, error) {
	var candidates []string
	if preferred := os.Getenv("DOCMIND_HOME"); preferred != "" {
		candidates = append(candidates, preferred)
	} else if la := os.Getenv("LOCALAPPDATA"); la != "" {
		candidates = append(candidates, filepath.Join(la, "DocMind"))
	}
	if tmp := os.TempDir(); tmp != "" {
		candidates = append(candidates, filepath.Join(tmp, "DocMind"))
	}
	if exe, err := os.Executable(); err == nil {
		exeDir := filepath.Dir(exe)
		// 最后两级兜底：程序目录旁的 DocMind-data，再不行就直接用程序目录
		candidates = append(candidates, filepath.Join(exeDir, "DocMind-data"), exeDir)
	}

	var attempts []string
	for i, dir := range candidates {
		if err := probeWritable(dir); err != nil {
			attempts = append(attempts, fmt.Sprintf("  · %s —— %v", dir, err))
			continue
		}
		if i > 0 {
			fmt.Fprintf(os.Stderr, "数据目录 %s 不可写，改用 %s\n", candidates[0], dir)
		}
		return dir, nil
	}

	return "", fmt.Errorf("所有候选目录都不可写：\n%s", strings.Join(attempts, "\n"))
}

// probeWritable 实际创建目录 + 写一个临时文件，避免只看 os.Stat 的误判。
func probeWritable(dir string) error {
	if err := os.MkdirAll(filepath.Join(dir, "logs"), 0o755); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, ".write-probe-*")
	if err != nil {
		return err
	}
	name := f.Name()
	_ = f.Close()
	_ = os.Remove(name)
	return nil
}

// preflight 检查窗口创建必须满足的条件。
// wails 在窗口创建失败时会直接 os.Exit，用户只看到"没反应"，
// 所以这里提前拦住并给出可执行的提示。
func preflight(dataDir string) error {
	warnIfElevated()

	webviewDir := filepath.Join(dataDir, "webview")
	if err := os.MkdirAll(webviewDir, 0o755); err != nil {
		return fmt.Errorf("WebView2 数据目录创建失败：%s\n（%v）\n\n安全软件可能拦截了该目录", webviewDir, err)
	}

	if v := webview2RuntimeVersion(); v == "" {
		return fmt.Errorf("未检测到 Microsoft Edge WebView2 运行时\n\n请安装后重试：\nhttps://developer.microsoft.com/microsoft-edge/webview2/")
	}
	return nil
}

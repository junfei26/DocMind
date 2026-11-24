package main

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"time"
)

// runSelfCheck 实现 `DocMind.exe --self-check`：
// 不起窗口、不依赖 WebView2，把能查的环境事实写进文件并返回退出码。
// 用途：当"双击没反应"时，先确认进程到底能不能跑起来。
func runSelfCheck(dataDir string) int {
	exe, _ := os.Executable()
	exeDir := filepath.Dir(exe)

	var b []byte
	add := func(format string, args ...any) {
		b = append(b, []byte(fmt.Sprintf(format+"\n", args...))...)
	}

	add("DocMind self-check")
	add("时间: %s", time.Now().Format(time.RFC3339))
	add("版本: %s", version())
	add("平台: %s/%s", runtime.GOOS, runtime.GOARCH)
	add("exe: %s", exe)
	add("工作目录: %s", mustGetwd())
	add("首选数据目录: %s", filepath.Join(os.Getenv("LOCALAPPDATA"), "DocMind"))
	add("实际数据目录: %s（可写=%v）", dataDir, probeWritable(dataDir) == nil)
	add("WebView2 运行时: %s", orNone(webview2RuntimeVersion()))
	add("WebView2 数据目录: %s（可建=%v）", filepath.Join(dataDir, "webview"),
		mkdirProbe(filepath.Join(dataDir, "webview")) == nil)
	add("结果: 进程可以正常执行；若窗口仍未出现，问题在 WebView2 或安全软件拦截")

	report := string(b)
	fmt.Print(report)

	written := false
	for _, dir := range []string{exeDir, dataDir, os.TempDir()} {
		if dir == "" {
			continue
		}
		p := filepath.Join(dir, "docmind-selfcheck.txt")
		if err := os.WriteFile(p, []byte(report), 0o644); err == nil {
			fmt.Printf("报告已写入: %s\n", p)
			written = true
		}
	}
	if !written {
		return 1
	}
	return 0
}

func version() string {
	return appVersion
}

func mustGetwd() string {
	wd, err := os.Getwd()
	if err != nil {
		return "?"
	}
	return wd
}

func mkdirProbe(dir string) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	return nil
}

func orNone(s string) string {
	if s == "" {
		return "未安装"
	}
	return s
}

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	mbIconError       = 0x00000010
	mbIconInformation = 0x00000040
	mbTopmost         = 0x00040000
)

// markBoot 在进程启动的第一时间落一行 boot.log。
//
// 它区分两种"双击没反应"：boot.log 没新增 → 进程根本没被启动（安全软件/策略拦截）；
// boot.log 有新增但 app.log 没有 → 进程起来了，死在初始化阶段（看 fatal.log）。
func markBoot(dataDir string) {
	line := fmt.Sprintf("%s boot pid=%d args=%q\n", time.Now().Format(time.RFC3339), os.Getpid(), os.Args[1:])

	dirs := []string{filepath.Join(dataDir, "logs")}
	if tmp := os.TempDir(); tmp != "" {
		dirs = append(dirs, filepath.Join(tmp, "DocMind", "logs"))
	}
	if exe, err := os.Executable(); err == nil {
		dirs = append(dirs, filepath.Dir(exe)) // 最后兜底：写到程序目录，几乎必经
	}

	for _, dir := range dirs {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			continue
		}
		f, err := os.OpenFile(filepath.Join(dir, "boot.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if err != nil {
			continue
		}
		_, _ = f.WriteString(line)
		_ = f.Close()
	}
}

// fatal 处理"启动阶段就失败"的情况。
//
// GUI 子系统程序没有控制台：双击运行时错误信息会彻底消失，用户只看到"没反应"。
// 所以这里做两件事：落盘 fatal.log（可诊断）+ 弹窗（用户能看见）。
func fatal(dataDir, stage string, err error) {
	if dataDir == "" {
		dataDir = filepath.Join(os.Getenv("LOCALAPPDATA"), "DocMind")
	}

	msg := fmt.Sprintf("%s [%s] %v\n", time.Now().Format(time.RFC3339), stage, err)
	fmt.Fprint(os.Stderr, msg)

	// 落盘：数据目录写不了就退到程序目录，尽量保证留得下证据。
	logPath := ""
	dirs := []string{filepath.Join(dataDir, "logs")}
	if exe, eerr := os.Executable(); eerr == nil {
		dirs = append(dirs, filepath.Dir(exe))
	}
	for _, dir := range dirs {
		if mkErr := os.MkdirAll(dir, 0o755); mkErr != nil {
			continue
		}
		p := filepath.Join(dir, "fatal.log")
		f, ferr := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if ferr != nil {
			continue
		}
		_, _ = f.WriteString(msg)
		_ = f.Close()
		logPath = p
		break
	}
	if logPath == "" {
		logPath = "（无可用日志目录）"
	}

	showErrorBox(
		"DocMind 启动失败",
		fmt.Sprintf("%s\n阶段：%s\n\n日志：%s\n\n常见原因：\n· 数据目录与临时目录都不可写\n· 缺少 WebView2 运行时\n· 安全软件拦截", err, stage, logPath),
	)
}

// showErrorBox 用 user32 弹一个错误框，不引入额外依赖。
func showErrorBox(title, text string) { showMsgBox(title, text, mbIconError|mbTopmost) }

// showInfoBox 弹一个提示框。
func showInfoBox(title, text string) { showMsgBox(title, text, mbIconInformation|mbTopmost) }

func showMsgBox(title, text string, flags uintptr) {
	user32 := windows.NewLazySystemDLL("user32.dll")
	proc := user32.NewProc("MessageBoxW")
	titlePtr, err1 := windows.UTF16PtrFromString(title)
	textPtr, err2 := windows.UTF16PtrFromString(text)
	if err1 != nil || err2 != nil {
		return
	}
	_, _, _ = proc.Call(
		0,
		uintptr(unsafe.Pointer(textPtr)),
		uintptr(unsafe.Pointer(titlePtr)),
		flags,
	)
}

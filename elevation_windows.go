//go:build windows

package main

import (
	"fmt"
	"os"

	"golang.org/x/sys/windows"
)

// warnIfElevated 解释“打开/定位没反应”的环境原因：管理员进程无法激活 AppX 默认应用。
func warnIfElevated() {
	if !windows.GetCurrentProcessToken().IsElevated() {
		return
	}
	// CI/冒烟是无人点击的自动化环境：不能弹阻塞式消息框。
	if os.Getenv("DOCMIND_SKIP_ELEVATION_WARNING") == "1" || os.Getenv("CI") == "true" {
		fmt.Fprintln(os.Stderr, "DocMind elevated: skip interactive warning (automation)")
		return
	}
	showInfoBox("DocMind 权限提示",
		"检测到 DocMind 正在以管理员权限运行。\n\n"+
			"Windows 会阻止管理员进程激活默认应用和资源管理器定位，表现为“打开/打开方式/定位没反应”。\n\n"+
			"请关闭 DocMind，然后从资源管理器双击 DocMind.exe（或普通权限终端）重新启动。")
}

// DocMind 桌面应用入口：只做装配，不写业务。
//
// 位置说明：Wails v2 的 CLI（wails build / wails generate module）要求 main 包位于
// 项目根目录，因此入口放在这里而不是 cmd/ 下（AGENTS.md §3 已同步）。
package main

import (
	"embed"
	"fmt"
	"os"
	"path/filepath"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/windows"

	"docmind/internal/app"
)

//go:embed all:frontend/dist
var assets embed.FS

// appVersion 会在构建时被覆盖（也可用 -ldflags 注入），默认跟随 internal/app。
var appVersion = app.Version
func main() {
	// 第一件事：留痕。区分"进程没起来"与"起来了但失败"（见 fatal_windows.go）。
	dataDir, derr := ensureDataDir()
	if derr != nil {
		fatal("", "data-dir", derr)
		os.Exit(1)
	}
	// 让 app 层使用最终选定的目录（可能是回退目录）。
	_ = os.Setenv("DOCMIND_HOME", dataDir)
	markBoot(dataDir)

	// 诊断入口：不创建窗口，只输出环境事实（"双击没反应"时先跑这个）。
	if len(os.Args) > 1 && os.Args[1] == "--self-check" {
		os.Exit(runSelfCheck(dataDir))
	}

	defer func() {
		if r := recover(); r != nil {
			fatal(dataDir, "panic", fmt.Errorf("%v", r))
			os.Exit(1)
		}
	}()

	application := app.New()
	dataDir = application.DataDir()

	// 窗口创建失败时 wails 会直接 os.Exit，用户只看到"没反应"；
	// 所以关键前置条件在这里先检查并弹窗（见 preflight.go）。
	// 构建期（wails build 会临时运行本程序来生成绑定）用 DOCMIND_SKIP_PREFLIGHT=1 跳过。
	if os.Getenv("DOCMIND_SKIP_PREFLIGHT") != "1" {
		if err := preflight(dataDir); err != nil {
			fatal(dataDir, "preflight", err)
			os.Exit(1)
		}
	}

	err := wails.Run(&options.App{
		Title:     "DocMind · 本地文档问答",
		Width:     1280,
		Height:    840,
		MinWidth:  1024,
		MinHeight: 680,
		AssetServer: &assetserver.Options{
			Assets: assets,
		},
		BackgroundColour: &options.RGBA{R: 17, G: 19, B: 24, A: 255},
		// WebView2 的用户数据目录落在应用数据目录内，避免污染用户目录，
		// 也让受限环境下有一个明确可写的路径（AGENTS.md §3.1）。
		Windows: &windows.Options{
			WebviewUserDataPath: filepath.Join(application.DataDir(), "webview"),
		},
		OnStartup:  application.OnStartup,
		OnDomReady: application.OnDomReady,
		OnShutdown: application.OnShutdown,
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId: "com.docmind.app",
			// 第二个实例会被拦下并退出；不弹提示的话用户只会看到"双击没反应"。
			OnSecondInstanceLaunch: func(data options.SecondInstanceData) {
				showInfoBox("DocMind 已经在运行",
					"检测到 DocMind 已启动过（可能是最小化或在任务栏里）。\n\n请切换到已有窗口；如果没有可见窗口，请在任务管理器中结束 DocMind.exe 后重试。")
			},
		},
		Bind: []interface{}{
			application.Bindings(),
		},
	})
	if err != nil {
		fatal(dataDir, "wails.Run", err)
		os.Exit(1)
	}
}

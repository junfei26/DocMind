// Package app 负责装配与生命周期：配置、日志、持久化、引擎监管、绑定。
package app

import (
	"context"
	"log/slog"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"

	"docmind/internal/binding"
	"docmind/internal/config"
	"docmind/internal/event"
	"docmind/internal/logging"
	"docmind/internal/sidecar"
	"docmind/internal/store"
)

// Version 是当前构建版本。
const Version = "0.1.0-m0"

// App 是 Wails 生命周期宿主。
type App struct {
	mu         sync.Mutex
	ctx        context.Context
	log        *slog.Logger
	logHandle  *logging.Handle
	cfg        *config.Config
	cfgPath    string
	dataDir    string
	roots      *store.Roots
	sup        *sidecar.Supervisor
	bind       *binding.Binding
	lifeCtx    context.Context
	lifeCancel context.CancelFunc
}

// New 完成所有非 Wails 依赖的初始化（很快，不阻塞窗口）。
func New() *App {
	dataDir := config.DataDir()
	_ = os.MkdirAll(filepath.Join(dataDir, "logs"), 0o755)
	_ = os.MkdirAll(filepath.Join(dataDir, "config"), 0o755)

	handle, err := logging.New(logging.Options{
		Dir:   filepath.Join(dataDir, "logs"),
		Level: levelFromEnv(),
		Proc:  "app",
	})
	var logger *slog.Logger
	if err != nil || handle == nil {
		logger = slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("proc", "app")
	} else {
		logger = handle.Logger
	}

	cfgPath := filepath.Join(dataDir, "config", "config.yaml")
	cfg, cerr := config.Load(cfgPath)
	if cerr != nil {
		logger.Error("读取配置失败，使用默认值", "err", cerr)
		cfg = config.Default()
	}

	roots, rerr := store.OpenRoots(filepath.Join(dataDir, "roots.json"))
	if rerr != nil {
		logger.Error("读取根目录清单失败，重置为空", "err", rerr)
		roots, _ = store.OpenRoots(filepath.Join(dataDir, "roots.json.none"))
	}

	a := &App{
		log:       logger,
		logHandle: handle,
		cfg:       cfg,
		cfgPath:   cfgPath,
		dataDir:   dataDir,
		roots:     roots,
	}
	a.lifeCtx, a.lifeCancel = context.WithCancel(context.Background())

	repoRoot := findRepoRoot()
	sup := sidecar.New(sidecar.Options{
		DataDir:   dataDir,
		RepoRoot:  repoRoot,
		AllowPy:   os.Getenv("DOCMIND_STRICT_SIDECAR") != "1",
		PythonExe: os.Getenv("DOCMIND_PYTHON"),
		FixedPort: fixedPort(),
		Level:     levelFromEnv(),
		Logger:    logger,
	})
	sup.OnStatus(func(st sidecar.Status) {
		a.emit(event.SidecarStatus, st)
	})
	a.sup = sup

	a.bind = binding.New(binding.Deps{
		Version:    Version,
		DataDir:    dataDir,
		ConfigPath: cfgPath,
		Config:     cfg,
		Roots:      roots,
		Sup:        sup,
		Emit:       a.emit,
		Logger:     logger,
	})

	logger.Info("应用初始化完成", "version", Version, "data_dir", dataDir, "repo_root", repoRoot)
	return a
}

// Bindings 返回给 wails.Run 的绑定对象。
func (a *App) Bindings() *binding.Binding { return a.bind }

// DataDir 返回数据根目录（供窗口/WebView 配置使用）。
func (a *App) DataDir() string { return a.dataDir }

// OnStartup 由 Wails 调用：注入 ctx 并异步拉起引擎。
func (a *App) OnStartup(ctx context.Context) {
	a.mu.Lock()
	a.ctx = ctx
	a.mu.Unlock()

	a.bind.SetContext(ctx)

	go func() {
		if err := a.sup.Start(a.lifeCtx); err != nil {
			a.log.Error("引擎启动失败", "err", err, "stderr", a.sup.Stderr(20))
			return
		}
		a.sup.Watch(a.lifeCtx)
	}()
}

// OnDomReady 在界面就绪后补发一次状态，避免前端错过首个事件。
func (a *App) OnDomReady(ctx context.Context) {
	runtime.EventsEmit(ctx, event.SidecarStatus, a.sup.Status())
}

// OnShutdown 优雅退出：停引擎 → 关日志。
func (a *App) OnShutdown(ctx context.Context) {
	a.lifeCancel()

	sctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	if err := a.sup.Stop(sctx); err != nil {
		a.log.Warn("停止引擎失败", "err", err)
	}

	if a.logHandle != nil {
		_ = a.logHandle.Close()
	}
}

func (a *App) emit(name string, payload any) {
	a.mu.Lock()
	ctx := a.ctx
	a.mu.Unlock()
	if ctx == nil {
		return
	}
	runtime.EventsEmit(ctx, name, payload)
}

func levelFromEnv() string {
	if v := os.Getenv("DOCMIND_LOG_LEVEL"); v != "" {
		return v
	}
	if os.Getenv("DOCMIND_DEV") == "1" {
		return "debug"
	}
	return "info"
}

// fixedPort 在开发模式下固定 8765，便于直连调试；生产用动态端口。
func fixedPort() int {
	if os.Getenv("DOCMIND_DEV") == "1" {
		return 8765
	}
	return 0
}

// findRepoRoot 从可执行文件向上找 go.mod，找不到则用工作目录（开发场景）。
func findRepoRoot() string {
	if v := os.Getenv("DOCMIND_REPO"); v != "" {
		return v
	}
	if exe, err := os.Executable(); err == nil {
		dir := filepath.Dir(exe)
		for i := 0; i < 6; i++ {
			if _, err := os.Stat(filepath.Join(dir, "go.mod")); err == nil {
				return dir
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	if wd, err := os.Getwd(); err == nil {
		return wd
	}
	return "."
}

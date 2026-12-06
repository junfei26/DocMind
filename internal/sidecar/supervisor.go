// Package sidecar 管理 Python 引擎子进程的生命周期：
// 启动 → 握手 → 健康巡检 → 崩溃自愈 → 优雅退出 → 兜底杀树（AGENTS.md §6）。
package sidecar

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"docmind/internal/apperr"
	"docmind/internal/client"
	"docmind/internal/id"
	"docmind/internal/security"
)

// State 是引擎状态机。
type State string

const (
	StateStarting State = "starting"
	StateReady    State = "ready"
	StateDegraded State = "degraded"
	StateFailed   State = "failed"
	// StateStopped 表示被主动关闭（应用退出 / 用户重启引擎），区别于崩溃的 failed。
	StateStopped State = "stopped"
)

const (
	handshakeTimeout = 30 * time.Second
	healthInterval   = 5 * time.Second
	healthTimeout    = 2 * time.Second
	maxRestarts      = 3
	restartWindow    = 10 * time.Minute
	stopGrace        = 5 * time.Second
)

// Status 是发给前端的状态（事件 sidecar:status）。
type Status struct {
	State   State  `json:"state"`
	Port    int    `json:"port"`
	Version string `json:"version"`
	Code    string `json:"code,omitempty"`
	Message string `json:"message,omitempty"`
}

// Options 是监管器参数。
type Options struct {
	DataDir      string
	RepoRoot     string
	AllowPy      bool   // 允许 python -m docmind 回退（仅开发/未打包时）
	PythonExe    string // 默认 python
	FixedPort    int    // 0 = 动态端口
	Level        string
	WhisperModel string // S-11：tiny|base|small，写入 DOCMIND_WHISPER_MODEL
	Logger       *slog.Logger
}

// Supervisor 独占管理一个 sidecar 子进程。
type Supervisor struct {
	mu       sync.Mutex
	opts     Options
	state    State
	code     string
	message  string
	port     int
	version  string
	token    string
	baseURL  string
	cli      *client.Client
	cmd      *exec.Cmd
	job      *jobObject
	stderr   *ring
	exited   chan struct{}
	stopping bool
	restarts []time.Time
	onStatus func(Status)
}

// New 创建监管器（不启动进程）。
func New(o Options) *Supervisor {
	return &Supervisor{
		opts:   o,
		state:  StateStarting,
		stderr: newRing(200),
	}
}

// OnStatus 注册状态回调（在锁外调用）。
func (s *Supervisor) OnStatus(f func(Status)) {
	s.mu.Lock()
	s.onStatus = f
	s.mu.Unlock()
}

// Status 返回当前状态快照。
func (s *Supervisor) Status() Status {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.statusLocked()
}

func (s *Supervisor) statusLocked() Status {
	return Status{State: s.state, Port: s.port, Version: s.version, Code: s.code, Message: s.message}
}

// BaseURL 返回引擎地址；未就绪时为空。
func (s *Supervisor) BaseURL() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.baseURL
}

// Token 返回本进程的随机 token（只存内存）。
func (s *Supervisor) Token() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.token
}

// Client 返回与引擎通信的客户端；未启动时为 nil。
func (s *Supervisor) Client() *client.Client {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.cli
}

// Stderr 返回子进程 stderr 尾部，用于诊断。
func (s *Supervisor) Stderr(n int) string { return s.stderr.tail(n) }

func (s *Supervisor) log() *slog.Logger {
	if s.opts.Logger != nil {
		return s.opts.Logger
	}
	return slog.Default()
}

func (s *Supervisor) setState(st State, code, msg string) {
	s.mu.Lock()
	s.state = st
	s.code = code
	s.message = msg
	cb := s.onStatus
	status := s.statusLocked()
	s.mu.Unlock()
	s.log().Info("sidecar 状态变更", "state", string(st), "port", status.Port, "code", code, "message", msg)
	if cb != nil {
		cb(status)
	}
}

// Start 启动子进程并完成握手 + 首次健康校验。
func (s *Supervisor) Start(ctx context.Context) error {
	s.mu.Lock()
	if s.cmd != nil {
		s.mu.Unlock()
		return nil
	}
	opts := s.opts
	s.state = StateStarting
	s.code = ""
	s.message = ""
	s.mu.Unlock()
	s.emitStatus()

	spec, err := resolveExecutable(opts)
	if err != nil {
		s.setState(StateFailed, apperr.CodeSidecarDown, err.Error())
		return err
	}

	port := opts.FixedPort
	if port == 0 {
		p, perr := freePort()
		if perr != nil {
			e := apperr.Wrap(perr, apperr.CodeSidecarDown, "无法分配空闲端口")
			s.setState(StateFailed, e.Code, e.Message)
			return e
		}
		port = p
	}
	token := id.Random(32)

	args := buildSidecarArgs(spec, port, token, opts)

	// 禁止 shell 拼接：直接 exec 可执行文件（AGENTS.md §8.1-4）。
	cmd := exec.Command(spec.name, args...)
	cmd.Dir = spec.dir
	cmd.Env = buildEnv(opts, spec)
	cmd.SysProcAttr = sysProcAttr()

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		e := apperr.Wrap(err, apperr.CodeSidecarDown, "无法接管引擎输出")
		s.setState(StateFailed, e.Code, e.Message)
		return e
	}
	stderrPipe, err := cmd.StderrPipe()
	if err != nil {
		e := apperr.Wrap(err, apperr.CodeSidecarDown, "无法接管引擎错误输出")
		s.setState(StateFailed, e.Code, e.Message)
		return e
	}

	if err := cmd.Start(); err != nil {
		e := apperr.Wrap(err, apperr.CodeSidecarDown, "启动引擎失败",
			apperr.Hint("确认 docmind-sidecar.exe 存在，或运行 scripts/dev.ps1"))
		s.setState(StateFailed, e.Code, e.Message)
		return e
	}

	job, jobErr := newJobObject()
	if jobErr != nil {
		s.log().Warn("创建 Job Object 失败，孤儿兜底降级", "err", jobErr)
	} else if err := job.Assign(cmd.Process); err != nil {
		s.log().Warn("子进程加入 Job Object 失败", "err", err)
	}

	exited := make(chan struct{})
	go func() {
		_ = cmd.Wait()
		close(exited)
	}()
	go s.drainStderr(stderrPipe)

	readyCh := make(chan handshake, 1)
	go s.drainStdout(stdout, readyCh)

	s.log().Info("已拉起引擎", "exe", filepath.Base(spec.name), "port", port, "mode", spec.kind)

	var hs handshake
	select {
	case hs = <-readyCh:
	case <-time.After(handshakeTimeout):
		s.terminate(cmd, exited)
		e := apperr.New(apperr.CodeSidecarDown, "引擎启动超时", apperr.Hint("打开日志目录查看 sidecar.log"))
		s.setState(StateFailed, e.Code, e.Message)
		return e
	case <-exited:
		e := apperr.New(apperr.CodeSidecarDown, "引擎启动后立即退出", apperr.Hint("打开日志目录查看 sidecar.log"))
		e.Details = map[string]any{"stderr_tail": s.stderr.tail(20)}
		s.setState(StateFailed, e.Code, e.Message)
		return e
	case <-ctx.Done():
		s.terminate(cmd, exited)
		e := apperr.Wrap(ctx.Err(), apperr.CodeSidecarDown, "启动被取消")
		s.setState(StateFailed, e.Code, e.Message)
		return e
	}

	if hs.Port > 0 {
		port = hs.Port
	}
	base := fmt.Sprintf("http://127.0.0.1:%d", port)
	cli := client.New(base, token, s.opts.Logger)

	hctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	health, herr := cli.Health(hctx, id.New())
	cancel()
	if herr != nil {
		s.terminate(cmd, exited)
		_ = job.Close()
		e := apperr.Wrap(herr, apperr.CodeSidecarDown, "引擎健康检查失败")
		s.setState(StateFailed, e.Code, e.Message)
		return e
	}

	s.mu.Lock()
	s.cmd = cmd
	s.job = job
	s.exited = exited
	s.token = token
	s.port = port
	s.baseURL = base
	s.cli = cli
	s.version = hs.Version
	s.state = StateReady
	s.code = ""
	s.message = ""
	s.mu.Unlock()
	s.emitStatus()
	s.log().Info("引擎就绪", "port", port, "version", health.Version)

	// 进程意外退出 → 立即进入恢复流程，不等健康巡检。
	go func() {
		<-exited
		s.mu.Lock()
		stopping := s.stopping
		s.mu.Unlock()
		if stopping {
			return
		}
		s.log().Warn("引擎进程退出", "stderr", s.stderr.tail(10))
		s.setState(StateDegraded, apperr.CodeSidecarDown, "引擎异常退出，正在重启")
		s.recover(ctx)
	}()

	return nil
}

// Stop 优雅停止：HTTP shutdown → 等待 → 杀进程树 → 关闭 Job Object。
func (s *Supervisor) Stop(ctx context.Context) error {
	s.mu.Lock()
	s.stopping = true
	cmd := s.cmd
	cli := s.cli
	exited := s.exited
	job := s.job
	s.mu.Unlock()

	if cmd == nil {
		return nil
	}

	if cli != nil {
		sctx, cancel := context.WithTimeout(ctx, stopGrace)
		_ = cli.Shutdown(sctx, id.New())
		cancel()
	}

	select {
	case <-exited:
	case <-time.After(stopGrace):
		s.log().Warn("引擎未在 5s 内退出，强制终止")
		s.terminate(cmd, exited)
	}

	_ = job.Close()

	s.mu.Lock()
	s.cmd = nil
	s.job = nil
	s.cli = nil
	s.exited = nil
	s.baseURL = ""
	s.port = 0
	s.stopping = false
	s.state = StateStopped
	s.code = ""
	s.message = ""
	s.mu.Unlock()
	s.emitStatus()
	return nil
}

// Restart 供 UI 的「重启引擎」按钮使用。
func (s *Supervisor) Restart(ctx context.Context) error {
	if err := s.Stop(ctx); err != nil {
		s.log().Warn("停止引擎失败", "err", err)
	}
	return s.Start(ctx)
}

// Watch 每 5s 巡检一次；连续 3 次失败视为挂起并自愈。阻塞运行，随 ctx 结束。
func (s *Supervisor) Watch(ctx context.Context) {
	t := time.NewTicker(healthInterval)
	defer t.Stop()

	fails := 0
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		}

		s.mu.Lock()
		state := s.state
		cli := s.cli
		s.mu.Unlock()

		if state != StateReady || cli == nil {
			continue
		}

		hctx, cancel := context.WithTimeout(ctx, healthTimeout)
		_, err := cli.Health(hctx, id.New())
		cancel()

		if err == nil {
			if fails > 0 {
				s.log().Info("引擎健康恢复")
			}
			fails = 0
			continue
		}

		fails++
		s.log().Warn("引擎健康检查失败", "连续失败", fails)
		if fails >= 3 {
			fails = 0
			s.setState(StateDegraded, apperr.CodeSidecarDown, "引擎无响应，正在重启")
			s.recover(ctx)
		}
	}
}

// recover 在重启预算内重启引擎；超预算进入 failed，由用户手动重启。
func (s *Supervisor) recover(ctx context.Context) {
	if !s.allowRestart() {
		s.setState(StateFailed, apperr.CodeSidecarDown, "引擎多次异常退出，请手动重启引擎")
		return
	}

	if err := s.Stop(ctx); err != nil {
		s.log().Warn("恢复前停止引擎失败", "err", err)
	}
	// Stop 会把 stopping 复位，这里重新允许启动。
	if err := s.Start(ctx); err != nil {
		s.log().Error("引擎重启失败", "err", err)
		s.setState(StateFailed, apperr.CodeSidecarDown, "引擎重启失败："+err.Error())
	}
}

func (s *Supervisor) allowRestart() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	cut := time.Now().Add(-restartWindow)
	kept := s.restarts[:0]
	for _, t := range s.restarts {
		if t.After(cut) {
			kept = append(kept, t)
		}
	}
	s.restarts = kept
	if len(s.restarts) >= maxRestarts {
		return false
	}
	s.restarts = append(s.restarts, time.Now())
	return true
}

func (s *Supervisor) emitStatus() {
	s.mu.Lock()
	cb := s.onStatus
	status := s.statusLocked()
	s.mu.Unlock()
	if cb != nil {
		cb(status)
	}
}

func (s *Supervisor) terminate(cmd *exec.Cmd, exited <-chan struct{}) {
	if cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
	select {
	case <-exited:
	case <-time.After(2 * time.Second):
	}
}

func (s *Supervisor) drainStderr(r io.Reader) {
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	for sc.Scan() {
		line := sc.Text()
		s.stderr.add(line)
		s.log().Debug("sidecar stderr", "line", strings.TrimSpace(line))
	}
}

func (s *Supervisor) drainStdout(r io.Reader, ready chan<- handshake) {
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		var hs handshake
		if err := json.Unmarshal([]byte(line), &hs); err == nil && hs.Event == "ready" {
			select {
			case ready <- hs:
			default:
			}
			continue
		}
		s.log().Debug("sidecar stdout", "line", line)
	}
}

type handshake struct {
	Event   string `json:"event"`
	PID     int    `json:"pid"`
	Port    int    `json:"port"`
	Version string `json:"version"`
	API     string `json:"api"`
}

// execSpec 描述如何拉起引擎。
type execSpec struct {
	name string
	args []string
	dir  string
	env  []string
	kind string
}

// buildSidecarArgs 构造引擎 argv（AGENTS.md §6.4）。
//
// token 必须用 `--token=<value>` 的单参数形式：token 是 base64url（字母表含 '-'），
// 一旦以 '-' 开头，argparse 会把裸值当成选项并报 "expected one argument"，
// 引擎启动即退出、应用报 E_SIDECAR_DOWN（2026-11-27 门禁抓到的真实偶发故障，
// 概率约 1/64）。data-dir 同理防御以 '-' 开头的路径。
func buildSidecarArgs(spec execSpec, port int, token string, opts Options) []string {
	args := append([]string{}, spec.args...)
	return append(args,
		"--host", "127.0.0.1",
		"--port", strconv.Itoa(port),
		"--token="+token,
		"--data-dir="+opts.DataDir,
		"--parent-pid", strconv.Itoa(os.Getpid()),
		"--log-level", opts.Level,
	)
}

// resolveExecutable 解析引擎启动方式：
// 1) DOCMIND_SIDECAR 显式指定；2) 打包好的 sidecar exe；3) 开发回退 python -m docmind。
func resolveExecutable(o Options) (execSpec, error) {
	if p := strings.TrimSpace(os.Getenv("DOCMIND_SIDECAR")); p != "" {
		return execSpec{name: p, dir: o.RepoRoot, kind: "exe"}, nil
	}

	var candidates []string
	if o.RepoRoot != "" {
		candidates = append(candidates, filepath.Join(o.RepoRoot, "build", "bin", "sidecar", "docmind-sidecar.exe"))
	}
	if exe, err := os.Executable(); err == nil {
		dir := filepath.Dir(exe)
		candidates = append(candidates,
			filepath.Join(dir, "sidecar", "docmind-sidecar.exe"),
			filepath.Join(dir, "docmind-sidecar.exe"),
		)
	}
	for _, c := range candidates {
		if security.Exists(c) {
			return execSpec{name: c, dir: o.RepoRoot, kind: "exe"}, nil
		}
	}

	if o.AllowPy {
		if os.Getenv("DOCMIND_STRICT_SIDECAR") == "1" {
			return execSpec{}, apperr.New(apperr.CodeSidecarDown,
				"未找到 docmind-sidecar.exe",
				apperr.Hint("运行 scripts/build-sidecar.ps1 打包引擎"))
		}
		py := o.PythonExe
		if py == "" {
			// P0-1 起引擎有第三方依赖（FastAPI）：优先用 uv venv 的解释器，
			// 其次才退回 PATH 里的 python（需要能 import fastapi，见 §6.6）。
			for _, candidate := range []string{
				filepath.Join(o.RepoRoot, "sidecar", ".venv", "Scripts", "python.exe"),
				filepath.Join(o.RepoRoot, "sidecar", ".venv", "bin", "python"),
			} {
				if security.Exists(candidate) {
					py = candidate
					break
				}
			}
		}
		if py == "" {
			py = "python"
		}
		if _, err := exec.LookPath(py); err != nil {
			return execSpec{}, apperr.New(apperr.CodeSidecarDown,
				"未找到 Python 运行时",
				apperr.Hint("在 sidecar/ 下执行 uv sync，或设置 DOCMIND_PYTHON 指向解释器"))
		}
		sidecarDir := filepath.Join(o.RepoRoot, "sidecar")
		return execSpec{
			name: py,
			// -X utf8 保证中文路径与输出在 Windows 上不乱码
			args: []string{"-X", "utf8", "-m", "docmind"},
			dir:  sidecarDir,
			env:  []string{"PYTHONPATH=" + filepath.Join(sidecarDir, "src")},
			kind: "python",
		}, nil
	}

	return execSpec{}, apperr.New(apperr.CodeSidecarDown,
		"未找到引擎可执行文件",
		apperr.Hint("把 docmind-sidecar.exe 放到 <程序目录>\\sidecar\\ 下"))
}

// buildEnv 使用环境变量白名单，且不继承任何密钥（AGENTS.md §6.4）。
func buildEnv(o Options, spec execSpec) []string {
	keep := map[string]bool{
		"PATH": true, "SYSTEMROOT": true, "WINDIR": true, "TEMP": true, "TMP": true,
		"LOCALAPPDATA": true, "APPDATA": true, "USERPROFILE": true, "COMSPEC": true,
		"NUMBER_OF_PROCESSORS": true, "PROCESSOR_ARCHITECTURE": true, "SYSTEMDRIVE": true,
		// P1-2：嵌入模型经 HuggingFace 下载，国内用户常用 HF_ENDPOINT 指向镜像；
		// DOCMIND_MODELS_DIR 允许开发/冒烟把模型缓存指向仓库 .cache（避免重复下载）
		"HF_ENDPOINT":        true,
		"DOCMIND_MODELS_DIR": true,
	}
	env := make([]string, 0, 32)
	for _, kv := range os.Environ() {
		i := strings.IndexByte(kv, '=')
		if i <= 0 {
			continue
		}
		if keep[strings.ToUpper(kv[:i])] {
			env = append(env, kv)
		}
	}
	env = append(env,
		"PYTHONUNBUFFERED=1",
		"PYTHONIOENCODING=utf-8",
		"PYTHONDONTWRITEBYTECODE=1",
		"HF_HOME="+filepath.Join(o.DataDir, "models", "hf"),
		// HF 的 xet 传输后端有自己的缓存目录，不受 HF_HOME 约束；
		// 显式收进 <data>，避免模型下载污染 %USERPROFILE%\.cache（§7.1）。
		"HF_XET_CACHE="+filepath.Join(o.DataDir, "models", "hf", "xet"),
		"XDG_CACHE_HOME="+filepath.Join(o.DataDir, "cache"),
		"DOCMIND_HOME="+o.DataDir,
		"OMP_NUM_THREADS=2",
		"TOKENIZERS_PARALLELISM=false",
	)
	if o.WhisperModel != "" {
		env = append(env, "DOCMIND_WHISPER_MODEL="+o.WhisperModel)
	}
	env = append(env, spec.env...)
	return env
}

func freePort() (int, error) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	defer func() { _ = l.Close() }()
	addr, ok := l.Addr().(*net.TCPAddr)
	if !ok {
		return 0, fmt.Errorf("非 TCP 地址")
	}
	return addr.Port, nil
}

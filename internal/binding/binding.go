// Package binding 是 P1 暴露给前端的唯一出口（AGENTS.md §11-A）。
// 规则：方法必须在 100ms 内返回；长任务一律返回 id 并用事件推进（§8.1-9）。
package binding

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"

	wailsrt "github.com/wailsapp/wails/v2/pkg/runtime"

	"docmind/internal/apperr"
	"docmind/internal/config"
	"docmind/internal/event"
	"docmind/internal/id"
	"docmind/internal/model"
	"docmind/internal/security"
	"docmind/internal/sidecar"
	"docmind/internal/store"
)

// Deps 是绑定的依赖集合，由 app 层装配。
type Deps struct {
	Version    string
	DataDir    string
	ConfigPath string
	Config     *config.Config
	Roots      *store.Roots
	Sup        *sidecar.Supervisor
	Emit       event.Emitter
	Logger     *slog.Logger
	// Keys 是凭据管理器封装；nil 时用真实 Windows 凭据管理器（测试注入内存替身）。
	Keys security.Keyring
}

// Binding 是前端可调用的方法集合。
type Binding struct {
	mu   sync.Mutex
	ctx  context.Context
	deps Deps
	asks map[string]context.CancelFunc
}

// New 构造绑定。
func New(d Deps) *Binding {
	return &Binding{deps: d, asks: map[string]context.CancelFunc{}}
}

// SetContext 由 app 在 OnStartup 时注入 Wails 上下文。
func (b *Binding) SetContext(ctx context.Context) {
	b.mu.Lock()
	b.ctx = ctx
	b.mu.Unlock()
}

func (b *Binding) wailsCtx() context.Context {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.ctx
}

func (b *Binding) emit(name string, payload any) {
	if b.deps.Emit != nil {
		b.deps.Emit(name, payload)
	}
}

// AppInfo 是启动信息。
type AppInfo struct {
	Version        string         `json:"version"`
	DataDir        string         `json:"data_dir"`
	OS             string         `json:"os"`
	Implementation string         `json:"implementation"`
	Sidecar        sidecar.Status `json:"sidecar"`
}

// GetAppInfo 返回应用与引擎状态。
func (b *Binding) GetAppInfo() (AppInfo, error) {
	return AppInfo{
		Version:        b.deps.Version,
		DataDir:        b.deps.DataDir,
		OS:             runtime.GOOS,
		Implementation: "m0",
		Sidecar:        b.deps.Sup.Status(),
	}, nil
}

// Diagnostics 返回可复制的诊断信息（引擎 stderr 尾部 + 关键路径）。
type Diagnostics struct {
	SidecarStatus sidecar.Status `json:"sidecar_status"`
	StderrTail    string         `json:"stderr_tail"`
	DataDir       string         `json:"data_dir"`
	LogDir        string         `json:"log_dir"`
}

// GetDiagnostics 供「打开日志 / 复制诊断」使用。
func (b *Binding) GetDiagnostics() (Diagnostics, error) {
	return Diagnostics{
		SidecarStatus: b.deps.Sup.Status(),
		StderrTail:    b.deps.Sup.Stderr(60),
		DataDir:       b.deps.DataDir,
		LogDir:        filepath.Join(b.deps.DataDir, "logs"),
	}, nil
}

// PickFiles 打开多选文件对话框。
func (b *Binding) PickFiles() ([]string, error) {
	ctx := b.wailsCtx()
	if ctx == nil {
		return nil, apperr.New(apperr.CodeInternal, "窗口尚未就绪")
	}
	paths, err := wailsrt.OpenMultipleFilesDialog(ctx, wailsrt.OpenDialogOptions{
		Title: "选择要纳入知识库的文件",
	})
	if err != nil {
		return nil, apperr.Wrap(err, apperr.CodeInternal, "打开文件对话框失败")
	}
	return paths, nil
}

// PickFolder 打开选择文件夹对话框。
func (b *Binding) PickFolder() (string, error) {
	ctx := b.wailsCtx()
	if ctx == nil {
		return "", apperr.New(apperr.CodeInternal, "窗口尚未就绪")
	}
	path, err := wailsrt.OpenDirectoryDialog(ctx, wailsrt.OpenDialogOptions{
		Title: "选择要纳入知识库的文件夹",
	})
	if err != nil {
		return "", apperr.Wrap(err, apperr.CodeInternal, "打开文件夹对话框失败")
	}
	return path, nil
}

// ListRoots 返回已授权根。
func (b *Binding) ListRoots() ([]model.Root, error) {
	return b.deps.Roots.List(), nil
}

// AddRoots 追加授权根目录。
func (b *Binding) AddRoots(paths []string) ([]model.Root, error) {
	if len(paths) == 0 {
		return b.deps.Roots.List(), nil
	}
	roots, err := b.deps.Roots.Add(paths)
	if err != nil {
		return nil, apperr.Wrap(err, apperr.CodeInputInvalid, "无法添加该路径",
			apperr.Hint("确认路径存在且可读"))
	}
	b.deps.Logger.Info("已添加授权根", "count", len(paths))
	return roots, nil
}

// RemoveRoot 移除授权根（只删索引，永不触碰用户文件）。
func (b *Binding) RemoveRoot(rootID string) error {
	if _, ok := b.deps.Roots.Get(rootID); !ok {
		return apperr.New(apperr.CodeNotFound, "该根目录不存在")
	}
	if err := b.deps.Roots.Remove(rootID); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "移除根目录失败")
	}
	return nil
}

// StartIndex 创建索引任务，立即返回 job_id。
func (b *Binding) StartIndex(rootIDs []string) (string, error) {
	cli := b.deps.Sup.Client()
	if cli == nil {
		return "", apperr.New(apperr.CodeSidecarDown, "引擎未就绪",
			apperr.Retry(), apperr.Hint("请稍候，或点「重启引擎」"))
	}

	var roots []model.Root
	if len(rootIDs) == 0 {
		roots = b.deps.Roots.List()
	} else {
		for _, rid := range rootIDs {
			r, ok := b.deps.Roots.Get(rid)
			if !ok {
				return "", apperr.New(apperr.CodeNotFound, "根目录不存在")
			}
			roots = append(roots, r)
		}
	}
	if len(roots) == 0 {
		return "", apperr.New(apperr.CodeInputInvalid, "还没有选择任何文件或文件夹",
			apperr.Hint("先点「添加文件夹」"))
	}

	trace := id.New()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	rag := b.deps.Config.RAG
	jobID, err := cli.StartIndex(ctx, trace, roots, model.IndexOptions{
		ChunkSize:    rag.ChunkSize,
		ChunkOverlap: rag.ChunkOverlap,
	})
	cancel()
	if err != nil {
		return "", err
	}

	go b.pollJob(jobID, trace, roots)
	return jobID, nil
}

func (b *Binding) pollJob(jobID, trace string, roots []model.Root) {
	cli := b.deps.Sup.Client()
	if cli == nil {
		b.emit(event.JobError, map[string]any{
			"job_id": jobID,
			"error":  apperr.New(apperr.CodeSidecarDown, "引擎已停止"),
		})
		return
	}

	ticker := time.NewTicker(250 * time.Millisecond)
	defer ticker.Stop()
	deadline := time.After(10 * time.Minute)

	for {
		select {
		case <-deadline:
			b.emit(event.JobError, map[string]any{
				"job_id": jobID,
				"error":  apperr.New(apperr.CodeLLMTimeout, "索引超时"),
			})
			return
		case <-ticker.C:
		}

		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		job, err := cli.Job(ctx, trace, jobID)
		cancel()
		if err != nil {
			b.emit(event.JobError, map[string]any{"job_id": jobID, "error": apperr.From(err)})
			return
		}

		b.emit(event.JobProgress, map[string]any{
			"job_id": job.ID,
			"stage":  job.Stage,
			"done":   job.Done,
			"total":  job.Total,
			"file":   job.File,
		})

		switch job.State {
		case "done":
			for _, r := range roots {
				_ = b.deps.Roots.SetIndexed(r.ID, job.Indexed)
			}
			b.emit(event.JobDone, map[string]any{
				"job_id":  job.ID,
				"indexed": job.Indexed,
				"skipped": job.Skipped,
				"failed":  job.Failed,
				"reasons": job.Reasons,
			})
			return
		case "failed", "cancelled":
			b.emit(event.JobError, map[string]any{
				"job_id": job.ID,
				"error":  apperr.New(apperr.CodeIngestParseFailed, job.Error),
			})
			return
		}
	}
}

// Ask 发起流式问答，立即返回 message_id；内容通过 chat:* 事件推送。
// 参数用基础类型而非 struct：Wails 依据 Go 字段名生成 TS 类型，会破坏 snake_case 约定。
func (b *Binding) Ask(question string, rootIDs []string, topK int) (string, error) {
	question = strings.TrimSpace(question)
	if question == "" {
		return "", apperr.New(apperr.CodeInputInvalid, "问题不能为空")
	}
	cli := b.deps.Sup.Client()
	if cli == nil {
		return "", apperr.New(apperr.CodeSidecarDown, "引擎未就绪", apperr.Retry())
	}

	if len(rootIDs) == 0 {
		for _, r := range b.deps.Roots.List() {
			rootIDs = append(rootIDs, r.ID)
		}
	}

	msgID := id.New()
	trace := id.New()
	ctx, cancel := context.WithCancel(context.Background())

	b.mu.Lock()
	b.asks[msgID] = cancel
	b.mu.Unlock()

	go func() {
		defer func() {
			cancel()
			b.mu.Lock()
			delete(b.asks, msgID)
			b.mu.Unlock()
		}()

		seq := 0
		err := cli.Query(ctx, trace, model.QueryRequest{
			TraceID:  trace,
			RootIDs:  rootIDs,
			Question: question,
			TopK:     topK,
			LLM:      b.llmConfig(),
			RAG:      b.ragOptions(),
		}, b.llmAPIKey(), func(ev model.QueryEvent) error {
			switch ev.Type {
			case "delta":
				b.emit(event.ChatDelta, map[string]any{
					"message_id": msgID,
					"seq":        seq,
					"text":       ev.Text,
				})
				seq++
			case "citations":
				b.emit(event.ChatCitations, map[string]any{
					"message_id": msgID,
					"citations":  ev.Citations,
				})
			case "done":
				b.emit(event.ChatDone, map[string]any{
					"message_id":    msgID,
					"finish_reason": ev.FinishReason,
					"no_hit":        ev.NoHit,
					"m0":            ev.M0,
				})
			case "error":
				// P2 流式失败（不重试，§5.4）：转发 chat:error，前端提供"重试"按钮
				payload := map[string]any{
					"message_id": msgID,
					"error":      apperr.FromErrorEvent(ev.Error),
				}
				b.emit(event.ChatError, payload)
			}
			return nil
		})

		if err != nil {
			b.emit(event.ChatError, map[string]any{
				"message_id": msgID,
				"error":      apperr.From(err),
			})
		}
	}()

	return msgID, nil
}

// llmAPIKey 返回当前可用的 LLM 密钥（P1-4：唯一来源是 Windows 凭据管理器）。
//
// 密钥只在 P1 内存中短暂存在，经 X-LLM-Key 头传给 P2；永不落 config.yaml、
// 永不进日志/崩溃报告（AGENTS.md §8.2-10）。读取失败按"未配置"处理并记日志。
func (b *Binding) llmAPIKey() string {
	provider := b.deps.Config.LLM.Provider
	if strings.TrimSpace(provider) == "" {
		provider = "openai_compatible"
	}
	key, err := b.keys().GetKey(provider)
	if err != nil {
		if !errors.Is(err, security.ErrKeyNotFound) && b.deps.Logger != nil {
			// 只记事件不记内容：Key 本体绝不进日志（§8.2-10）
			b.deps.Logger.Warn("读取凭据失败", "provider", provider, "err", err.Error())
		}
		return ""
	}
	return key
}

// keys 返回凭据管理器（Deps 未注入时用真实 Windows 凭据管理器）。
func (b *Binding) keys() security.Keyring {
	if b.deps.Keys != nil {
		return b.deps.Keys
	}
	return security.NewWindowsKeyring()
}

// providerOrDefault 归一化 provider 名（§11-D 默认 openai_compatible）。
func providerOrDefault(provider string) string {
	if strings.TrimSpace(provider) == "" {
		return "openai_compatible"
	}
	return strings.TrimSpace(provider)
}

// ragOptions 把 config.yaml 的 rag 段随请求下发给 P2（§11-D：字段即契约）。
func (b *Binding) ragOptions() *model.RAGOptions {
	rag := b.deps.Config.RAG
	return &model.RAGOptions{
		MinScore:         rag.MinScore,
		MaxContextTokens: rag.MaxContextTokens,
	}
}

// llmConfig 组装随请求传给 P2 的 LLM 参数；只有已配置密钥才启用
// （未配置时 P2 走本地摘要回退，并在 done.m0 里标注）。
func (b *Binding) llmConfig() *model.LLMConfig {
	if b.llmAPIKey() == "" {
		return nil
	}
	cfg := b.deps.Config.LLM
	if cfg.BaseURL == "" || cfg.Model == "" {
		return nil
	}
	return &model.LLMConfig{
		BaseURL:        cfg.BaseURL,
		Model:          cfg.Model,
		Temperature:    cfg.Temperature,
		MaxTokens:      cfg.MaxTokens,
		TimeoutSeconds: cfg.TimeoutSeconds,
	}
}

// CancelAsk 取消进行中的提问。
func (b *Binding) CancelAsk(messageID string) error {
	b.mu.Lock()
	cancel, ok := b.asks[messageID]
	b.mu.Unlock()
	if !ok {
		return apperr.New(apperr.CodeNotFound, "该回答已结束")
	}
	cancel()
	return nil
}

// Settings 是设置的对外形状（永不包含密钥）。
type Settings struct {
	LLM       config.LLM     `json:"llm"`
	RAG       config.RAG     `json:"rag"`
	UI        config.UI      `json:"ui"`
	Privacy   config.Privacy `json:"privacy"`
	HasAPIKey bool           `json:"has_api_key"`
}

// GetSettings 读取设置（永不返回 Key 本体，只返回 has_api_key）。
func (b *Binding) GetSettings() (Settings, error) {
	c := b.deps.Config
	hasKey, err := b.HasAPIKey(c.LLM.Provider)
	if err != nil {
		// 凭据读取失败不阻塞设置读取：按未配置返回并记日志（§10-7 不沉默）
		if b.deps.Logger != nil {
			b.deps.Logger.Warn("读取凭据失败，has_api_key 按未配置返回", "err", err.Error())
		}
		hasKey = false
	}
	return Settings{LLM: c.LLM, RAG: c.RAG, UI: c.UI, Privacy: c.Privacy, HasAPIKey: hasKey}, nil
}

// SaveSettings 写入设置。
func (b *Binding) SaveSettings(s Settings) error {
	b.deps.Config.LLM = s.LLM
	b.deps.Config.RAG = s.RAG
	b.deps.Config.UI = s.UI
	b.deps.Config.Privacy = s.Privacy
	if err := b.deps.Config.Save(b.deps.ConfigPath); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "保存设置失败")
	}
	return nil
}

// SetAPIKey 把密钥写入 Windows 凭据管理器（P1-4）。
// 传空 key 表示删除该 provider 的密钥（幂等）；其他错误返回 E_INTERNAL。
func (b *Binding) SetAPIKey(provider, key string) error {
	provider = providerOrDefault(provider)
	key = strings.TrimSpace(key)
	if key == "" {
		// 语义：清空 = 删除凭据（幂等，不存在也成功）
		if err := b.keys().DeleteKey(provider); err != nil {
			return apperr.Wrap(err, apperr.CodeInternal, "删除凭据失败")
		}
		if b.deps.Logger != nil {
			b.deps.Logger.Info("已删除凭据", "provider", provider)
		}
		return nil
	}
	if err := b.keys().SetKey(provider, key); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "保存凭据失败",
			apperr.Hint("凭据管理器可能被组策略禁用"))
	}
	if b.deps.Logger != nil {
		b.deps.Logger.Info("已保存凭据", "provider", provider) // 只记事件，Key 永不进日志
	}
	return nil
}

// HasAPIKey 是否已配置密钥（凭据管理器中有非空值）。
func (b *Binding) HasAPIKey(provider string) (bool, error) {
	provider = providerOrDefault(provider)
	key, err := b.keys().GetKey(provider)
	if errors.Is(err, security.ErrKeyNotFound) {
		return false, nil
	}
	if err != nil {
		return false, apperr.Wrap(err, apperr.CodeInternal, "读取凭据失败")
	}
	return strings.TrimSpace(key) != "", nil
}

// TestResult 是 TestLLM 的返回（§11-A 签名固定）。
type TestResult struct {
	OK        bool   `json:"ok"`
	LatencyMS int64  `json:"latency_ms"`
	Message   string `json:"message,omitempty"`
}

// TestLLM 对配置的 OpenAI 兼容端点做连通性测试（GET {base_url}/models）。
// Key 取凭据管理器；未配置 Key/地址 → 对应错误引导打开设置。
func (b *Binding) TestLLM(provider string) (TestResult, error) {
	cfg := b.deps.Config.LLM
	if strings.TrimSpace(cfg.BaseURL) == "" || strings.TrimSpace(cfg.Model) == "" {
		return TestResult{}, apperr.New(apperr.CodeInputInvalid, "尚未配置 LLM 地址或模型",
			apperr.Hint("请打开设置填写 LLM 地址与模型"))
	}
	key, err := b.keys().GetKey(providerOrDefault(provider))
	if errors.Is(err, security.ErrKeyNotFound) || (err == nil && strings.TrimSpace(key) == "") {
		return TestResult{}, apperr.New(apperr.CodeLLMUnauthorized, "尚未配置 API Key",
			apperr.Hint("请打开设置填写 API Key"))
	}
	if err != nil {
		return TestResult{}, apperr.Wrap(err, apperr.CodeInternal, "读取凭据失败")
	}

	url := strings.TrimRight(cfg.BaseURL, "/") + "/models"
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	req, reqErr := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if reqErr != nil {
		return TestResult{}, apperr.Wrap(reqErr, apperr.CodeInputInvalid, "LLM 地址无效")
	}
	req.Header.Set("Authorization", "Bearer "+key)

	start := time.Now()
	resp, httpErr := http.DefaultClient.Do(req)
	latency := time.Since(start).Milliseconds()
	if httpErr != nil {
		if ctx.Err() != nil {
			return TestResult{}, apperr.New(apperr.CodeLLMTimeout, "LLM 连接超时", apperr.Retry())
		}
		return TestResult{}, apperr.New(apperr.CodeLLMUpstream, "LLM 不可达", apperr.Retry(),
			apperr.Hint("检查网络或 LLM 地址"))
	}
	defer func() { _ = resp.Body.Close() }()

	switch {
	case resp.StatusCode >= 200 && resp.StatusCode < 300:
		return TestResult{OK: true, LatencyMS: latency, Message: "连接成功"}, nil
	case resp.StatusCode == 401 || resp.StatusCode == 403:
		return TestResult{}, apperr.New(apperr.CodeLLMUnauthorized, "API Key 无效或已过期",
			apperr.Hint("请打开设置重新填写 API Key"))
	case resp.StatusCode == 429:
		return TestResult{}, apperr.New(apperr.CodeLLMRateLimit, "LLM 供应商限流", apperr.Retry())
	default:
		return TestResult{}, apperr.New(apperr.CodeLLMUpstream,
			fmt.Sprintf("LLM 返回 HTTP %d", resp.StatusCode), apperr.Retry())
	}
}

// RestartSidecar 供「重启引擎」按钮使用。
func (b *Binding) RestartSidecar() error {
	ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
	defer cancel()
	if err := b.deps.Sup.Restart(ctx); err != nil {
		return apperr.From(err)
	}
	return nil
}

// RevealInExplorer 在资源管理器中定位文件（校验必须落在已授权根内）。
func (b *Binding) RevealInExplorer(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	cmd := exec.Command("explorer.exe", "/select,"+abs)
	if err := cmd.Start(); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "无法打开资源管理器")
	}
	go func() { _ = cmd.Wait() }()
	return nil
}

// OpenFile 用系统默认程序打开文件。
func (b *Binding) OpenFile(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	cmd := exec.Command("rundll32.exe", "url.dll,FileProtocolHandler", abs)
	if err := cmd.Start(); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "无法打开文件")
	}
	go func() { _ = cmd.Wait() }()
	return nil
}

func (b *Binding) resolvePath(path string) (string, error) {
	if strings.TrimSpace(path) == "" {
		return "", apperr.New(apperr.CodeInputInvalid, "路径为空")
	}
	target := path
	if !filepath.IsAbs(target) {
		roots := b.deps.Roots.List()
		if len(roots) == 0 {
			return "", apperr.New(apperr.CodeInputInvalid, "尚未授权任何目录")
		}
		target = filepath.Join(roots[0].Path, filepath.FromSlash(path))
	}
	abs, err := security.Abs(target)
	if err != nil {
		return "", apperr.Wrap(err, apperr.CodeInputInvalid, "路径非法")
	}
	ok, err := security.Within(b.deps.Roots.Paths(), abs)
	if err != nil {
		return "", apperr.Wrap(err, apperr.CodeInputInvalid, "路径校验失败")
	}
	if !ok {
		return "", apperr.New(apperr.CodeInputInvalid, "该路径不在已授权的根目录内",
			apperr.Hint("重新添加该文件夹后再试"))
	}
	return abs, nil
}

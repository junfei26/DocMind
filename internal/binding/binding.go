// Package binding 是 P1 暴露给前端的唯一出口（AGENTS.md §11-A）。
// 规则：方法必须在 100ms 内返回；长任务一律返回 id 并用事件推进（§8.1-9）。
package binding

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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
	Sessions   *store.Sessions
	Sup        *sidecar.Supervisor
	Emit       event.Emitter
	Logger     *slog.Logger
	// Keys 是凭据管理器封装；nil 时用真实 Windows 凭据管理器（测试注入内存替身）。
	Keys security.Keyring
}

// askHandle 记录一次进行中的回答：取消函数 + 所属会话（删除会话时取消用）。
type askHandle struct {
	cancel    context.CancelFunc
	sessionID string
}

// Binding 是前端可调用的方法集合。
type Binding struct {
	mu   sync.Mutex
	ctx  context.Context
	deps Deps
	asks map[string]*askHandle
}

// New 构造绑定。
func New(d Deps) *Binding {
	return &Binding{deps: d, asks: map[string]*askHandle{}}
}

// sessions 返回会话仓储（nil 时不可用，Ask 会报错引导）。
func (b *Binding) sessions() *store.Sessions {
	if b.deps.Sessions == nil {
		return nil
	}
	return b.deps.Sessions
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

// CreateSession 新建空会话（P2-1b；§11-A）。
func (b *Binding) CreateSession() (model.Session, error) {
	sess := b.sessions()
	if sess == nil {
		return model.Session{}, apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	session, err := sess.CreateSession()
	if err != nil {
		return model.Session{}, apperr.From(err)
	}
	return session, nil
}

// ListSessions 返回会话列表（updated_at desc，§11-A）。
func (b *Binding) ListSessions(limit int) ([]model.Session, error) {
	sess := b.sessions()
	if sess == nil {
		return []model.Session{}, apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	list, err := sess.ListSessions(limit)
	if err != nil {
		return nil, apperr.From(err)
	}
	return list, nil
}

// RenameSession 重命名会话（空 → E_INPUT_INVALID；超长截断，工作单 §3.2-6）。
func (b *Binding) RenameSession(sessionID, title string) error {
	sess := b.sessions()
	if sess == nil {
		return apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	if err := sess.RenameSession(sessionID, title); err != nil {
		if errors.Is(err, store.ErrSessionNotFound) {
			return apperr.New(apperr.CodeNotFound, "会话不存在")
		}
		if errors.Is(err, store.ErrEmptyTitle) {
			return apperr.New(apperr.CodeInputInvalid, "标题不能为空")
		}
		return apperr.From(err)
	}
	return nil
}

// DeleteSession 删除会话（级联删消息；先取消该会话进行中的回答，工作单 §3.2-4）。
func (b *Binding) DeleteSession(sessionID string) error {
	b.mu.Lock()
	for _, handle := range b.asks {
		if handle.sessionID == sessionID {
			handle.cancel()
		}
	}
	b.mu.Unlock()

	sess := b.sessions()
	if sess == nil {
		return apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	if err := sess.DeleteSession(sessionID); err != nil {
		if errors.Is(err, store.ErrSessionNotFound) {
			return apperr.New(apperr.CodeNotFound, "会话不存在")
		}
		return apperr.From(err)
	}
	return nil
}

// ListMessages 返回某会话最近 N 条消息（升序；§11-A）。
func (b *Binding) ListMessages(sessionID string, limit int) ([]model.Message, error) {
	sess := b.sessions()
	if sess == nil {
		return []model.Message{}, apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	list, err := sess.ListMessages(sessionID, limit)
	if err != nil {
		if errors.Is(err, store.ErrSessionNotFound) {
			return []model.Message{}, apperr.New(apperr.CodeNotFound, "会话不存在")
		}
		return nil, apperr.From(err)
	}
	return list, nil
}

// AppInfo 是启动信息.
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
	ingest := b.deps.Config.Ingest
	jobID, err := cli.StartIndex(ctx, trace, roots, model.IndexOptions{
		ChunkSize:       rag.ChunkSize,
		ChunkOverlap:    rag.ChunkOverlap,
		MaxFileMB:       ingest.MaxFileMB,
		AudioMaxMinutes: ingest.AudioMaxMinutes,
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

		// 取消是协作式的：sidecar 先置 state=cancelled，扫描线程退出后才把 stage
		// 收尾为 done。等 stage 收尾再发最终事件，避免 indexed 少算最后一个文件。
		if job.State == "cancelled" && job.Stage != "done" {
			continue
		}

		switch job.State {
		case "done", "cancelled":
			// P2-2：cancelled 也是正常收尾（已索引内容保留），不再是错误
			for _, r := range roots {
				_ = b.deps.Roots.SetIndexed(r.ID, job.Indexed)
			}
			b.emit(event.JobDone, map[string]any{
				"job_id":    job.ID,
				"indexed":   job.Indexed,
				"unchanged": job.Unchanged,
				"skipped":   job.Skipped,
				"failed":    job.Failed,
				"cancelled": job.Cancelled,
				"reasons":   job.Reasons,
			})
			return
		case "failed":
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
func (b *Binding) Ask(question string, rootIDs []string, topK int, sessionID string) (string, error) {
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

	// 会话归属校验（P2-1b）：前端负责先 CreateSession
	sess := b.sessions()
	if sess == nil {
		return "", apperr.New(apperr.CodeInternal, "会话存储不可用")
	}
	if _, serr := sess.GetSession(sessionID); serr != nil {
		if errors.Is(serr, store.ErrSessionNotFound) {
			return "", apperr.New(apperr.CodeNotFound, "会话不存在")
		}
		return "", apperr.From(serr)
	}

	// user 消息先落库（§3.2-3）；自动标题在 AppendMessage 内处理
	trace := id.New()
	if uerr := sess.AppendMessage(model.Message{
		ID:        id.New(),
		SessionID: sessionID,
		Role:      "user",
		Content:   question,
		TraceID:   trace,
	}); uerr != nil {
		if errors.Is(uerr, store.ErrSessionNotFound) {
			return "", apperr.New(apperr.CodeNotFound, "会话不存在")
		}
		return "", apperr.From(uerr)
	}

	// 返回值固定为 assistant 消息 id（工作单 §0.1）
	msgID := id.New()
	ctx, cancel := context.WithCancel(context.Background())

	b.mu.Lock()
	b.asks[msgID] = &askHandle{cancel: cancel, sessionID: sessionID}
	b.mu.Unlock()

	go func() {
		defer func() {
			cancel()
			b.mu.Lock()
			delete(b.asks, msgID)
			b.mu.Unlock()
		}()

		seq := 0
		noHitFlag := false
		var full strings.Builder
		var finalCitations []model.Citation
		finish := ""
		appendAssistant := func(reason string) {
			if sess == nil {
				return
			}
			aerr := sess.AppendMessage(model.Message{
				ID:           msgID,
				SessionID:    sessionID,
				Role:         "assistant",
				Content:      full.String(),
				Citations:    finalCitations,
				NoHit:        noHitFlag,
				FinishReason: reason,
				TraceID:      trace,
			})
			if aerr != nil && b.deps.Logger != nil {
				// 会话可能在流式期间被删除：落库失败只记日志，不发错误事件
				b.deps.Logger.Warn("assistant 消息落库失败",
					"message_id", msgID, "err", aerr.Error())
			}
		}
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
				full.WriteString(ev.Text)
			case "citations":
				finalCitations = ev.Citations
				b.emit(event.ChatCitations, map[string]any{
					"message_id": msgID,
					"citations":  ev.Citations,
				})
			case "done":
				noHitFlag = ev.NoHit
				finish = "stop"
				b.emit(event.ChatDone, map[string]any{
					"message_id":    msgID,
					"finish_reason": ev.FinishReason,
					"no_hit":        ev.NoHit,
					"m0":            ev.M0,
				})
			case "error":
				// P2 流式失败（不重试，§5.4）：转发 chat:error；有部分文本则落库 error
				if full.Len() > 0 {
					finish = "error"
				}
				payload := map[string]any{
					"message_id": msgID,
					"error":      apperr.FromErrorEvent(ev.Error),
				}
				b.emit(event.ChatError, payload)
			}
			return nil
		})

		if err != nil {
			cancelledAsk := ctx.Err() != nil || apperr.Is(err, apperr.CodeJobCancelled)
			if cancelledAsk {
				// 用户取消：部分文本以 finish_reason=cancelled 落库（工作单 §1）
				finish = "cancelled"
				b.emit(event.ChatDone, map[string]any{
					"message_id":    msgID,
					"finish_reason": "cancelled",
					"no_hit":        noHitFlag,
				})
			} else {
				b.emit(event.ChatError, map[string]any{
					"message_id": msgID,
					"error":      apperr.From(err),
				})
			}
		}
		// 空内容的取消不落库（避免历史里出现空气泡）；正常完成（stop）即使是空回答也保留
		if finish != "" && (full.Len() > 0 || finish == "stop") {
			appendAssistant(finish)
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

// llmConfig 组装随请求传给 P2 的 LLM 参数；地址与模型配齐即启用（S-10）。
//
// Key 不作为启用条件：openai_compatible 无 Key 时由上游 401 → E_LLM_UNAUTHORIZED
// 引导用户去设置页（§1.3-5），ollama 本就不需要 Key。llm 为 nil（未配置地址）时
// P2 走本地摘要回退并在 done.m0 里标注。
func (b *Binding) llmConfig() *model.LLMConfig {
	cfg := b.deps.Config.LLM
	if strings.TrimSpace(cfg.BaseURL) == "" || strings.TrimSpace(cfg.Model) == "" {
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
	handle, ok := b.asks[messageID]
	b.mu.Unlock()
	if !ok {
		return apperr.New(apperr.CodeNotFound, "该回答已结束")
	}
	handle.cancel()
	return nil
}

// Settings 是设置的对外形状（永不包含密钥）。
type Settings struct {
	LLM       config.LLM     `json:"llm"`
	RAG       config.RAG     `json:"rag"`
	Audio     config.Audio   `json:"audio"`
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
	return Settings{
		LLM: c.LLM, RAG: c.RAG, Audio: c.Audio, UI: c.UI, Privacy: c.Privacy, HasAPIKey: hasKey,
	}, nil
}

// SaveSettings 写入设置。
func (b *Binding) SaveSettings(s Settings) error {
	model := strings.ToLower(strings.TrimSpace(s.Audio.Model))
	if model == "" {
		model = "base"
	}
	switch model {
	case "tiny", "base", "small":
	default:
		return apperr.New(apperr.CodeInputInvalid, "未知的音频模型档位",
			apperr.Hint("可选档位：tiny / base / small"))
	}
	s.Audio.Model = model
	oldModel := b.deps.Config.Audio.Model

	b.deps.Config.LLM = s.LLM
	b.deps.Config.RAG = s.RAG
	b.deps.Config.Audio = s.Audio
	b.deps.Config.UI = s.UI
	b.deps.Config.Privacy = s.Privacy
	if err := b.deps.Config.Save(b.deps.ConfigPath); err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "保存设置失败")
	}
	// 档位变更需要新进程读取 DOCMIND_WHISPER_MODEL；异步重启，不阻塞设置页。
	if oldModel != model && b.deps.Sup != nil {
		go func() {
			ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
			defer cancel()
			if err := b.deps.Sup.Restart(ctx); err != nil && b.deps.Logger != nil {
				b.deps.Logger.Warn("切换音频模型后重启引擎失败", "err", err.Error())
			}
		}()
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
	provider = providerOrDefault(provider)
	key, keyErr := b.keys().GetKey(provider)
	if keyErr != nil && !errors.Is(keyErr, security.ErrKeyNotFound) {
		// 凭据读取失败 ≠ 未配置：误导用户重填 Key 解决不了组策略问题（工作单 P2-1 §5-A）
		return TestResult{}, apperr.New(apperr.CodeInternal, "读取凭据管理器失败",
			apperr.Hint("凭据管理器可能被组策略禁用"))
	}
	key = strings.TrimSpace(key)
	// S-10：ollama 无需 Key；openai_compatible 无 Key 仍引导去设置页（§1.3-5）
	if key == "" && provider != "ollama" {
		return TestResult{}, apperr.New(apperr.CodeLLMUnauthorized, "尚未配置 API Key",
			apperr.Hint("请打开设置填写 API Key"))
	}

	start := time.Now()
	base := strings.TrimRight(strings.TrimSpace(cfg.BaseURL), "/")

	first := b.llmProbe(http.MethodGet, base+"/models", key, nil)
	if first.err != nil {
		return TestResult{}, first.err
	}
	latency := time.Since(start).Milliseconds()
	switch {
	case first.statusCode >= 200 && first.statusCode < 300:
		return TestResult{OK: true, LatencyMS: latency, Message: "连接成功"}, nil
	case first.statusCode == http.StatusUnauthorized || first.statusCode == http.StatusForbidden:
		return TestResult{}, apperr.New(apperr.CodeLLMUnauthorized, "API Key 无效或已过期",
			apperr.Hint("请打开设置重新填写 API Key"))
	case first.statusCode == http.StatusTooManyRequests:
		return TestResult{}, apperr.New(apperr.CodeLLMRateLimit, "LLM 供应商限流", apperr.Retry())
	case first.statusCode == http.StatusNotFound,
		first.statusCode == http.StatusMethodNotAllowed,
		first.statusCode == http.StatusNotImplemented:
		// /models 不被支持（如 Ollama 部分版本、网关）→ 回退真实对话端点（工作单 P2-1 §5-B）
		return b.testLLMViaChatCompletion(start, base, cfg.Model, key)
	default:
		return TestResult{}, apperr.New(apperr.CodeLLMUpstream,
			fmt.Sprintf("LLM 返回 HTTP %d", first.statusCode), apperr.Retry())
	}
}

// chatProbeRequest 是 /chat/completions 回退探测的最小请求体。
type chatProbeRequest struct {
	Model     string             `json:"model"`
	Messages  []chatProbeMessage `json:"messages"`
	MaxTokens int                `json:"max_tokens"`
	Stream    bool               `json:"stream"`
}

type chatProbeMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

// testLLMViaChatCompletion 用一次最小对话请求判定连通性（对无 /models 的端点）。
func (b *Binding) testLLMViaChatCompletion(start time.Time, base, model, key string) (TestResult, error) {
	payload, marshalErr := json.Marshal(chatProbeRequest{
		Model:     model,
		Messages:  []chatProbeMessage{{Role: "user", Content: "ping"}},
		MaxTokens: 1,
		Stream:    false,
	})
	if marshalErr != nil {
		return TestResult{}, apperr.Wrap(marshalErr, apperr.CodeInternal, "构造探测请求失败")
	}

	second := b.llmProbe(http.MethodPost, base+"/chat/completions", key, payload)
	if second.err != nil {
		return TestResult{}, second.err
	}
	latency := time.Since(start).Milliseconds()
	switch {
	case second.statusCode >= 200 && second.statusCode < 300:
		return TestResult{OK: true, LatencyMS: latency, Message: "连接成功（该端点不支持 /models）"}, nil
	case second.statusCode == http.StatusUnauthorized || second.statusCode == http.StatusForbidden:
		return TestResult{}, apperr.New(apperr.CodeLLMUnauthorized, "API Key 无效或已过期",
			apperr.Hint("请打开设置重新填写 API Key"))
	case second.statusCode == http.StatusTooManyRequests:
		return TestResult{}, apperr.New(apperr.CodeLLMRateLimit, "LLM 供应商限流", apperr.Retry())
	case second.statusCode == http.StatusNotFound:
		return TestResult{}, apperr.New(apperr.CodeLLMUpstream, "该地址不是 OpenAI 兼容端点",
			apperr.Hint("检查 Base URL 是否包含 /v1"))
	default:
		return TestResult{}, apperr.New(apperr.CodeLLMUpstream,
			fmt.Sprintf("LLM 返回 HTTP %d", second.statusCode), apperr.Retry())
	}
}

// llmProbeTimeout 是单次连通性探测的上限（§5.3：出站调用必须显式超时）。
const llmProbeTimeout = 10 * time.Second

// llmProbeResult 是一次探测请求的原始结果（status-only，不读 body）。
type llmProbeResult struct {
	statusCode int
	err        error
}

// llmProbe 发送带 Authorization 的探测请求；网络/超时错误在此统一映射，
// HTTP 状态码交由调用方判定（/models 与 /chat/completions 的语义不同）。
func (b *Binding) llmProbe(method, url, key string, payload []byte) llmProbeResult {
	ctx, cancel := context.WithTimeout(context.Background(), llmProbeTimeout)
	defer cancel()

	var body io.Reader
	if payload != nil {
		body = bytes.NewReader(payload)
	}
	req, reqErr := http.NewRequestWithContext(ctx, method, url, body)
	if reqErr != nil {
		return llmProbeResult{err: apperr.Wrap(reqErr, apperr.CodeInputInvalid, "LLM 地址无效")}
	}
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}

	resp, httpErr := http.DefaultClient.Do(req)
	if httpErr != nil {
		if ctx.Err() != nil {
			return llmProbeResult{err: apperr.New(apperr.CodeLLMTimeout, "LLM 连接超时", apperr.Retry())}
		}
		return llmProbeResult{err: apperr.New(apperr.CodeLLMUpstream, "LLM 不可达", apperr.Retry(),
			apperr.Hint("检查网络或 LLM 地址"))}
	}
	defer func() { _ = resp.Body.Close() }()
	return llmProbeResult{statusCode: resp.StatusCode}
}

// CancelJob 取消进行中的索引任务（P2-2；§11-A 签名）。
// 已结束的任务幂等成功；未知任务透传 E_NOT_FOUND。
func (b *Binding) CancelJob(jobID string) error {
	cli := b.deps.Sup.Client()
	if cli == nil {
		return apperr.New(apperr.CodeSidecarDown, "引擎未就绪", apperr.Retry())
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if _, err := cli.CancelJob(ctx, id.New(), jobID); err != nil {
		return apperr.From(err)
	}
	return nil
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

// GetAudioModelStatus 查询 whisper 档位状态（S-11）；name 空 = 当前配置。
func (b *Binding) GetAudioModelStatus(name string) (model.AudioModelStatus, error) {
	if b.deps.Sup == nil || b.deps.Sup.Client() == nil {
		return model.AudioModelStatus{}, apperr.New(apperr.CodeSidecarDown, "引擎未就绪", apperr.Retry())
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	return b.deps.Sup.Client().AudioModelStatus(ctx, id.New(), name)
}

// DownloadAudioModel 启动 whisper 模型后台下载（S-11）；前端轮询 GetAudioModelStatus。
func (b *Binding) DownloadAudioModel(name string) (model.AudioModelStatus, error) {
	if b.deps.Sup == nil || b.deps.Sup.Client() == nil {
		return model.AudioModelStatus{}, apperr.New(apperr.CodeSidecarDown, "引擎未就绪", apperr.Retry())
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	return b.deps.Sup.Client().DownloadAudioModel(ctx, id.New(), name)
}

// RevealInExplorer 在资源管理器中定位文件（校验必须落在已授权根内）。
// RevealInExplorer 在资源管理器中定位文件。
func (b *Binding) RevealInExplorer(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	b.infoPathAction("定位请求", abs)
	if err := shellReveal(abs); err != nil {
		b.warnPathAction("定位文件失败", abs, err)
		return apperr.Wrap(err, apperr.CodeInternal, "无法定位文件")
	}
	return nil
}

// OpenFile 用系统默认程序打开文件。
func (b *Binding) OpenFile(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	b.infoPathAction("打开请求", abs)
	if err := shellOpen(abs, false); err != nil {
		b.warnPathAction("打开文件失败", abs, err)
		return apperr.Wrap(err, apperr.CodeInternal, "无法打开文件")
	}
	return nil
}

// OpenFileWith 弹出 Windows“打开方式”对话框，让用户选择应用。
func (b *Binding) OpenFileWith(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	if err := shellOpen(abs, true); err != nil {
		b.warnPathAction("打开方式失败", abs, err)
		return apperr.Wrap(err, apperr.CodeInternal, "无法打开“打开方式”对话框")
	}
	return nil
}

// OpenWithApplication 让用户选择一个 .exe，并用它打开当前文件（不依赖系统关联）。
func (b *Binding) OpenWithApplication(path string) error {
	abs, err := b.resolvePath(path)
	if err != nil {
		return err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	b.infoPathAction("选择应用请求", abs)
	ctx := b.wailsCtx()
	if ctx == nil {
		return apperr.New(apperr.CodeInternal, "窗口尚未就绪")
	}
	appPath, err := wailsrt.OpenFileDialog(ctx, wailsrt.OpenDialogOptions{
		Title: "选择用于打开该文件的应用",
		Filters: []wailsrt.FileFilter{
			{DisplayName: "应用程序 (*.exe)", Pattern: "*.exe"},
		},
	})
	if err != nil {
		b.warnPathAction("应用选择框失败", abs, err)
		return apperr.Wrap(err, apperr.CodeInternal, "打开应用选择框失败")
	}
	if strings.TrimSpace(appPath) == "" {
		return nil // 用户取消
	}
	b.infoPathAction("已选择应用", appPath)
	appAbs, err := security.Abs(appPath)
	if err != nil {
		return apperr.Wrap(err, apperr.CodeInputInvalid, "应用路径非法")
	}
	info, err := os.Stat(appAbs)
	if err != nil || info.IsDir() {
		return apperr.New(apperr.CodeInputInvalid, "选择的应用不存在或不是文件")
	}
	if !strings.EqualFold(filepath.Ext(appAbs), ".exe") {
		return apperr.New(apperr.CodeInputInvalid, "请选择 .exe 应用程序")
	}
	// 优先走 Shell，确保子进程在用户桌面正常显示；失败再直接启动。
	if err := shellExecuteApplication(appAbs, abs); err == nil {
		b.infoPathAction("已用 Shell 启动应用", appAbs)
		return nil
	} else {
		b.warnPathAction("Shell 启动指定应用失败，改直接启动", appAbs, err)
	}
	cmd := exec.Command(appAbs, abs)
	if err := cmd.Start(); err != nil {
		b.warnPathAction("指定应用打开失败", abs, err)
		return apperr.Wrap(err, apperr.CodeInternal, "无法用指定应用打开文件")
	}
	b.infoPathAction("已启动应用", appAbs)
	go func() { _ = cmd.Wait() }()
	return nil
}

func (b *Binding) warnPathAction(message, abs string, err error) {
	if b.deps.Logger != nil {
		b.deps.Logger.Warn(message, "path", security.Redact(abs), "err", err.Error())
	}
}

func (b *Binding) infoPathAction(message, abs string) {
	if b.deps.Logger != nil {
		b.deps.Logger.Info(message, "path", security.Redact(abs))
	}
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

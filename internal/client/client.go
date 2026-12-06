// Package client 是与 P2 sidecar 通信的唯一出口：
// 负责注入 token / trace_id、超时、错误信封解析与 SSE 解码。
package client

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"strings"
	"time"

	"docmind/internal/apperr"
	"docmind/internal/model"
)

// Client 是 sidecar 的 HTTP 客户端。
type Client struct {
	base  string
	token string
	hc    *http.Client
	log   *slog.Logger
}

// New 构造客户端。base 形如 http://127.0.0.1:8765。
func New(base, token string, log *slog.Logger) *Client {
	return &Client{
		base:  strings.TrimRight(base, "/"),
		token: token,
		log:   log,
		hc: &http.Client{
			Timeout: 0, // 由每个调用的 context 控制
			Transport: &http.Transport{
				MaxIdleConns:        16,
				MaxIdleConnsPerHost: 8,
				IdleConnTimeout:     90 * time.Second,
			},
		},
	}
}

// envelope 是 P2 的错误信封。
type envelope struct {
	Error *struct {
		Code      string         `json:"code"`
		Message   string         `json:"message"`
		Hint      string         `json:"hint"`
		Retryable bool           `json:"retryable"`
		TraceID   string         `json:"trace_id"`
		Details   map[string]any `json:"details"`
	} `json:"error"`
}

func (c *Client) do(ctx context.Context, method, path string, body any, traceID string) (*http.Response, error) {
	var rdr io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return nil, apperr.Wrap(err, apperr.CodeInternal, "序列化请求失败")
		}
		rdr = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, rdr)
	if err != nil {
		return nil, apperr.Wrap(err, apperr.CodeInternal, "构造请求失败")
	}
	req.Header.Set("X-Sidecar-Token", c.token)
	req.Header.Set("X-Trace-Id", traceID)
	req.Header.Set("Accept", "application/json")
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}

	resp, err := c.hc.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, apperr.Wrap(ctx.Err(), apperr.CodeLLMTimeout, "请求已取消或超时")
		}
		return nil, apperr.Wrap(err, apperr.CodeSidecarDown, "引擎不可用", apperr.Retry(),
			apperr.Hint("请稍候或重启引擎"))
	}
	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		return resp, nil
	}
	defer func() { _ = resp.Body.Close() }()

	var env envelope
	_ = json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&env)
	if env.Error != nil {
		e := apperr.New(env.Error.Code, env.Error.Message)
		e.Hint = env.Error.Hint
		e.Retryable = env.Error.Retryable
		e.Details = env.Error.Details
		return nil, e
	}
	return nil, apperr.New(apperr.CodeInternal, fmt.Sprintf("引擎返回 HTTP %d", resp.StatusCode))
}

func decode[T any](r io.Reader) (T, error) {
	var v T
	if err := json.NewDecoder(io.LimitReader(r, 8<<20)).Decode(&v); err != nil {
		return v, apperr.Wrap(err, apperr.CodeInternal, "解析引擎响应失败")
	}
	return v, nil
}

// Health 就绪探测（超时由调用方控制，建议 2s）。
func (c *Client) Health(ctx context.Context, traceID string) (model.Health, error) {
	resp, err := c.do(ctx, http.MethodGet, "/healthz", nil, traceID)
	if err != nil {
		return model.Health{}, err
	}
	defer func() { _ = resp.Body.Close() }()
	return decode[model.Health](resp.Body)
}

// Capabilities 拉取引擎能力。
func (c *Client) Capabilities(ctx context.Context, traceID string) (model.Capabilities, error) {
	resp, err := c.do(ctx, http.MethodGet, "/v1/capabilities", nil, traceID)
	if err != nil {
		return model.Capabilities{}, err
	}
	defer func() { _ = resp.Body.Close() }()
	return decode[model.Capabilities](resp.Body)
}

// StartIndex 创建索引任务，立即返回 job_id。
// opts 为切块参数（来自 config.yaml 的 rag 段），零值表示让 P2 用默认值。
func (c *Client) StartIndex(ctx context.Context, traceID string, roots []model.Root, opts model.IndexOptions) (string, error) {
	payload := map[string]any{
		"trace_id": traceID,
		"roots":    roots,
	}
	if opts.ChunkSize > 0 || opts.ChunkOverlap > 0 ||
		opts.MaxFileMB > 0 || opts.AudioMaxMinutes > 0 {
		payload["options"] = opts
	}
	resp, err := c.do(ctx, http.MethodPost, "/v1/index", payload, traceID)
	if err != nil {
		return "", err
	}
	defer func() { _ = resp.Body.Close() }()
	out, err := decode[struct {
		JobID string `json:"job_id"`
	}](resp.Body)
	if err != nil {
		return "", err
	}
	return out.JobID, nil
}

// Job 查询任务状态。
func (c *Client) Job(ctx context.Context, traceID, jobID string) (model.Job, error) {
	resp, err := c.do(ctx, http.MethodGet, "/v1/jobs/"+jobID, nil, traceID)
	if err != nil {
		return model.Job{}, err
	}
	defer func() { _ = resp.Body.Close() }()
	return decode[model.Job](resp.Body)
}

// Query 发起流式问答；每个 SSE 事件回调一次。回调返回错误即中断。
// llmKey 非空时经 X-LLM-Key 头传给 P2（P1 是唯一持有密钥的一方，§6.1）。
func (c *Client) Query(ctx context.Context, traceID string, req model.QueryRequest, llmKey string, onEvent func(model.QueryEvent) error) error {
	body, err := json.Marshal(req)
	if err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "序列化提问失败")
	}
	hreq, err := http.NewRequestWithContext(ctx, http.MethodPost, c.base+"/v1/query", bytes.NewReader(body))
	if err != nil {
		return apperr.Wrap(err, apperr.CodeInternal, "构造提问请求失败")
	}
	hreq.Header.Set("X-Sidecar-Token", c.token)
	hreq.Header.Set("X-Trace-Id", traceID)
	hreq.Header.Set("Content-Type", "application/json")
	hreq.Header.Set("Accept", "text/event-stream")
	if llmKey != "" {
		hreq.Header.Set("X-LLM-Key", llmKey)
	}

	resp, err := c.hc.Do(hreq)
	if err != nil {
		if ctx.Err() != nil {
			return apperr.Wrap(ctx.Err(), apperr.CodeJobCancelled, "已取消")
		}
		return apperr.Wrap(err, apperr.CodeSidecarDown, "引擎不可用", apperr.Retry())
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode != http.StatusOK {
		var env envelope
		_ = json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&env)
		if env.Error != nil {
			e := apperr.New(env.Error.Code, env.Error.Message)
			e.Hint = env.Error.Hint
			e.Retryable = env.Error.Retryable
			return e
		}
		return apperr.New(apperr.CodeInternal, fmt.Sprintf("引擎返回 HTTP %d", resp.StatusCode))
	}

	sc := bufio.NewScanner(resp.Body)
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || !strings.HasPrefix(line, "data:") {
			continue
		}
		payload := strings.TrimSpace(strings.TrimPrefix(line, "data:"))
		if payload == "[DONE]" {
			return nil
		}
		var ev model.QueryEvent
		if err := json.Unmarshal([]byte(payload), &ev); err != nil {
			c.log.Warn("跳过无法解析的 SSE 事件", "trace_id", traceID, "err", err)
			continue
		}
		if err := onEvent(ev); err != nil {
			return err
		}
	}
	if err := sc.Err(); err != nil {
		return apperr.Wrap(err, apperr.CodeLLMUpstream, "流式响应中断", apperr.Retry())
	}
	return nil
}

// CancelJob 请求取消索引任务（P2-2）。
// running → 置 cancelled；未知 job → E_NOT_FOUND；已结束 → 幂等 200。
func (c *Client) CancelJob(ctx context.Context, traceID, jobID string) (string, error) {
	resp, err := c.do(ctx, http.MethodPost, "/v1/jobs/"+jobID+"/cancel",
		map[string]any{"trace_id": traceID}, traceID)
	if err != nil {
		return "", err
	}
	defer func() { _ = resp.Body.Close() }()
	out, err := decode[struct {
		JobID string `json:"job_id"`
		State string `json:"state"`
	}](resp.Body)
	if err != nil {
		return "", err
	}
	return out.State, nil
}

// Shutdown 请求引擎优雅退出。
func (c *Client) Shutdown(ctx context.Context, traceID string) error {
	resp, err := c.do(ctx, http.MethodPost, "/v1/admin/shutdown", map[string]string{"trace_id": traceID}, traceID)
	if err != nil {
		return err
	}
	defer func() { _ = resp.Body.Close() }()
	_, _ = io.Copy(io.Discard, resp.Body)
	return nil
}

// AudioModelStatus 查询 whisper 档位状态（S-11）；name 空 = 当前配置。
func (c *Client) AudioModelStatus(ctx context.Context, traceID, name string) (model.AudioModelStatus, error) {
	path := "/v1/models/audio"
	if name != "" {
		path += "?name=" + url.QueryEscape(name)
	}
	resp, err := c.do(ctx, http.MethodGet, path, nil, traceID)
	if err != nil {
		return model.AudioModelStatus{}, err
	}
	defer func() { _ = resp.Body.Close() }()
	return decode[model.AudioModelStatus](resp.Body)
}

// DownloadAudioModel 启动后台下载（S-11）；返回下载中状态。
func (c *Client) DownloadAudioModel(ctx context.Context, traceID, name string) (model.AudioModelStatus, error) {
	resp, err := c.do(ctx, http.MethodPost, "/v1/models/audio/download",
		map[string]any{"name": name, "trace_id": traceID}, traceID)
	if err != nil {
		return model.AudioModelStatus{}, err
	}
	defer func() { _ = resp.Body.Close() }()
	return decode[model.AudioModelStatus](resp.Body)
}

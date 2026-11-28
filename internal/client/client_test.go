package client_test

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"docmind/internal/client"
	"docmind/internal/model"
)

// sseServer 起一个假的 P2：记录请求头/请求体，返回一条 done 事件。
func sseServer(t *testing.T, body *string, llmKey *string) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if llmKey != nil {
			*llmKey = r.Header.Get("X-LLM-Key")
		}
		raw, _ := io.ReadAll(r.Body)
		if body != nil {
			*body = string(raw)
		}
		w.Header().Set("Content-Type", "text/event-stream")
		_, _ = w.Write([]byte("data: {\"type\":\"done\",\"finish_reason\":\"stop\"}\n\n"))
	}))
	t.Cleanup(srv.Close)
	return srv
}

// P1-3 在应用内可达的前提：密钥经 X-LLM-Key 头传给 P2（§6.1）。
func TestQuerySendsLLMKeyHeader(t *testing.T) {
	var body, key string
	srv := sseServer(t, &body, &key)
	c := client.New(srv.URL, "sidecar-token", slog.Default())

	req := model.QueryRequest{
		TraceID:  "t-1",
		Question: "违约金比例是多少",
		TopK:     3,
		LLM:      &model.LLMConfig{BaseURL: "http://llm/v1", Model: "stub"},
		RAG:      &model.RAGOptions{MinScore: 0.61, MaxContextTokens: 1234},
	}
	var events int
	if err := c.Query(context.Background(), "t-1", req, "sk-secret", func(model.QueryEvent) error {
		events++
		return nil
	}); err != nil {
		t.Fatalf("Query 失败: %v", err)
	}
	if key != "sk-secret" {
		t.Fatalf("X-LLM-Key = %q，期望 sk-secret", key)
	}
	if events != 1 {
		t.Fatalf("收到 %d 个事件，期望 1", events)
	}
	// config.rag 必须随请求下发（§11-D 字段即契约）
	for _, want := range []string{`"min_score":0.61`, `"max_context_tokens":1234`} {
		if !strings.Contains(body, want) {
			t.Fatalf("请求体缺少 %s：%s", want, body)
		}
	}
}

// 未配置密钥时不得发送空头（避免 P2 收到无意义凭据）。
func TestQueryOmitsLLMKeyWhenEmpty(t *testing.T) {
	var body, key string
	srv := sseServer(t, &body, &key)
	c := client.New(srv.URL, "sidecar-token", slog.Default())

	req := model.QueryRequest{TraceID: "t-2", Question: "q"}
	if err := c.Query(context.Background(), "t-2", req, "", func(model.QueryEvent) error {
		return nil
	}); err != nil {
		t.Fatalf("Query 失败: %v", err)
	}
	if key != "" {
		t.Fatalf("未配置密钥时不应带 X-LLM-Key，实际 %q", key)
	}
}

// 取消接口必须打到 POST /v1/jobs/{id}/cancel 并返回当前 state（P2-2）。
func TestCancelJobPostsToCancelEndpoint(t *testing.T) {
	var gotMethod, gotPath string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotMethod, gotPath = r.Method, r.URL.Path
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"job_id":"job-9","state":"cancelled"}`))
	}))
	defer srv.Close()

	c := client.New(srv.URL, "sidecar-token", slog.Default())
	state, err := c.CancelJob(context.Background(), "t-cancel", "job-9")
	if err != nil {
		t.Fatalf("CancelJob 失败: %v", err)
	}
	if state != "cancelled" {
		t.Fatalf("state = %q，期望 cancelled", state)
	}
	if gotMethod != http.MethodPost || gotPath != "/v1/jobs/job-9/cancel" {
		t.Fatalf("请求 = %s %s，期望 POST /v1/jobs/job-9/cancel", gotMethod, gotPath)
	}
}

// 切块参数来自 config.rag，必须随 /v1/index 下发。
func TestStartIndexSendsChunkOptions(t *testing.T) {
	var body string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		body = string(raw)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"job_id":"job-1"}`))
	}))
	defer srv.Close()

	c := client.New(srv.URL, "sidecar-token", slog.Default())
	jobID, err := c.StartIndex(
		context.Background(),
		"t-3",
		[]model.Root{{ID: "r1", Path: `C:\docs`, DisplayName: "docs", IsDir: true, CreatedAt: "2026-01-01T00:00:00.000Z"}},
		model.IndexOptions{ChunkSize: 256, ChunkOverlap: 32, MaxFileMB: 200, AudioMaxMinutes: 30},
	)
	if err != nil {
		t.Fatalf("StartIndex 失败: %v", err)
	}
	if jobID != "job-1" {
		t.Fatalf("jobID = %q", jobID)
	}
	for _, want := range []string{
		`"chunk_size":256`,
		`"chunk_overlap":32`,
		`"max_file_mb":200`,
		`"audio_max_minutes":30`,
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("请求体缺少 %s：%s", want, body)
		}
	}
}

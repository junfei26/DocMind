package binding_test

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"docmind/internal/apperr"
	"docmind/internal/binding"
	"docmind/internal/config"
	"docmind/internal/security"
)

const testProvider = "openai_compatible"
const testKey = "sk-secret-do-not-leak"

// newTestBinding 构造带内存凭据库的绑定（unit 可 mock，§8.4-28）。
// 返回 deps 便于测试调整配置（Config 是共享指针）。
func newTestBinding(t *testing.T) (*binding.Binding, *binding.Deps) {
	return newTestBindingWithKeys(t, security.NewMemoryKeyring())
}

// newTestBindingWithKeys 允许注入自定义凭据实现（如故障注入）。
func newTestBindingWithKeys(t *testing.T, keys security.Keyring) (*binding.Binding, *binding.Deps) {
	t.Helper()
	cfgPath := filepath.Join(t.TempDir(), "config.yaml")
	cfg := config.Default()
	cfg.LLM.BaseURL = "https://example.invalid/v1"
	cfg.LLM.Model = "test-model"
	deps := binding.Deps{
		Version:    "test",
		ConfigPath: cfgPath,
		Config:     cfg,
		Keys:       keys,
	}
	return binding.New(deps), &deps
}

// brokenKeyring 模拟凭据管理器被组策略禁用（Get 恒失败，非 NotFound）。
type brokenKeyring struct{}

func (brokenKeyring) SetKey(provider, key string) error { return nil }
func (brokenKeyring) GetKey(provider string) (string, error) {
	return "", errors.New("access is denied")
}
func (brokenKeyring) DeleteKey(provider string) error { return nil }

// TestSetAPIKeyRoundtrip 凭据保存/查询/删除的主链路（P1-4）。
func TestSetAPIKeyRoundtrip(t *testing.T) {
	b, _ := newTestBinding(t)

	if has, err := b.HasAPIKey(testProvider); has || err != nil {
		t.Fatalf("初始应无密钥: (%v, %v)", has, err)
	}

	if err := b.SetAPIKey(testProvider, testKey); err != nil {
		t.Fatalf("SetAPIKey: %v", err)
	}
	if has, err := b.HasAPIKey(testProvider); !has || err != nil {
		t.Fatalf("保存后应有密钥: (%v, %v)", has, err)
	}

	// 传空 key = 删除凭据（幂等）
	if err := b.SetAPIKey(testProvider, ""); err != nil {
		t.Fatalf("SetAPIKey(空) 应删除凭据: %v", err)
	}
	if has, err := b.HasAPIKey(testProvider); has || err != nil {
		t.Fatalf("删除后应无密钥: (%v, %v)", has, err)
	}
	if err := b.SetAPIKey(testProvider, ""); err != nil {
		t.Fatalf("重复删除应幂等: %v", err)
	}
}

// TestKeyNeverPersistsToConfigFile 验收：config.yaml 里搜不到 Key（§8.2-10）。
func TestKeyNeverPersistsToConfigFile(t *testing.T) {
	b, deps := newTestBinding(t)
	if err := b.SetAPIKey(testProvider, testKey); err != nil {
		t.Fatalf("SetAPIKey: %v", err)
	}

	settings, err := b.GetSettings()
	if err != nil {
		t.Fatalf("GetSettings: %v", err)
	}
	if !settings.HasAPIKey {
		t.Fatal("GetSettings 应返回 has_api_key=true")
	}
	if strings.Contains(settings.LLM.BaseURL, testKey) || strings.Contains(settings.LLM.Model, testKey) {
		t.Fatal("设置对象不应携带 Key")
	}

	if err := b.SaveSettings(settings); err != nil {
		t.Fatalf("SaveSettings: %v", err)
	}
	raw, err := os.ReadFile(deps.ConfigPath)
	if err != nil {
		t.Fatalf("读 config.yaml: %v", err)
	}
	if strings.Contains(string(raw), testKey) {
		t.Fatal("config.yaml 中出现了 Key（§8.2-10 红线）")
	}
}

// TestTestLLMScenarios TestLLM 对 OpenAI 兼容端点的连通性判定。
func TestTestLLMScenarios(t *testing.T) {
	t.Run("成功", func(t *testing.T) {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"data": []}`))
		}))
		defer srv.Close()

		b, deps := newTestBinding(t)
		deps.Config.LLM.BaseURL = srv.URL + "/v1"
		if err := b.SetAPIKey(testProvider, testKey); err != nil {
			t.Fatalf("SetAPIKey: %v", err)
		}
		result, err := b.TestLLM(testProvider)
		if err != nil || !result.OK {
			t.Fatalf("TestLLM = (%+v, %v)", result, err)
		}
		if result.LatencyMS < 0 {
			t.Fatalf("latency 不应为负: %d", result.LatencyMS)
		}
	})

	t.Run("401 引导设置页", func(t *testing.T) {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(http.StatusUnauthorized)
		}))
		defer srv.Close()

		b, deps := newTestBinding(t)
		deps.Config.LLM.BaseURL = srv.URL + "/v1"
		if err := b.SetAPIKey(testProvider, "sk-wrong"); err != nil {
			t.Fatalf("SetAPIKey: %v", err)
		}
		_, err := b.TestLLM(testProvider)
		if !apperr.Is(err, apperr.CodeLLMUnauthorized) {
			t.Fatalf("401 应映射 E_LLM_UNAUTHORIZED，得到 %v", err)
		}
	})

	t.Run("5xx 上游错误", func(t *testing.T) {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(http.StatusInternalServerError)
		}))
		defer srv.Close()

		b, deps := newTestBinding(t)
		deps.Config.LLM.BaseURL = srv.URL + "/v1"
		if err := b.SetAPIKey(testProvider, testKey); err != nil {
			t.Fatalf("SetAPIKey: %v", err)
		}
		_, err := b.TestLLM(testProvider)
		if !apperr.Is(err, apperr.CodeLLMUpstream) {
			t.Fatalf("5xx 应映射 E_LLM_UPSTREAM，得到 %v", err)
		}
	})

	t.Run("未配置 Key", func(t *testing.T) {
		b, _ := newTestBinding(t)
		_, err := b.TestLLM(testProvider)
		if !apperr.Is(err, apperr.CodeLLMUnauthorized) {
			t.Fatalf("无 Key 应映射 E_LLM_UNAUTHORIZED，得到 %v", err)
		}
	})

	t.Run("未配置地址", func(t *testing.T) {
		b, deps := newTestBinding(t)
		deps.Config.LLM.BaseURL = ""
		if err := b.SetAPIKey(testProvider, testKey); err != nil {
			t.Fatalf("SetAPIKey: %v", err)
		}
		_, err := b.TestLLM(testProvider)
		if !apperr.Is(err, apperr.CodeInputInvalid) {
			t.Fatalf("无地址应映射 E_INPUT_INVALID，得到 %v", err)
		}
	})
}

// TestErrorNeverContainsKey 错误信息不得携带 Key 本体（§8.2-10）。
func TestErrorNeverContainsKey(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusUnauthorized)
	}))
	defer srv.Close()

	b, deps := newTestBinding(t)
	deps.Config.LLM.BaseURL = srv.URL + "/v1"
	if err := b.SetAPIKey(testProvider, testKey); err != nil {
		t.Fatalf("SetAPIKey: %v", err)
	}
	_, err := b.TestLLM(testProvider)
	if err == nil {
		t.Fatal("401 场景应返回错误")
	}
	if strings.Contains(err.Error(), testKey) {
		t.Fatal("错误信息泄漏了 Key（§8.2-10 红线）")
	}
}

// TestTestLLMBrokenKeyringReturnsInternal 修复 A：凭据读取失败 ≠ 未配置，
// 必须返回 E_INTERNAL「读取凭据管理器失败」，而不是误导用户去重填 Key。
func TestTestLLMBrokenKeyringReturnsInternal(t *testing.T) {
	b, _ := newTestBindingWithKeys(t, brokenKeyring{})
	_, err := b.TestLLM(testProvider)
	if !apperr.Is(err, apperr.CodeInternal) {
		t.Fatalf("凭据读取失败应映射 E_INTERNAL，得到 %v", err)
	}
	if !strings.Contains(err.Error(), "读取凭据管理器失败") {
		t.Fatalf("message 应为「读取凭据管理器失败」: %v", err)
	}
	if strings.Contains(err.Error(), testKey) {
		t.Fatal("错误信息泄漏 Key")
	}
}

// TestTestLLMFallsBackToChatCompletion 修复 B：/models 返回 404 时回退
// POST /chat/completions，2xx 视为连通成功。
func TestTestLLMFallsBackToChatCompletion(t *testing.T) {
	var gotModel string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/models":
			w.WriteHeader(http.StatusNotFound)
		case "/v1/chat/completions":
			body := make([]byte, r.ContentLength)
			_, _ = r.Body.Read(body)
			if strings.Contains(string(body), `"model":"test-model"`) {
				gotModel = "test-model"
			}
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"choices":[]}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	b, deps := newTestBinding(t)
	deps.Config.LLM.BaseURL = srv.URL + "/v1"
	if err := b.SetAPIKey(testProvider, testKey); err != nil {
		t.Fatalf("SetAPIKey: %v", err)
	}
	result, err := b.TestLLM(testProvider)
	if err != nil || !result.OK {
		t.Fatalf("回退探测应成功: (%+v, %v)", result, err)
	}
	if !strings.Contains(result.Message, "不支持 /models") {
		t.Fatalf("message 应提示端点不支持 /models: %q", result.Message)
	}
	if gotModel != "test-model" {
		t.Fatal("回退请求应携带配置中的 model")
	}
}

// TestTestLLMNonCompatibleEndpoint 修复 B 兜底：/models 与 /chat/completions 都 404，
// 报「该地址不是 OpenAI 兼容端点」而不是泛化的 HTTP 404。
func TestTestLLMNonCompatibleEndpoint(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNotFound)
	}))
	defer srv.Close()

	b, deps := newTestBinding(t)
	deps.Config.LLM.BaseURL = srv.URL + "/v1"
	if err := b.SetAPIKey(testProvider, testKey); err != nil {
		t.Fatalf("SetAPIKey: %v", err)
	}
	_, err := b.TestLLM(testProvider)
	if !apperr.Is(err, apperr.CodeLLMUpstream) {
		t.Fatalf("应映射 E_LLM_UPSTREAM，得到 %v", err)
	}
	if !strings.Contains(err.Error(), "不是 OpenAI 兼容端点") {
		t.Fatalf("message 应明确不是 OpenAI 兼容端点: %v", err)
	}
	var ae *apperr.Error
	if !errors.As(err, &ae) || !strings.Contains(ae.Hint, "/v1") {
		t.Fatalf("hint 应提示检查 /v1: %+v", err)
	}
}

// TestTestLLMOllamaWithoutKey S-10：provider=ollama 无需 API Key，探测应直接进行。
func TestTestLLMOllamaWithoutKey(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	b, deps := newTestBinding(t)
	deps.Config.LLM.Provider = "ollama"
	deps.Config.LLM.BaseURL = srv.URL + "/v1"
	// 不设置任何 Key
	result, err := b.TestLLM("ollama")
	if err != nil || !result.OK {
		t.Fatalf("ollama 无 Key 探测应成功: (%+v, %v)", result, err)
	}
}

// TestTestLLMOpenAICompatibleWithoutKeyStillGuides openai_compatible 无 Key 仍引导设置页。
func TestTestLLMOpenAICompatibleWithoutKeyStillGuides(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	b, deps := newTestBinding(t)
	deps.Config.LLM.Provider = "openai_compatible"
	deps.Config.LLM.BaseURL = srv.URL + "/v1"
	_, err := b.TestLLM(testProvider)
	if !apperr.Is(err, apperr.CodeLLMUnauthorized) {
		t.Fatalf("openai_compatible 无 Key 应映射 E_LLM_UNAUTHORIZED，得到 %v", err)
	}
	// 关键：上游没被调用（探测前就拦截引导），避免拿真 Key 语义去打免费端点
}

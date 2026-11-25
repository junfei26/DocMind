package binding_test

import (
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
	t.Helper()
	cfgPath := filepath.Join(t.TempDir(), "config.yaml")
	cfg := config.Default()
	cfg.LLM.BaseURL = "https://example.invalid/v1"
	cfg.LLM.Model = "test-model"
	deps := binding.Deps{
		Version:    "test",
		ConfigPath: cfgPath,
		Config:     cfg,
		Keys:       security.NewMemoryKeyring(),
	}
	return binding.New(deps), &deps
}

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

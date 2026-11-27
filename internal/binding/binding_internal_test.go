package binding

import (
	"testing"

	"docmind/internal/config"
)

// TestLLMConfigEnabledWithoutKey S-10：地址与模型配齐即启用，Key 不再是前置条件
// （openai_compatible 无 Key 时由上游 401 引导设置页，§1.3-5）。
func TestLLMConfigEnabledWithoutKey(t *testing.T) {
	cfg := config.Default() // 自带 deepseek base_url/model
	b := &Binding{deps: Deps{Config: cfg}}
	if b.llmConfig() == nil {
		t.Fatal("地址与模型配齐时 llmConfig 不应为 nil（即使无 Key）")
	}
}

// TestLLMConfigNilWhenUnconfigured 未配置地址时保持 M0 本地摘要回退。
func TestLLMConfigNilWhenUnconfigured(t *testing.T) {
	cfg := config.Default()
	cfg.LLM.BaseURL = ""
	cfg.LLM.Model = ""
	b := &Binding{deps: Deps{Config: cfg}}
	if b.llmConfig() != nil {
		t.Fatal("地址未配置时 llmConfig 应为 nil（走本地摘要回退）")
	}
}

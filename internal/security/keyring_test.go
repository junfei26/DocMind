package security

import (
	"errors"
	"runtime"
	"testing"
)

// TestMemoryKeyringRoundtrip 内存替身的凭据周转（unit，§8.4-28 允许 mock）。
func TestMemoryKeyringRoundtrip(t *testing.T) {
	ks := NewMemoryKeyring()

	if _, err := ks.GetKey("openai_compatible"); !errors.Is(err, ErrKeyNotFound) {
		t.Fatalf("未配置时应返回 ErrKeyNotFound，得到 %v", err)
	}

	if err := ks.SetKey("openai_compatible", "sk-test-123"); err != nil {
		t.Fatalf("SetKey: %v", err)
	}
	key, err := ks.GetKey("openai_compatible")
	if err != nil || key != "sk-test-123" {
		t.Fatalf("GetKey = (%q, %v)", key, err)
	}

	if err := ks.DeleteKey("openai_compatible"); err != nil {
		t.Fatalf("DeleteKey: %v", err)
	}
	if _, err := ks.GetKey("openai_compatible"); !errors.Is(err, ErrKeyNotFound) {
		t.Fatalf("删除后应 ErrKeyNotFound，得到 %v", err)
	}
	// 幂等：重复删除不报错
	if err := ks.DeleteKey("openai_compatible"); err != nil {
		t.Fatalf("重复 DeleteKey 应幂等: %v", err)
	}
}

// TestWindowsKeyringRealRoundtrip 真实读写 Windows 凭据管理器（集成证据，§8.4-28）。
// 仅在 Windows 上运行；写的是测试专用 account，结束即删除，不污染用户凭据。
func TestWindowsKeyringRealRoundtrip(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("凭据管理器集成仅在 Windows 验收")
	}
	const provider = "docmind-selftest"
	ks := NewWindowsKeyring()

	// 清理可能残留的自测凭据
	_ = ks.DeleteKey(provider)
	t.Cleanup(func() { _ = ks.DeleteKey(provider) })

	if err := ks.SetKey(provider, "sk-selftest-secret"); err != nil {
		t.Fatalf("SetKey（真实凭据管理器）: %v", err)
	}
	key, err := ks.GetKey(provider)
	if err != nil || key != "sk-selftest-secret" {
		t.Fatalf("GetKey = (%q, %v)", key, err)
	}
	if err := ks.DeleteKey(provider); err != nil {
		t.Fatalf("DeleteKey: %v", err)
	}
	if _, err := ks.GetKey(provider); !errors.Is(err, ErrKeyNotFound) {
		t.Fatalf("删除后应 ErrKeyNotFound，得到 %v", err)
	}
}

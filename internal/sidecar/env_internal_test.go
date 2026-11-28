package sidecar

import (
	"path/filepath"
	"strings"
	"testing"
)

// 模型相关缓存必须全部收进 <data>，否则会污染 %USERPROFILE%\.cache（§7.1）。
func TestBuildEnvRedirectsModelCachesIntoDataDir(t *testing.T) {
	dataDir := filepath.Join("data", "DocMind")
	env := buildEnv(Options{DataDir: dataDir}, execSpec{})
	joined := strings.Join(env, "\n")

	for _, want := range []string{
		"HF_HOME=" + filepath.Join(dataDir, "models", "hf"),
		"HF_XET_CACHE=" + filepath.Join(dataDir, "models", "hf", "xet"),
		"XDG_CACHE_HOME=" + filepath.Join(dataDir, "cache"),
		"DOCMIND_HOME=" + dataDir,
	} {
		if !strings.Contains(joined, want) {
			t.Fatalf("环境变量缺少 %q\n实际:\n%s", want, joined)
		}
	}
}

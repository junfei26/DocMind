// Package config 读写 <data>/config/config.yaml。字段名即契约（AGENTS.md §11-D）。
package config

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"

	"gopkg.in/yaml.v3"
)

// Config 是应用配置。
type Config struct {
	Version int     `yaml:"version" json:"version"`
	LLM     LLM     `yaml:"llm" json:"llm"`
	RAG     RAG     `yaml:"rag" json:"rag"`
	Ingest  Ingest  `yaml:"ingest" json:"ingest"`
	Audio   Audio   `yaml:"audio" json:"audio"`
	UI      UI      `yaml:"ui" json:"ui"`
	Privacy Privacy `yaml:"privacy" json:"privacy"`
}

// LLM 是 OpenAI 兼容接口配置。密钥永不落此文件。
type LLM struct {
	Provider       string  `yaml:"provider" json:"provider"`
	BaseURL        string  `yaml:"base_url" json:"base_url"`
	Model          string  `yaml:"model" json:"model"`
	Temperature    float64 `yaml:"temperature" json:"temperature"`
	MaxTokens      int     `yaml:"max_tokens" json:"max_tokens"`
	TimeoutSeconds int     `yaml:"timeout_seconds" json:"timeout_seconds"`
}

// RAG 是检索参数。
type RAG struct {
	TopK             int     `yaml:"top_k" json:"top_k"`
	MinScore         float64 `yaml:"min_score" json:"min_score"`
	ChunkSize        int     `yaml:"chunk_size" json:"chunk_size"`
	ChunkOverlap     int     `yaml:"chunk_overlap" json:"chunk_overlap"`
	MaxContextTokens int     `yaml:"max_context_tokens" json:"max_context_tokens"`
	EnableRerank     bool    `yaml:"enable_rerank" json:"enable_rerank"`
}

// Ingest 是解析参数。
type Ingest struct {
	Workers         int      `yaml:"workers" json:"workers"`
	MaxFileMB       int      `yaml:"max_file_mb" json:"max_file_mb"`
	AudioMaxMinutes int      `yaml:"audio_max_minutes" json:"audio_max_minutes"`
	Extensions      []string `yaml:"extensions" json:"extensions"`
}

// Audio 是音频转写模型配置（S-11）。
type Audio struct {
	Model string `yaml:"model" json:"model"` // tiny | base | small
}

// UI 是界面偏好。
type UI struct {
	Theme  string `yaml:"theme" json:"theme"`
	Locale string `yaml:"locale" json:"locale"`
}

// Privacy 是隐私开关。
type Privacy struct {
	LogContent bool `yaml:"log_content" json:"log_content"`
}

// Default 返回契约默认值。
func Default() *Config {
	return &Config{
		Version: 1,
		LLM: LLM{
			Provider:       "openai_compatible",
			BaseURL:        "https://api.deepseek.com/v1",
			Model:          "deepseek-chat",
			Temperature:    0.2,
			MaxTokens:      2048,
			TimeoutSeconds: 120,
		},
		RAG: RAG{
			TopK: 8, MinScore: 0.5, ChunkSize: 512, ChunkOverlap: 64, // min_score 0.5：bge 无关对 <0.42、相关对 >=0.6（P1-2 实测）
			MaxContextTokens: 6000,
		},
		Ingest: Ingest{
			Workers: 2, MaxFileMB: 500, AudioMaxMinutes: 120,
			Extensions: []string{
				".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv", ".html",
				".mp3", ".wav", ".m4a", ".png", ".jpg", ".jpeg",
			},
		},
		Audio:   Audio{Model: "base"},
		UI:      UI{Theme: "system", Locale: "zh-CN"},
		Privacy: Privacy{LogContent: false},
	}
}

// Load 读取配置；文件不存在时写入默认值。
func Load(path string) (*Config, error) {
	b, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		c := Default()
		if err := c.Save(path); err != nil {
			return nil, err
		}
		return c, nil
	}
	if err != nil {
		return nil, fmt.Errorf("读取配置: %w", err)
	}

	c := Default() // 先铺默认值，再用文件覆盖，保证新增字段有默认值
	if err := yaml.Unmarshal(b, c); err != nil {
		return nil, fmt.Errorf("解析配置: %w", err)
	}
	return c, nil
}

// Save 原子写入（临时文件 + rename）。
func (c *Config) Save(path string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return fmt.Errorf("创建配置目录: %w", err)
	}
	b, err := yaml.Marshal(c)
	if err != nil {
		return fmt.Errorf("序列化配置: %w", err)
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o644); err != nil {
		return fmt.Errorf("写入配置: %w", err)
	}
	if err := os.Rename(tmp, path); err != nil {
		return fmt.Errorf("替换配置: %w", err)
	}
	return nil
}

// DataDir 返回数据根：DOCMIND_HOME 优先，否则 %LOCALAPPDATA%\DocMind。
func DataDir() string {
	if v := os.Getenv("DOCMIND_HOME"); v != "" {
		return v
	}
	base := os.Getenv("LOCALAPPDATA")
	if base == "" {
		if home, err := os.UserHomeDir(); err == nil {
			base = filepath.Join(home, ".local", "share")
		} else {
			base = os.TempDir()
		}
	}
	if runtime.GOOS != "windows" {
		return filepath.Join(base, "DocMind")
	}
	return filepath.Join(base, "DocMind")
}

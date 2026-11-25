// keyring.go 封装 Windows 凭据管理器读写（AGENTS.md §8.2-10 / backlog P1-4）。
//
// API Key 的唯一持久化位置是凭据管理器；读取结果只存在于 P1 内存，
// 经 X-LLM-Key 请求头传给 P2。禁止把 Key 写入 config.yaml、日志、崩溃报告。
package security

import (
	"errors"
	"fmt"
	"strings"

	"github.com/zalando/go-keyring"
)

// KeyringService 是凭据管理器中的 service 名（应用唯一标识）。
const KeyringService = "com.docmind.app"

// ErrKeyNotFound 表示凭据管理器中没有该 provider 的密钥。
var ErrKeyNotFound = keyring.ErrNotFound

// Keyring 是凭据管理器的最小接口，便于测试注入内存替身（§8.4-28：unit 可 mock）。
type Keyring interface {
	SetKey(provider, key string) error
	GetKey(provider string) (string, error) // 未配置返回 ErrKeyNotFound
	DeleteKey(provider string) error
}

// WindowsKeyring 基于 Windows 凭据管理器（zalando/go-keyring，纯 Go 无 CGO）。
type WindowsKeyring struct{}

// NewWindowsKeyring 构造真实凭据管理器实现。
func NewWindowsKeyring() *WindowsKeyring { return &WindowsKeyring{} }

// SetKey 保存密钥（provider 作为凭据的 user 字段）。
func (WindowsKeyring) SetKey(provider, key string) error {
	provider = strings.TrimSpace(provider)
	if provider == "" {
		return errors.New("凭据 account 不能为空")
	}
	if err := keyring.Set(KeyringService, provider, key); err != nil {
		return fmt.Errorf("写入凭据管理器: %w", err)
	}
	return nil
}

// GetKey 读取密钥；未配置返回 ErrKeyNotFound。
func (WindowsKeyring) GetKey(provider string) (string, error) {
	provider = strings.TrimSpace(provider)
	if provider == "" {
		return "", errors.New("凭据 account 不能为空")
	}
	key, err := keyring.Get(KeyringService, provider)
	if err != nil {
		return "", fmt.Errorf("读取凭据管理器: %w", err)
	}
	return key, nil
}

// DeleteKey 删除密钥；不存在视为成功（幂等）。
func (WindowsKeyring) DeleteKey(provider string) error {
	provider = strings.TrimSpace(provider)
	if provider == "" {
		return errors.New("凭据 account 不能为空")
	}
	if err := keyring.Delete(KeyringService, provider); err != nil && !errors.Is(err, ErrKeyNotFound) {
		return fmt.Errorf("删除凭据: %w", err)
	}
	return nil
}

// MemoryKeyring 是测试用内存实现（§8.4-28：unit 可 mock，集成另有真实凭据管理器测试）。
type MemoryKeyring struct {
	store map[string]string
}

// NewMemoryKeyring 构造内存替身。
func NewMemoryKeyring() *MemoryKeyring { return &MemoryKeyring{store: map[string]string{}} }

// SetKey 保存密钥。
func (m *MemoryKeyring) SetKey(provider, key string) error {
	if provider == "" {
		return errors.New("凭据 account 不能为空")
	}
	m.store[provider] = key
	return nil
}

// GetKey 读取密钥；未配置返回 ErrKeyNotFound。
func (m *MemoryKeyring) GetKey(provider string) (string, error) {
	key, ok := m.store[provider]
	if !ok {
		return "", ErrKeyNotFound
	}
	return key, nil
}

// DeleteKey 删除密钥；不存在视为成功（幂等）。
func (m *MemoryKeyring) DeleteKey(provider string) error {
	delete(m.store, provider)
	return nil
}

// Package apperr 定义跨边界统一错误形状（AGENTS.md §5.1）。
// 新增错误码前必须先登记到 AGENTS.md §5.2。
package apperr

import (
	"errors"
	"fmt"
	"net/http"

	"docmind/internal/model"
)

// 稳定错误码：前端逻辑只依赖 code，不依赖文案。
const (
	CodeInputInvalid       = "E_INPUT_INVALID"
	CodeInputTooLarge      = "E_INPUT_TOO_LARGE"
	CodeInputUnsupported   = "E_INPUT_UNSUPPORTED"
	CodeAuthToken          = "E_AUTH_TOKEN"
	CodeNotFound           = "E_NOT_FOUND"
	CodeConflict           = "E_CONFLICT"
	CodeJobCancelled       = "E_JOB_CANCELLED"
	CodeIngestParseFailed  = "E_INGEST_PARSE_FAILED"
	CodeIngestEncrypted    = "E_INGEST_ENCRYPTED"
	CodeModelNotReady      = "E_MODEL_NOT_READY"
	CodeLLMUnauthorized    = "E_LLM_UNAUTHORIZED"
	CodeLLMRateLimit       = "E_LLM_RATE_LIMIT"
	CodeLLMTimeout         = "E_LLM_TIMEOUT"
	CodeLLMUpstream        = "E_LLM_UPSTREAM"
	CodeLLMContextOverflow = "E_LLM_CONTEXT_OVERFLOW"
	CodeSidecarDown        = "E_SIDECAR_DOWN"
	CodeStorageFull        = "E_STORAGE_FULL"
	CodeNotImplemented     = "E_NOT_IMPLEMENTED"
	CodeInternal           = "E_INTERNAL"
)

// Error 是 P1 binding 与 P2 HTTP 共用的错误形状。
type Error struct {
	Code      string         `json:"code"`
	Message   string         `json:"message"`
	Hint      string         `json:"hint,omitempty"`
	Retryable bool           `json:"retryable"`
	TraceID   string         `json:"trace_id,omitempty"`
	Details   map[string]any `json:"details,omitempty"`

	cause error
}

func (e *Error) Error() string {
	if e.cause != nil {
		return fmt.Sprintf("%s: %s: %v", e.Code, e.Message, e.cause)
	}
	return fmt.Sprintf("%s: %s", e.Code, e.Message)
}

// Unwrap 让 errors.Is/As 可以穿透到根因（只用于日志，不返回前端）。
func (e *Error) Unwrap() error { return e.cause }

// Trace 绑定本次请求的 trace_id。
func (e *Error) Trace(id string) *Error {
	e.TraceID = id
	return e
}

// Option 用于可选字段。
type Option func(*Error)

// Hint 给出"用户该怎么做"的兜底建议。
func Hint(s string) Option { return func(e *Error) { e.Hint = s } }

// Retry 标记可自动重试。
func Retry() Option { return func(e *Error) { e.Retryable = true } }

// Detail 附加非敏感结构化上下文（禁止放用户原文/完整路径/密钥）。
func Detail(k string, v any) Option {
	return func(e *Error) {
		if e.Details == nil {
			e.Details = map[string]any{}
		}
		e.Details[k] = v
	}
}

// FromCause 保留底层错误用于日志。
func FromCause(err error) Option { return func(e *Error) { e.cause = err } }

// New 构造一个带 code 的错误。
func New(code, message string, opts ...Option) *Error {
	e := &Error{Code: code, Message: message, Retryable: isRetryable(code)}
	for _, o := range opts {
		o(e)
	}
	return e
}

// Wrap 在保留根因的前提下构造错误。
func Wrap(err error, code, message string, opts ...Option) *Error {
	e := New(code, message, append([]Option{FromCause(err)}, opts...)...)
	return e
}

// From 把任意错误规整成 *Error。未知错误统一成 E_INTERNAL，不泄露内部细节。
func From(err error) *Error {
	if err == nil {
		return nil
	}
	var e *Error
	if errors.As(err, &e) {
		return e
	}
	return Wrap(err, CodeInternal, "内部错误", Hint("请把 trace_id 和日志一起反馈"))
}

// FromErrorEvent 把 P2 SSE error 事件的负载规整成 *Error。
// code/message 已是稳定信封字段，直接透传；空负载兜底为 E_INTERNAL。
func FromErrorEvent(ev *model.QueryEventError) *Error {
	if ev == nil || ev.Code == "" {
		return New(CodeInternal, "引擎返回了未知错误")
	}
	e := New(ev.Code, ev.Message)
	e.Hint = ev.Hint
	e.Retryable = ev.Retryable
	return e
}

// Is 判断错误是否为指定 code。
func Is(err error, code string) bool {
	var e *Error
	if errors.As(err, &e) {
		return e.Code == code
	}
	return false
}

func isRetryable(code string) bool {
	switch code {
	case CodeModelNotReady, CodeLLMRateLimit, CodeLLMTimeout, CodeLLMUpstream, CodeSidecarDown:
		return true
	}
	return false
}

// HTTPStatus 是 code → HTTP 状态码的映射（与 AGENTS.md §5.2 表格一致）。
func HTTPStatus(code string) int {
	switch code {
	case CodeInputInvalid:
		return http.StatusBadRequest
	case CodeInputTooLarge:
		return http.StatusRequestEntityTooLarge
	case CodeInputUnsupported, CodeIngestParseFailed, CodeIngestEncrypted, CodeLLMContextOverflow:
		return http.StatusUnprocessableEntity
	case CodeAuthToken:
		return http.StatusUnauthorized
	case CodeNotFound:
		return http.StatusNotFound
	case CodeConflict, CodeJobCancelled:
		return http.StatusConflict
	case CodeModelNotReady, CodeSidecarDown:
		return http.StatusServiceUnavailable
	case CodeLLMRateLimit:
		return http.StatusTooManyRequests
	case CodeLLMTimeout:
		return http.StatusGatewayTimeout
	case CodeLLMUnauthorized, CodeLLMUpstream:
		return http.StatusBadGateway
	case CodeStorageFull:
		return http.StatusInsufficientStorage
	default:
		return http.StatusInternalServerError
	}
}

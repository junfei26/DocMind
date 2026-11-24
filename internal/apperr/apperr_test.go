package apperr_test

import (
	"errors"
	"fmt"
	"testing"

	"docmind/internal/apperr"
)

func TestFromKeepsCodeAndCause(t *testing.T) {
	base := errors.New("端口被占用")
	err := apperr.Wrap(base, apperr.CodeSidecarDown, "引擎不可用", apperr.Retry())

	got := apperr.From(err)
	if got.Code != apperr.CodeSidecarDown {
		t.Fatalf("code = %s, want %s", got.Code, apperr.CodeSidecarDown)
	}
	if !got.Retryable {
		t.Fatal("E_SIDECAR_DOWN 应该是可重试的")
	}
	if !errors.Is(got, base) {
		t.Fatal("根因应该可以通过 errors.Is 找到")
	}
}

func TestFromUnknownIsInternalWithoutLeak(t *testing.T) {
	err := apperr.From(errors.New("secret path D:\\私人\\合同.pdf"))
	if err.Code != apperr.CodeInternal {
		t.Fatalf("code = %s, want %s", err.Code, apperr.CodeInternal)
	}
	if err.Message == "secret path D:\\私人\\合同.pdf" {
		t.Fatal("未知错误不应该把内部信息当作用户文案")
	}
}

func TestHTTPStatusMapping(t *testing.T) {
	cases := map[string]int{
		apperr.CodeInputInvalid:   400,
		apperr.CodeAuthToken:      401,
		apperr.CodeNotFound:       404,
		apperr.CodeConflict:       409,
		apperr.CodeInputTooLarge:  413,
		apperr.CodeInputUnsupported: 422,
		apperr.CodeLLMRateLimit:   429,
		apperr.CodeSidecarDown:    503,
		apperr.CodeStorageFull:    507,
	}
	for code, want := range cases {
		if got := apperr.HTTPStatus(code); got != want {
			t.Errorf("%s: HTTPStatus = %d, want %d", code, got, want)
		}
	}
}

func TestErrorStringCarriesCode(t *testing.T) {
	err := apperr.New(apperr.CodeInputInvalid, "路径为空")
	if got := err.Error(); got != "E_INPUT_INVALID: 路径为空" {
		t.Fatalf("Error() = %q", got)
	}
	// 前端依赖 "E_XXX: " 前缀把字符串还原成结构化错误
	if prefix := fmt.Sprintf("%s", err)[:16]; prefix != "E_INPUT_INVALID:" {
		t.Fatalf("前缀不符: %q", prefix)
	}
}

package security_test

import (
	"os"
	"path/filepath"
	"testing"

	"docmind/internal/security"
)

func TestWithinAcceptsChildAndRoot(t *testing.T) {
	root := t.TempDir()
	child := filepath.Join(root, "docs", "a.txt")
	if err := os.MkdirAll(filepath.Dir(child), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(child, []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}

	for _, target := range []string{root, child} {
		ok, err := security.Within([]string{root}, target)
		if err != nil {
			t.Fatalf("Within(%q): %v", target, err)
		}
		if !ok {
			t.Fatalf("%q 应该在授权根内", target)
		}
	}
}

func TestWithinRejectsTraversal(t *testing.T) {
	root := t.TempDir()
	outside := t.TempDir()

	// 用 .. 跳出授权根
	target := filepath.Join(root, "..", filepath.Base(outside))
	ok, err := security.Within([]string{root}, target)
	if err != nil {
		t.Fatalf("Within: %v", err)
	}
	if ok {
		t.Fatal("越界路径必须被拒绝")
	}
}

func TestRedactHidesFullPath(t *testing.T) {
	input := filepath.Join("code", "私人", "合同.pdf")
	redacted := security.Redact(input)
	if redacted == input {
		t.Fatal("日志里不应出现完整路径")
	}
	if filepath.Base(redacted) != "合同.pdf" {
		t.Fatalf("应保留文件名，得到 %q", redacted)
	}
}

func TestAbsRejectsEmpty(t *testing.T) {
	if _, err := security.Abs("   "); err == nil {
		t.Fatal("空路径应该报错")
	}
}

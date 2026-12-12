package binding

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReadTextPreviewTruncates(t *testing.T) {
	path := filepath.Join(t.TempDir(), "large.txt")
	if err := os.WriteFile(path, []byte(strings.Repeat("a", previewTextLimit+32)), 0o600); err != nil {
		t.Fatal(err)
	}
	preview, err := readTextPreview(path, "text/plain; charset=utf-8", previewTextLimit+32)
	if err != nil {
		t.Fatal(err)
	}
	if preview.Kind != "text" || !preview.Truncated {
		t.Fatalf("unexpected preview: %+v", preview)
	}
	if len(preview.Text) != previewTextLimit {
		t.Fatalf("text length=%d, want %d", len(preview.Text), previewTextLimit)
	}
}

func TestReadBinaryPreviewReturnsDataURL(t *testing.T) {
	path := filepath.Join(t.TempDir(), "x.png")
	data := []byte{0x89, 'P', 'N', 'G'}
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
	preview, err := readBinaryPreview(path, "image", "image/png", int64(len(data)))
	if err != nil {
		t.Fatal(err)
	}
	if preview.Kind != "image" || !strings.HasPrefix(preview.DataURL, "data:image/png;base64,") {
		t.Fatalf("unexpected preview: %+v", preview)
	}
}

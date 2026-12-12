package binding

import (
	"encoding/base64"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"unicode/utf8"

	"docmind/internal/apperr"
)

const (
	previewTextLimit   = 2 << 20  // 2 MiB
	previewBinaryLimit = 20 << 20 // 20 MiB
)

var previewTextExts = map[string]string{
	".txt":      "text/plain; charset=utf-8",
	".md":       "text/markdown; charset=utf-8",
	".markdown": "text/markdown; charset=utf-8",
	".csv":      "text/csv; charset=utf-8",
	".json":     "application/json; charset=utf-8",
	".log":      "text/plain; charset=utf-8",
	".xml":      "application/xml; charset=utf-8",
	".yaml":     "text/yaml; charset=utf-8",
	".yml":      "text/yaml; charset=utf-8",
	".ini":      "text/plain; charset=utf-8",
	".toml":     "text/plain; charset=utf-8",
	".sql":      "text/plain; charset=utf-8",
	".go":       "text/plain; charset=utf-8",
	".py":       "text/plain; charset=utf-8",
	".js":       "text/plain; charset=utf-8",
	".ts":       "text/plain; charset=utf-8",
	".css":      "text/plain; charset=utf-8",
	".html":     "text/plain; charset=utf-8", // 不渲染，防注入
	".htm":      "text/plain; charset=utf-8",
}

var previewImageExts = map[string]string{
	".png":  "image/png",
	".jpg":  "image/jpeg",
	".jpeg": "image/jpeg",
	".gif":  "image/gif",
	".webp": "image/webp",
	".bmp":  "image/bmp",
}

var previewAudioExts = map[string]string{
	".mp3": "audio/mpeg",
	".wav": "audio/wav",
	".m4a": "audio/mp4",
}

// PreviewData 是内置预览的返回结构；内容只在本机 binding 内流转。
type PreviewData struct {
	Kind      string `json:"kind"` // text | image | pdf | audio | unsupported
	Mime      string `json:"mime"`
	Text      string `json:"text,omitempty"`
	DataURL   string `json:"data_url,omitempty"`
	Size      int64  `json:"size"`
	Truncated bool   `json:"truncated"`
	Message   string `json:"message,omitempty"`
}

// ReadPreview 读取引用文件用于内置预览；只允许已授权根目录内的文件。
func (b *Binding) ReadPreview(path string) (PreviewData, error) {
	abs, err := b.resolvePath(path)
	if err != nil {
		return PreviewData{}, err
	}
	info, err := os.Stat(abs)
	if err != nil {
		return PreviewData{}, apperr.New(apperr.CodeNotFound, "文件已不存在",
			apperr.Hint("文件可能已被移动或删除"))
	}
	if info.IsDir() {
		return PreviewData{}, apperr.New(apperr.CodeInputInvalid, "文件夹不能预览")
	}
	ext := strings.ToLower(filepath.Ext(abs))
	size := info.Size()

	if mime, ok := previewTextExts[ext]; ok {
		return readTextPreview(abs, mime, size)
	}
	if mime, ok := previewImageExts[ext]; ok {
		return readBinaryPreview(abs, "image", mime, size)
	}
	if ext == ".pdf" {
		return readBinaryPreview(abs, "pdf", "application/pdf", size)
	}
	if mime, ok := previewAudioExts[ext]; ok {
		return readBinaryPreview(abs, "audio", mime, size)
	}
	return PreviewData{
		Kind:    "unsupported",
		Size:    size,
		Message: fmt.Sprintf("暂不支持内置预览（%s）。可复制路径后用其他应用打开。", ext),
	}, nil
}

func readTextPreview(path, mime string, size int64) (PreviewData, error) {
	f, err := os.Open(path)
	if err != nil {
		return PreviewData{}, apperr.Wrap(err, apperr.CodeInternal, "读取文件失败")
	}
	defer func() { _ = f.Close() }()

	buf, err := io.ReadAll(io.LimitReader(f, previewTextLimit+1))
	if err != nil {
		return PreviewData{}, apperr.Wrap(err, apperr.CodeInternal, "读取文件失败")
	}
	truncated := len(buf) > previewTextLimit
	if truncated {
		buf = buf[:previewTextLimit]
		for !utf8.Valid(buf) && len(buf) > 0 {
			buf = buf[:len(buf)-1]
		}
	}
	return PreviewData{
		Kind:      "text",
		Mime:      mime,
		Text:      strings.ToValidUTF8(string(buf), "\uFFFD"),
		Size:      size,
		Truncated: truncated,
	}, nil
}

func readBinaryPreview(path, kind, mime string, size int64) (PreviewData, error) {
	if size > previewBinaryLimit {
		return PreviewData{
			Kind:    "unsupported",
			Mime:    mime,
			Size:    size,
			Message: "文件超过 20MB，暂不支持内置预览。",
		}, nil
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return PreviewData{}, apperr.Wrap(err, apperr.CodeInternal, "读取文件失败")
	}
	return PreviewData{
		Kind:    kind,
		Mime:    mime,
		DataURL: "data:" + mime + ";base64," + base64.StdEncoding.EncodeToString(data),
		Size:    size,
	}, nil
}

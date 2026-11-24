//go:build windows

package main

import "golang.org/x/sys/windows/registry"

// webview2RuntimeVersion 读取 WebView2 Evergreen 运行时的版本号；空字符串表示未安装。
// 键位对 32/64 位注册表视图都查一遍，避免 WOW64 重定向踩坑。
func webview2RuntimeVersion() string {
	const clientID = `{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`
	paths := []string{
		`SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\` + clientID,
		`SOFTWARE\Microsoft\EdgeUpdate\Clients\` + clientID,
	}
	roots := []registry.Key{registry.LOCAL_MACHINE, registry.CURRENT_USER}

	for _, root := range roots {
		for _, p := range paths {
			key, err := registry.OpenKey(root, p, registry.QUERY_VALUE)
			if err != nil {
				continue
			}
			version, _, verr := key.GetStringValue("pv")
			_ = key.Close()
			if verr == nil && version != "" {
				return version
			}
		}
	}
	return ""
}

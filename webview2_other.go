//go:build !windows

package main

// webview2RuntimeVersion 在非 Windows 平台上不做检查（本项目只验收 Windows）。
func webview2RuntimeVersion() string { return "n/a" }

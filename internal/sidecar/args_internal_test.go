package sidecar

import (
	"strings"
	"testing"
)

// token 是 base64url，可能以 '-' 开头。裸 "--token" + 值会被 argparse 当成选项，
// 引擎启动即退出（2026-11-27 真实偶发故障）。必须用 --token=<value> 单参数。
func TestBuildSidecarArgsKeepsDashTokenAsValue(t *testing.T) {
	args := buildSidecarArgs(
		execSpec{},
		8765,
		"-dash_token-",
		Options{DataDir: `D:\data\DocMind`, Level: "info"},
	)

	joined := strings.Join(args, " ")
	if !strings.Contains(joined, "--token=-dash_token-") {
		t.Fatalf("token 必须以 --token=<value> 形式传递，实际 argv: %v", args)
	}
	for _, arg := range args {
		if arg == "--token" || arg == "--data-dir" {
			t.Fatalf("不得出现裸选项（其值可能以 '-' 开头被当成选项）: %v", args)
		}
	}
}

// 必备参数不能因为上面的改写而丢失。
func TestBuildSidecarArgsKeepsRequiredFlags(t *testing.T) {
	args := buildSidecarArgs(
		execSpec{args: []string{"--probe"}},
		0,
		"tok",
		Options{DataDir: `D:\d`, Level: "debug"},
	)

	joined := strings.Join(args, " ")
	for _, want := range []string{
		"--probe",
		"--host 127.0.0.1",
		"--port 0",
		"--token=tok",
		`--data-dir=D:\d`,
		"--parent-pid ",
		"--log-level debug",
	} {
		if !strings.Contains(joined, want) {
			t.Fatalf("argv 缺少 %q，实际: %v", want, args)
		}
	}
}

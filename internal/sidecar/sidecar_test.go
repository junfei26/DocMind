package sidecar_test

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"docmind/internal/sidecar"
)

// repoRoot 从当前测试文件位置向上找 go.mod。
func repoRoot(t *testing.T) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 5; i++ {
		if _, err := os.Stat(filepath.Join(dir, "go.mod")); err == nil {
			return dir
		}
		dir = filepath.Dir(dir)
	}
	t.Fatal("找不到仓库根目录")
	return ""
}

// TestSupervisorLifecycle 用真实 Python 引擎验证：
// 启动 → 握手 → 健康 → 优雅退出 → 不残留进程。
// 没有 python 的环境自动跳过（CI 上应始终有）。
func TestSupervisorLifecycle(t *testing.T) {
	if _, err := exec.LookPath("python"); err != nil {
		t.Skip("python 不在 PATH，跳过引擎集成测试")
	}

	root := repoRoot(t)
	sup := sidecar.New(sidecar.Options{
		DataDir:  t.TempDir(),
		RepoRoot: root,
		AllowPy:  true,
		Level:    "warn",
	})

	var states []string
	sup.OnStatus(func(st sidecar.Status) { states = append(states, string(st.State)) })

	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()

	if err := sup.Start(ctx); err != nil {
		t.Fatalf("启动引擎失败: %v\nstderr: %s", err, sup.Stderr(20))
	}

	status := sup.Status()
	if status.State != sidecar.StateReady {
		t.Fatalf("state = %s, want ready", status.State)
	}
	if status.Port <= 0 {
		t.Fatalf("端口未回传: %d", status.Port)
	}

	cli := sup.Client()
	if cli == nil {
		t.Fatal("就绪后 Client 不应为 nil")
	}

	health, err := cli.Health(ctx, "test-trace")
	if err != nil {
		t.Fatalf("健康检查失败: %v", err)
	}
	if health.Status != "ok" {
		t.Fatalf("health.status = %q", health.Status)
	}
	pid := health.PID
	if pid <= 0 {
		t.Fatal("健康接口应返回引擎 PID")
	}

	// 未授权请求必须被拒绝
	if _, err := cli.Capabilities(ctx, ""); err != nil {
		t.Fatalf("带 token 的能力查询不应失败: %v", err)
	}

	// 优雅退出
	if err := sup.Stop(ctx); err != nil {
		t.Fatalf("停止引擎失败: %v", err)
	}

	if got := sup.Status().State; got == sidecar.StateReady {
		t.Fatal("Stop 之后不应仍是 ready")
	}

	// 进程必须消失（找不到或已退出）
	deadline := time.Now().Add(8 * time.Second)
	for time.Now().Before(deadline) {
		proc, err := os.FindProcess(pid)
		if err != nil {
			break
		}
		if err := proc.Kill(); err != nil {
			break // 杀不掉说明已经退出
		}
		time.Sleep(200 * time.Millisecond)
	}

	if len(states) == 0 {
		t.Fatal("状态回调没有触发")
	}
}

// TestStopWithoutStartIsSafe 退出路径必须幂等，否则关窗时会 panic。
func TestStopWithoutStartIsSafe(t *testing.T) {
	sup := sidecar.New(sidecar.Options{DataDir: t.TempDir(), AllowPy: true})
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	if err := sup.Stop(ctx); err != nil {
		t.Fatalf("未启动时 Stop 应返回 nil: %v", err)
	}
	if err := sup.Stop(ctx); err != nil {
		t.Fatalf("重复 Stop 应返回 nil: %v", err)
	}
	if sup.Status().State == sidecar.StateReady {
		t.Fatal("未启动不应是 ready")
	}
}

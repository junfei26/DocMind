//go:build !windows

package sidecar

import (
	"os"
	"syscall"
)

func sysProcAttr() *syscall.SysProcAttr { return nil }

// jobObject 在非 Windows 平台是空实现；靠父进程监控兜底。
type jobObject struct{}

func newJobObject() (*jobObject, error) { return &jobObject{}, nil }

func (j *jobObject) Assign(p *os.Process) error { return nil }

func (j *jobObject) Close() error { return nil }

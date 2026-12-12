//go:build windows

package binding

import (
	"fmt"
	"os/exec"
	"runtime"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	swShowNormal            = 1
	coinitApartmentThreaded = 0x2
	rpcEChangedMode         = 0x80010106
	oaifAllowRegistration   = 0x1
	oaifExec                = 0x4
)

var (
	shell32 = windows.NewLazySystemDLL("shell32.dll")
	ole32   = windows.NewLazySystemDLL("ole32.dll")

	procShellExecuteW    = shell32.NewProc("ShellExecuteW")
	procSHOpenWithDialog = shell32.NewProc("SHOpenWithDialog")
	procCoInitializeEx   = ole32.NewProc("CoInitializeEx")
	procCoUninitialize   = ole32.NewProc("CoUninitialize")
)

// openasInfo 对应 Windows OPENASINFO；x64 下两个指针 + DWORD 共 24 字节。
type openasInfo struct {
	file  *uint16
	class *uint16
	flags uint32
	_     uint32
}

// shellOpen 用 Windows Shell 打开文件；openAs=true 时弹出“打开方式”选择框。
func shellOpen(path string, openAs bool) error {
	if openAs {
		if err := showOpenWithDialog(path); err == nil {
			return nil
		}
		// 旧系统/无 SHOpenWithDialog 时回退传统入口。
		if err := startDetached("OpenWith.exe", path); err == nil {
			return nil
		}
		return shellExecute(path, "openas")
	}
	if err := shellExecute(path, "open"); err == nil {
		return nil
	}
	// AppX 默认应用在部分进程里激活被拒绝；交给已是普通权限的 Explorer 处理。
	return startDetached("explorer.exe", path)
}

// showOpenWithDialog 调用 Windows 的“打开方式”选择框。
func showOpenWithDialog(path string) error {
	// SHOpenWithDialog 要求调用线程初始化 COM；绑定线程未必已初始化。
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	hrInit, _, _ := procCoInitializeEx.Call(0, coinitApartmentThreaded)
	if hrInit == 0 {
		defer func() { _, _, _ = procCoUninitialize.Call() }()
	} else if hrInit != 1 && hrInit != rpcEChangedMode {
		return fmt.Errorf("CoInitializeEx 失败（0x%x）", uint32(hrInit))
	}

	filePtr, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return err
	}
	info := openasInfo{
		file:  filePtr,
		flags: oaifAllowRegistration | oaifExec,
	}
	hr, _, _ := procSHOpenWithDialog.Call(0, uintptr(unsafe.Pointer(&info)))
	if hr != 0 {
		return fmt.Errorf("SHOpenWithDialog 失败（0x%x）", uint32(hr))
	}
	return nil
}

func startDetached(name string, args ...string) error {
	cmd := exec.Command(name, args...)
	if err := cmd.Start(); err != nil {
		return err
	}
	go func() { _ = cmd.Wait() }()
	return nil
}

func shellExecute(path, verb string) error {
	verbPtr, err := windows.UTF16PtrFromString(verb)
	if err != nil {
		return err
	}
	pathPtr, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return err
	}
	ret, _, callErr := procShellExecuteW.Call(
		0,
		uintptr(unsafe.Pointer(verbPtr)),
		uintptr(unsafe.Pointer(pathPtr)),
		0,
		0,
		swShowNormal,
	)
	if ret <= 32 {
		return fmt.Errorf("ShellExecuteW(%s) 失败（code %d）：%v", verb, ret, callErr)
	}
	return nil
}

// shellReveal 在资源管理器中选中文件。Explorer 要求 “/select,” 与路径分成两个参数；
// 拼成一个 “/select,<path>” 会被静默忽略。
func shellReveal(path string) error {
	cmd := exec.Command("explorer.exe", "/select,", path)
	if err := cmd.Start(); err != nil {
		return err
	}
	go func() { _ = cmd.Wait() }()
	return nil
}

// shellExecuteApplication 用 Shell 启动指定 exe，参数为文件路径；避免子进程继承隐藏窗口。
func shellExecuteApplication(app, file string) error {
	appPtr, err := windows.UTF16PtrFromString(app)
	if err != nil {
		return err
	}
	params, err := windows.UTF16PtrFromString(`"` + file + `"`)
	if err != nil {
		return err
	}
	verb, err := windows.UTF16PtrFromString("open")
	if err != nil {
		return err
	}
	ret, _, callErr := procShellExecuteW.Call(
		0,
		uintptr(unsafe.Pointer(verb)),
		uintptr(unsafe.Pointer(appPtr)),
		uintptr(unsafe.Pointer(params)),
		0,
		swShowNormal,
	)
	if ret <= 32 {
		return fmt.Errorf("ShellExecuteW(app) 失败（code %d）：%v", ret, callErr)
	}
	return nil
}

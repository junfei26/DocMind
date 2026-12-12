//go:build windows

package binding

import (
	"fmt"
	"os/exec"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	swShowNormal            = 1
	coinitApartmentThreaded = 0x2
	rpcEChangedMode         = 0x80010106
)

var (
	shell32 = windows.NewLazySystemDLL("shell32.dll")
	ole32   = windows.NewLazySystemDLL("ole32.dll")

	procShellExecuteW              = shell32.NewProc("ShellExecuteW")
	procSHParseDisplayName         = shell32.NewProc("SHParseDisplayName")
	procSHOpenFolderAndSelectItems = shell32.NewProc("SHOpenFolderAndSelectItems")
	procCoInitializeEx             = ole32.NewProc("CoInitializeEx")
	procCoUninitialize             = ole32.NewProc("CoUninitialize")
	procCoTaskMemFree              = ole32.NewProc("CoTaskMemFree")
)

// shellOpen 用 Windows Shell 打开文件；openAs=true 时弹出“打开方式”选择框。
func shellOpen(path string, openAs bool) error {
	if openAs {
		// OpenWith.exe 是 Windows 自带的“打开方式”选择器；
		// 提权进程直接 Set 默认应用可能失败，因此再回退旧入口。
		if err := startDetached("OpenWith.exe", path); err == nil {
			return nil
		}
		if err := startDetached("rundll32.exe", "shell32.dll,OpenAs_RunDLL", path); err == nil {
			return nil
		}
		return shellExecute(path, "openas")
	}
	if err := shellExecute(path, "open"); err == nil {
		return nil
	}
	// AppX 默认应用在管理员进程里激活常被拒绝；交给已是普通权限的 Explorer 处理。
	return startDetached("explorer.exe", path)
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

// shellReveal 在资源管理器中选中文件；优先用 SHOpenFolderAndSelectItems，失败回退 explorer。
func shellReveal(path string) error {
	if err := revealViaShell(path); err == nil {
		return nil
	}
	cmd := exec.Command("explorer.exe", "/select,"+path)
	if err := cmd.Start(); err != nil {
		return err
	}
	go func() { _ = cmd.Wait() }()
	return nil
}
func revealViaShell(path string) error {
	// SHParseDisplayName/SHOpenFolderAndSelectItems 需要 COM。
	hr, _, _ := procCoInitializeEx.Call(0, coinitApartmentThreaded)
	if hr == 0 {
		defer func() { _, _, _ = procCoUninitialize.Call() }()
	}
	if hr != 0 && hr != 1 && hr != rpcEChangedMode {
		return fmt.Errorf("CoInitializeEx 失败（0x%x）", uint32(hr))
	}

	pathPtr, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return err
	}
	var pidl uintptr
	hr, _, _ = procSHParseDisplayName.Call(
		uintptr(unsafe.Pointer(pathPtr)),
		0,
		uintptr(unsafe.Pointer(&pidl)),
		0,
		0,
	)
	if hr != 0 || pidl == 0 {
		return fmt.Errorf("SHParseDisplayName 失败（0x%x）", uint32(hr))
	}
	defer func() { _, _, _ = procCoTaskMemFree.Call(pidl) }()

	hr, _, _ = procSHOpenFolderAndSelectItems.Call(pidl, 0, 0, 0)
	if hr != 0 {
		return fmt.Errorf("SHOpenFolderAndSelectItems 失败（0x%x）", uint32(hr))
	}
	return nil
}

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
		// OpenAs_RunDLL 是 Windows 自带的“打开方式”入口；Start 后不阻塞 UI。
		cmd := exec.Command("rundll32.exe", "shell32.dll,OpenAs_RunDLL", path)
		if err := cmd.Start(); err == nil {
			go func() { _ = cmd.Wait() }()
			return nil
		}
		// 极少数环境没有 rundll32 时退回 ShellExecute 的 openas 谓词。
		return shellExecute(path, "openas")
	}
	return shellExecute(path, "open")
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

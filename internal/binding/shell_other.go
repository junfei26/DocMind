//go:build !windows

package binding

import "fmt"

func shellOpen(string, bool) error {
	return fmt.Errorf("打开文件仅支持 Windows")
}

func shellReveal(string) error {
	return fmt.Errorf("定位文件仅支持 Windows")
}

func shellExecuteApplication(string, string) error {
	return fmt.Errorf("指定应用打开仅支持 Windows")
}

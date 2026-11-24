"""父进程监控：P1 消失后自杀，避免孤儿进程（AGENTS.md §6.4）。"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable

_INFINITE = 0xFFFFFFFF


def watch(parent_pid: int, on_exit: Callable[[], None]) -> None:
    """在后台线程里等待父进程退出，然后回调 on_exit。"""
    if parent_pid <= 0:
        return
    thread = threading.Thread(target=_watch_loop, args=(parent_pid, on_exit), daemon=True)
    thread.start()


def _watch_loop(parent_pid: int, on_exit: Callable[[], None]) -> None:
    if sys.platform == "win32":
        _watch_windows(parent_pid, on_exit)
    else:
        _watch_posix(parent_pid, on_exit)


def _watch_windows(parent_pid: int, on_exit: Callable[[], None]) -> None:
    import ctypes
    from ctypes import wintypes

    synchronize = 0x00100000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

    handle = kernel32.OpenProcess(synchronize, False, parent_pid)
    if not handle:
        # 打不开句柄说明父进程已经没了。
        on_exit()
        return
    try:
        while True:
            rc = kernel32.WaitForSingleObject(handle, 2000)
            if rc == 0:  # WAIT_OBJECT_0：父进程已退出
                on_exit()
                return
            if rc != 0x102:  # WAIT_TIMEOUT 之外的状态视为异常，保守退出
                on_exit()
                return
    finally:
        kernel32.CloseHandle(handle)


def _watch_posix(parent_pid: int, on_exit: Callable[[], None]) -> None:
    while True:
        time.sleep(5)
        try:
            os.kill(parent_pid, 0)
        except OSError:
            on_exit()
            return

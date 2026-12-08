"""测量：发送 Ctrl+Win+Shift 后，微信语音输入面板多久才出现。

用途：对比不同按键时长 / 不同注入方式对"调起延迟"的影响。
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.keys import send_combo  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def proc_name(pid: int) -> str:
    PROCESS_QUERY_LIMITED = 0x1000
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, pid)
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return "?"
    finally:
        kernel32.CloseHandle(h)


def snapshot() -> dict:
    """可见窗口快照：hwnd -> (class, title, process)"""
    out = {}

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        n = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, title, n + 1)
        pid = window_pid(hwnd)
        out[hwnd] = (cls.value, title.value, proc_name(pid))
        return True

    user32.EnumWindows(CB(cb), 0)
    return out


def wechat_windows() -> dict:
    return {
        h: v for h, v in snapshot().items() if v[2].lower().startswith(("weixin", "wechat"))
    }


def measure(label: str, hold: float, repeat: int = 3) -> None:
    for i in range(repeat):
        before = snapshot()
        t0 = time.perf_counter()
        send_combo(["ctrl", "win", "shift"], hold=hold)
        appeared = None
        deadline = t0 + 8.0
        while time.perf_counter() < deadline:
            new = {h for h in snapshot() if h not in before}
            if new:
                appeared = time.perf_counter() - t0
                info = snapshot()
                detail = [info[h] for h in new][:2]
                print(f"  [{label} #{i + 1}] 新窗口 {appeared * 1000:.0f} ms  {detail}")
                break
            time.sleep(0.05)
        if appeared is None:
            print(f"  [{label} #{i + 1}] 8 秒内没有新窗口（可能没触发）")
        time.sleep(0.8)
        # 再发一次关掉，避免面板堆着
        send_combo(["ctrl", "win", "shift"], hold=hold)
        time.sleep(1.2)


if __name__ == "__main__":
    print("微信相关窗口（触发前）：")
    for h, v in wechat_windows().items():
        print(f"  {h}  {v[0]!r}  {v[1]!r}")
    print()

    print("=== hold=40ms ===")
    measure("40ms", 0.040, repeat=2)
    print("=== hold=120ms ===")
    measure("120ms", 0.120, repeat=2)
    print("=== hold=200ms ===")
    measure("200ms", 0.200, repeat=2)

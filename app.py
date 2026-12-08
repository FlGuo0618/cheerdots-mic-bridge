"""Cheerdots 麦克风桥 —— 图形界面入口。

便携设计：config.json / bridge.log 都放在 exe 同目录，
所以整个程序可以扔在 U 盘里，插到别的电脑双击就用（首次需要装一次虚拟声卡）。
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import warnings
from pathlib import Path
from tkinter import messagebox, ttk

import sounddevice as sd

from bridge import Bridge
from core.paths import APP_DIR, LOG_PATH, load_config, res_dir

warnings.filterwarnings("ignore", category=UserWarning)

APP_NAME = "Cheerdots 麦克风桥"
VERSION = "1.0.4"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "CheerdotsMicBridge"

log = logging.getLogger("app")


# ---------------- 单实例 ----------------
def acquire_single_instance() -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\CheerdotsMicBridge_v1")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return False
    globals()["_mutex_handle"] = handle
    return True


# ---------------- 开机自启 ----------------
def autostart_command() -> str:
    target = sys.executable if getattr(sys, "frozen", False) else str(APP_DIR / "run.bat")
    return f'"{target}"'


def autostart_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enable: bool) -> None:
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enable:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


# ---------------- 设备检测 ----------------
def drive_is_removable(path: Path) -> bool:
    """判断程序是否在可移动磁盘（U 盘）上，用于提示开机自启会失效。"""
    try:
        drive = os.path.splitdrive(str(path))[0] + "\\"
        return ctypes.windll.kernel32.GetDriveTypeW(drive) == 2  # DRIVE_REMOVABLE
    except Exception:  # noqa: BLE001
        return False


def find_cable() -> bool:
    try:
        names = [d["name"] for d in sd.query_devices()]
    except Exception:  # noqa: BLE001
        return False
    return any("CABLE Input" in n for n in names) and any(
        "CABLE Output" in n for n in names
    )


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.bridge: Bridge | None = None
        self._mic_name = "—"
        self._mic_ts = 0.0
        self.suspended = False
        self.tray = None

        self.title(f"{APP_NAME} v{VERSION}")
        self.geometry("500x440")
        self.minsize(470, 410)
        self._set_icon()

        log.info("构造界面…");
        self._build_ui()
        log.info("界面构造完成")
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        if not find_cable():
            self.banner.configure(
                text="⚠ 没检测到虚拟声卡（VB-CABLE）\n点击右侧按钮安装，装完必须重启电脑",
                foreground="#b00020",
            )
            self.btn_install.pack(side="right")

        log.info("启动核心…")
        self.start_bridge()
        log.info("启动托盘…")
        self._init_tray()
        log.info("开始轮询")
        self.refresh()

    # ---------- 界面 ----------
    def _set_icon(self) -> None:
        for name in ("assets/icon.ico", "icon.ico"):
            path = res_dir() / name
            if path.exists():
                try:
                    self.iconbitmap(default=str(path))
                except Exception:  # noqa: BLE001
                    pass
                return

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        font = ("Microsoft YaHei UI", 9)
        style.configure("TLabel", font=font)
        style.configure("TCheckbutton", font=font)
        style.configure("TButton", font=font)
        style.configure("Big.TLabel", font=("Microsoft YaHei UI", 11, "bold"))

        head = ttk.Frame(self, padding=(16, 14, 16, 6))
        head.pack(fill="x")
        ttk.Label(head, text=APP_NAME, style="Big.TLabel").pack(side="left")
        ttk.Label(head, text=f"v{VERSION}").pack(side="left", padx=(6, 0))

        self.banner = ttk.Label(self, padding=(16, 0, 16, 8), wraplength=420)
        self.banner.pack(fill="x")

        card = ttk.LabelFrame(self, text=" 状态 ", padding=(12, 8))
        card.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        self.v_link = ttk.Label(card, text="—", wraplength=320, justify="left")
        self.v_mic = ttk.Label(card, text="—", wraplength=320, justify="left")
        self.v_official = ttk.Label(card, text="—", wraplength=320, justify="left")
        self.v_action = ttk.Label(card, text="—", wraplength=320, justify="left")
        for i, (label, widget) in enumerate(
            [
                ("鼠标连接", self.v_link),
                ("默认录音设备", self.v_mic),
                ("官方程序", self.v_official),
                ("最近动作", self.v_action),
            ]
        ):
            ttk.Label(card, text=label, foreground="#666").grid(
                row=i, column=0, sticky="w", pady=4
            )
            widget.grid(row=i, column=1, sticky="w", padx=(14, 0), pady=4)

        opts = ttk.Frame(self, padding=(16, 0, 16, 6))
        opts.pack(fill="x")
        self.var_auto = tk.BooleanVar(value=autostart_enabled())
        self.chk_auto = ttk.Checkbutton(
            opts, text="开机自启", variable=self.var_auto, command=self.on_autostart
        )
        self.chk_auto.pack(side="left")

        btns = ttk.Frame(self, padding=(16, 4, 16, 12))
        btns.pack(fill="x")
        self.btn_toggle = ttk.Button(btns, text="暂停", width=10, command=self.on_toggle)
        self.btn_toggle.pack(side="left")
        ttk.Button(btns, text="查看日志", width=10, command=self.show_log).pack(
            side="left", padx=8
        )
        ttk.Button(btns, text="退出", width=8, command=self.quit_app).pack(side="right")
        self.btn_install = ttk.Button(
            btns, text="安装虚拟声卡", width=13, command=self.install_cable
        )

        self.statusbar = ttk.Label(
            self, text="就绪", padding=(16, 0, 16, 8), foreground="#666"
        )
        self.statusbar.pack(fill="x", side="bottom")

    # ---------- 业务 ----------
    def start_bridge(self) -> None:
        try:
            self.bridge = Bridge(self.cfg)
            self.bridge.start()
        except Exception as exc:  # noqa: BLE001
            self.bridge = None
            messagebox.showerror(APP_NAME, f"启动失败：{exc}")

    def refresh(self) -> None:
        b = self.bridge
        if b is None:
            self.v_link.configure(text="未运行", foreground="#b00020")
        else:
            if self.suspended:
                self.v_link.configure(text="⏸ 已暂停（不占用蓝牙）", foreground="#666")
            elif b.ble.connected:
                self.v_link.configure(text="● 已连接", foreground="#0a7d32")
            elif b.ble.paused:
                self.v_link.configure(text="○ 已让路（官方程序占用）", foreground="#b26a00")
            else:
                self.v_link.configure(text="○ 连接中…", foreground="#b26a00")
            now = time.monotonic()
            if now - self._mic_ts > 5.0:
                self._mic_ts = now
                try:
                    _, mic = b.switcher.current_capture()
                    self._mic_name = (mic or "—").split(" on ")[0]
                except Exception:  # noqa: BLE001
                    self._mic_name = "—"
            self.v_mic.configure(text=self._mic_name)
            self.v_official.configure(
                text="运行中（本程序已让路）" if b._vendor_running else "未运行",
                foreground="#b26a00" if b._vendor_running else "#0a7d32",
            )
            self.v_action.configure(text=b.last_action or "—")
            self.btn_toggle.configure(text="恢复" if self.suspended else "暂停")
        self.after(600, self.refresh)

    def on_toggle(self) -> None:
        if self.bridge is None:
            return
        if self.suspended:
            self.bridge.ble.resume()
            self.suspended = False
            self.statusbar.configure(text="已恢复监听")
        else:
            self.bridge.ble.pause()
            self.suspended = True
            self.statusbar.configure(text="已暂停（不占用蓝牙）")

    def on_autostart(self) -> None:
        enable = self.var_auto.get()
        try:
            set_autostart(enable)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"设置开机自启失败：{exc}")
            self.var_auto.set(not enable)
            return
        tip = "已设置开机自启" if enable else "已取消开机自启"
        if enable and not getattr(sys, "frozen", False):
            tip += "（源码模式，指向 run.bat）"
        if enable and drive_is_removable(APP_DIR):
            messagebox.showwarning(
                APP_NAME,
                "当前程序在可移动磁盘上。\nU 盘盘符变化后开机自启会失效，"
                "建议拷到固定硬盘再用开机自启。",
            )
        self.statusbar.configure(text=tip)

    def install_cable(self) -> None:
        exe = res_dir() / "vendor" / "VBCABLE46" / "VBCABLE_Setup_x64.exe"
        if not exe.exists():
            messagebox.showwarning(
                APP_NAME,
                "安装包不在程序目录里。\n请手动安装 VB-CABLE 后重启。",
            )
            return
        try:
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", str(exe), None, str(exe.parent), 1
            )
            self.statusbar.configure(text="安装程序已启动，装完请重启电脑")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"启动安装程序失败：{exc}")

    def show_log(self) -> None:
        win = tk.Toplevel(self)
        win.title("运行日志")
        win.geometry("760x460")
        text = tk.Text(win, wrap="none", font=("Consolas", 9))
        text.pack(fill="both", expand=True)
        try:
            content = LOG_PATH.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            content = "（还没有日志）"
        text.insert("1.0", "\n".join(content.splitlines()[-800:]))
        text.see("end")

    # ---------- 托盘 ----------
    def _init_tray(self) -> None:
        try:
            import pystray
            from PIL import Image
        except Exception:  # noqa: BLE001
            return
        icon_path = res_dir() / "assets" / "icon.png"
        if not icon_path.exists():
            return
        image = Image.open(icon_path)
        menu = pystray.Menu(
            pystray.MenuItem("显示主界面", lambda *_: self.after(0, self.show_window), default=True),
            pystray.MenuItem("暂停 / 恢复", lambda *_: self.after(0, self.on_toggle)),
            pystray.MenuItem("退出", lambda *_: self.after(0, self.quit_app)),
        )
        self.tray = pystray.Icon("cheerdots_mic", image, APP_NAME, menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def hide_to_tray(self) -> None:
        if self.tray is not None:
            self.withdraw()
            self.statusbar.configure(text="已最小化到托盘")
        else:
            self.quit_app()

    def show_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def quit_app(self) -> None:
        log.info("收到退出请求")
        try:
            if self.bridge is not None:
                self.bridge.stop()
        finally:
            if self.tray is not None:
                try:
                    self.tray.stop()
                except Exception:  # noqa: BLE001
                    pass
            self.destroy()


def _setup_stdio() -> None:
    """打包成无控制台程序后 sys.stdout/stderr 是 None，
    任何往 stderr 写日志的代码都会静默崩溃。统一重定向到文件。"""
    if not getattr(sys, "frozen", False):
        return
    try:
        fh = open(APP_DIR / "runtime.log", "w", buffering=1, encoding="utf-8")
        sys.stdout = fh
        sys.stderr = fh
        import faulthandler

        faulthandler.enable(file=fh)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    _setup_stdio()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-5s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8")],
    )

    crash = APP_DIR / "crash.log"

    def dump(exc_type, exc, tb):
        import traceback

        with open(crash, "a", encoding="utf-8") as fh:
            fh.write("\n=== 未捕获异常 ===\n")
            traceback.print_exception(exc_type, exc, tb, file=fh)

    sys.excepthook = dump
    log.info("启动 %s v%s（%s）", APP_NAME, VERSION, APP_DIR)

    if not acquire_single_instance():
        log.info("已有实例在运行，退出")
        root = tk.Tk()
        root.withdraw()
        messagebox.showwarning(APP_NAME, "程序已经在运行了（见右下角托盘）。")
        root.destroy()
        return 0
    try:
        app = App()
        log.info("界面已就绪，进入消息循环")
        app.mainloop()
    except Exception:
        import traceback

        with open(crash, "a", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

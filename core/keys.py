"""Windows 按键注入：发送 Ctrl+Win / Ctrl+Win+Shift 等组合键给微信语音输入。

用 SendInput 走真实的输入通道，微信注册的全局热键（RegisterHotKey）能收到。
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

VK = {
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,      # 左 Win
    "lwin": 0x5B,
    "rwin": 0x5C,
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT


def _key_input(vk: int, up: bool) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in (VK["win"], VK["lwin"], VK["rwin"]):
        flags |= KEYEVENTF_EXTENDEDKEY
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=None)
    return item


def _send(vk_list: list[int]) -> None:
    arr = (INPUT * len(vk_list))(*vk_list)
    sent = user32.SendInput(len(vk_list), arr, ctypes.sizeof(INPUT))
    if sent != len(vk_list):
        raise ctypes.WinError(ctypes.get_last_error())


def parse_chord(text: str) -> list[str]:
    """'ctrl+win+shift' -> ['ctrl','win','shift']"""
    return [p.strip().lower() for p in text.split("+") if p.strip()]


def send_combo(keys: list[str], hold: float = 0.03) -> None:
    """按顺序按下再逆序松开，模拟一次真实按键。"""
    vks = [VK[k] for k in keys]
    _send([_key_input(v, False) for v in vks])
    time.sleep(hold)
    _send([_key_input(v, True) for v in reversed(vks)])


def send_combo_text(text: str, hold: float = 0.03) -> None:
    send_combo(parse_chord(text), hold=hold)

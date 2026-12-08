"""路径与默认配置：源码运行与打包成 exe 后都能正确找到同级目录。"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def app_dir() -> Path:
    """exe 所在目录（便携优先），源码运行时是项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def res_dir() -> Path:
    """打包后随 exe 解包出来的资源目录。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


APP_DIR = app_dir()
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "bridge.log"

DEFAULT_CONFIG: dict = {
    "address": "AA:BB:CC:DD:EE:FF",
    "cable_device": "CABLE Input",
    "cable_capture_device": "CABLE Output",
    "pc_mic_device": "Microphone Array",
    "toggle_chord": "ctrl+win+shift",
    "key_hold_ms": 40,
    "confirm_ms": 0,
    "hangover_ms": 700,
    "max_record_seconds": 180,
    "delay_ms": 0,
    "tail_ms": 450,
    "vendor_processes": ["Cheerdots.exe"],
    "yield_to_vendor": True,
    "priority": "vendor",
    "dump_packets": False,
}


def load_config() -> dict:
    """读配置；不存在就用默认值建一份，保证便携可用。"""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(
            json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return dict(DEFAULT_CONFIG)
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_CONFIG)
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    return merged

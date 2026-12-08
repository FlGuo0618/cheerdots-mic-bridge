"""按需音频：只在真正录音的那几秒占用设备。

设计原则（对应"任何时候都要收得到音"）：
  - 空闲：Python **不打开任何麦克风**，不占用、不显示麦克风图标；
    系统默认录音设备保持为物理麦克风，键盘 Ctrl+Win 照常可用。
  - 录音：打开虚拟声卡输出流 → 把系统默认录音设备临时切到 CABLE Output
    → 微信输入法开录时自然就吃到鼠标麦克风 → 结束后切回物理麦克风。
  - 任何异常退出：启动时与退出时都会把默认设备恢复成物理麦克风，
    绝不让默认设备停在虚拟声卡上（那会导致系统"收不到音"）。
"""
from __future__ import annotations

import collections
import threading
import time

import numpy as np
import sounddevice as sd
from pycaw.constants import EDataFlow, ERole
from pycaw.utils import AudioUtilities

RATE = 16000
CAPTURE_ROLES = [ERole.eConsole, ERole.eMultimedia, ERole.eCommunications]


def list_devices() -> str:
    lines = []
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] or dev["max_output_channels"]:
            lines.append(
                f"{idx:3d}  in={dev['max_input_channels']} out={dev['max_output_channels']}"
                f"  {dev['name']}"
            )
    return "\n".join(lines)


def find_device_index(kind: str, needle: str) -> int:
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    for idx, dev in enumerate(sd.query_devices()):
        if dev[key] > 0 and needle.lower() in dev["name"].lower():
            return idx
    raise RuntimeError(f"找不到{kind}设备: {needle}")


class DeviceSwitcher:
    """枚举 / 读取 / 设置系统默认录音设备。

    GetAllDevices() 在这类机器上要 700~800 ms，绝不能每次录音都调一遍——
    那会直接把发键时间推迟一秒。所以设备 ID 解析后缓存。
    """

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str], str] = {}

    def _all(self):
        return AudioUtilities.GetAllDevices()

    def find_id(self, needle: str, kind: str = "capture") -> str | None:
        key = (needle.lower(), kind)
        if key in self._cache:
            return self._cache[key]
        found = self._find_id_uncached(needle, kind)
        if found:
            self._cache[key] = found
        return found

    def _find_id_uncached(self, needle: str, kind: str) -> str | None:
        needle = needle.lower()
        for dev in self._all():
            name = dev.FriendlyName or ""
            if needle not in name.lower():
                continue
            is_capture = "Output" in name or "Microphone" in name or "麦克风" in name
            if kind == "capture" and not is_capture:
                continue
            return dev.id
        return None

    def name_of(self, dev_id: str) -> str:
        for dev in self._all():
            if dev.id == dev_id:
                return dev.FriendlyName or ""
        return ""

    def current_capture(self) -> tuple[str | None, str]:
        """返回 (设备 id, 设备名)。用枚举器读，比 GetMicrophone() 稳。"""
        try:
            enum = AudioUtilities.GetDeviceEnumerator()
            raw = enum.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, 0)
            dev = AudioUtilities.CreateDevice(raw)
            return dev.id, dev.FriendlyName or ""
        except Exception:  # noqa: BLE001
            return None, ""

    def set_capture(self, dev_id: str) -> None:
        AudioUtilities.SetDefaultDevice(dev_id, roles=CAPTURE_ROLES)

    def prewarm(self, *specs: tuple[str, str]) -> None:
        """启动时把常用设备 ID 先解析好，录音时零枚举。"""
        for needle, kind in specs:
            dev_id = self.find_id(needle, kind)
            if dev_id is None:
                self._cache.pop((needle.lower(), kind), None)

    def restore_physical(self, physical_name: str) -> str:
        """把默认录音设备恢复成物理麦克风，返回结果描述。"""
        dev_id = self.find_id(physical_name, kind="capture")
        if not dev_id:
            return f"未找到物理麦克风 {physical_name!r}，跳过恢复"
        self.set_capture(dev_id)
        return f"默认录音设备已恢复为 {physical_name!r}"


class MouseMicSink:
    """只在录音期间打开的虚拟麦克风输出流（带延迟线，避免开头被吞）。"""

    def __init__(self, cable_name: str, delay_ms: int = 200) -> None:
        self.cable_name = cable_name
        self.delay_samples = int(RATE * delay_ms / 1000)
        self._stream: sd.OutputStream | None = None
        self._buf: collections.deque[np.ndarray] = collections.deque()
        self._buffered = 0
        self._lock = threading.Lock()
        self.index = find_device_index("output", cable_name)

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        """预先打开输出流并保持（预热虚拟声卡端点，避免录音时冷启动拖慢微信）。"""
        with self._lock:
            if self._stream is not None:
                return
            self._buf.clear()
            self._buffered = 0
            self._stream = sd.OutputStream(
                device=self.index,
                samplerate=RATE,
                channels=1,
                dtype="float32",
                blocksize=160,
            )
            self._stream.start()

    def begin(self) -> None:
        """开始一次录音：清空残余缓冲。"""
        self.open()
        with self._lock:
            self._buf.clear()
            self._buffered = 0

    def write(self, pcm: np.ndarray) -> None:
        """写入鼠标麦克风 PCM；前 delay_ms 毫秒先攒着，之后按延迟连续输出。"""
        with self._lock:
            if self._stream is None:
                return
            self._buf.append(pcm)
            self._buffered += len(pcm)
            # 一直保持 delay_samples 的存量，超出的部分按序吐出去
            while self._buffered - self.delay_samples >= 0 and self._buf:
                head = self._buf[0]
                self._buf.popleft()
                self._buffered -= len(head)
                try:
                    self._stream.write(head.reshape(-1, 1))
                except Exception:  # noqa: BLE001
                    pass

    def end(self, drain: float = 0.4) -> None:
        """结束一次录音：把剩余缓冲放出去，让最后几个字不丢；流保持打开。"""
        deadline = time.monotonic() + drain
        while time.monotonic() < deadline:
            with self._lock:
                if not self._buf or self._stream is None:
                    break
                head = self._buf.popleft()
                self._buffered -= len(head)
                try:
                    self._stream.write(head.reshape(-1, 1))
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(0.02)
        with self._lock:
            self._buf.clear()
            self._buffered = 0

    def close(self) -> None:
        with self._lock:
            if self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                except Exception:  # noqa: BLE001
                    pass
                self._stream = None
            self._buf.clear()
            self._buffered = 0

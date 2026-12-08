"""Cheerdots 2 麦克风桥 —— 把鼠标麦克风变成"按需出现"的一只麦克风。

核心逻辑（按需占用，空闲绝不占麦克风）：
  鼠标开始录音 → 音频包从 BLE 涌来
      → 打开虚拟声卡输出流
      → 把系统默认录音设备临时切到 CABLE Output
      → 发 Ctrl+Win+Shift，微信输入法开录，吃到的就是鼠标麦克风
  鼠标结束录音 → 音频包停止
      → 再发一次 Ctrl+Win+Shift 结束输入、文字上屏
      → 关掉输出流，默认录音设备切回物理麦克风

空闲时 Python 不打开任何麦克风，系统默认设备就是物理麦克风，
所以键盘 Ctrl+Win 语音输入照常可用，右下角也不会一直挂着麦克风占用图标。

官方程序在跑时本程序自动让路（蓝牙被它独占），此时默认设备仍然是物理麦克风，
键盘语音输入不受影响。

三个工程细节：
  1) 状态以**音频流**为准：设备事件码随模式变化（见过 0x21/0x42 两种"开始"），
     音频流才是最可靠的信号。
  2) 250ms 确认期：短按误触不会惊动微信；确认后才开流发键。
  3) 延迟线：音频先攒 200ms 再输出，抵消微信起流延迟，开头一两个字不丢。
"""
from __future__ import annotations

import argparse
import collections
import json
import logging
import signal
import sys
import threading
import time
from pathlib import Path

import numpy as np
import psutil

from core.audio import DeviceSwitcher, MouseMicSink, list_devices
from core.ble import EVT_IDLE, EVT_START, EVT_STOP, CheerdotsBLE
from core.keys import send_combo
from core.paths import APP_DIR, CONFIG_PATH, LOG_PATH, load_config
from core.sbc import SBCCheerdots

log = logging.getLogger("bridge")

IDLE = "idle"
PENDING = "pending"
RECORDING = "recording"


class Bridge:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.decoder = SBCCheerdots()
        self.switcher = DeviceSwitcher()
        self.sink = MouseMicSink(cfg["cable_device"], cfg.get("delay_ms", 200))

        self.physical_mic = cfg.get("pc_mic_device", "Microphone Array")
        self.cable_capture = cfg.get("cable_capture_device", "CABLE Output")

        self.state = IDLE
        self._pending_since = 0.0
        self._started_at = 0.0
        self._last_audio_ts = 0.0
        self._pending_pcm: collections.deque[np.ndarray] = collections.deque()
        self._gen = 0
        self._t_first_packet = 0.0
        self._switched = False
        self.packets = 0
        self.cycles = 0
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._vendor_running = False
        self._last_hint = 0.0
        self.last_action = ""

        self._dump = None
        if cfg.get("dump_packets"):
            self._dump = open(APP_DIR / "packets.bin", "wb")

        self.ble = CheerdotsBLE(
            address=cfg["address"],
            on_event=self.on_event,
            on_audio=self.on_audio,
            on_state=self.on_ble_state,
        )

    def _prewarm_devices(self) -> None:
        """后台解析设备 ID（枚举一次要 2 秒多），别挡着窗口显示。"""
        t0 = time.monotonic()
        try:
            self.switcher.prewarm(
                (self.cable_capture, "capture"),
                (self.physical_mic, "capture"),
                (self.cfg["cable_device"], "output"),
            )
            log.info("设备 ID 已预热（%.0f ms），录音时零枚举", (time.monotonic() - t0) * 1000)
        except Exception as exc:  # noqa: BLE001
            log.error("设备 ID 预热失败: %r", exc)

    # ---------- 安全兜底 ----------
    def ensure_physical_default(self) -> None:
        """启动时如果发现默认设备停在虚拟声卡上（上次异常退出），立刻纠正。"""
        _, name = self.switcher.current_capture()
        if self.cable_capture.split()[0].lower() in name.lower():
            log.warning("默认录音设备当前是 %r，恢复为物理麦克风", name)
            log.info("%s", self.switcher.restore_physical(self.physical_mic))
        else:
            log.info("默认录音设备：%r（正常）", name)

    # ---------- BLE 回调 ----------
    def on_ble_state(self, connected: bool) -> None:
        log.info("鼠标%s", "已连接" if connected else "断开，等待重连…")
        if not connected and self.state != IDLE:
            self._finish("蓝牙断开")

    def on_event(self, evt: int, raw: bytes) -> None:
        if evt in (EVT_STOP, 0x22):
            if self.state == RECORDING:
                self._finish(f"设备事件 0x{evt:02x}")
            elif self.state == PENDING:
                self._cancel()
        elif evt in (EVT_START, 0x21):
            if self.state == IDLE:
                log.info("设备上报开始 0x%02x（按键时刻）", evt)
            else:
                log.debug("开始类事件 0x%02x", evt)
        elif evt != EVT_IDLE:
            log.debug("未识别事件 0x%02x: %s", evt, raw.hex(" "))

    def on_audio(self, pkt: bytes) -> None:
        self.packets += 1
        now = time.monotonic()
        self._last_audio_ts = now
        if self._dump:
            self._dump.write(len(pkt).to_bytes(2, "little") + pkt)

        pcm = self.decoder.decode(pkt)
        with self._lock:
            if self.state == IDLE:
                self.state = PENDING
                self._pending_since = now
                self._t_first_packet = now
                self._pending_pcm.clear()
                log.debug("检测到音频流，进入确认期")
            if self.state == PENDING:
                self._pending_pcm.append(pcm)
                while len(self._pending_pcm) > 200:  # 预滚最多 1 秒
                    self._pending_pcm.popleft()
                return
        self.sink.write(pcm)

    # ---------- 状态机 ----------
    def _commit(self) -> None:
        """确认真实录音：开流 → 切默认设备 → 通知微信开录 → 补喂预滚。"""
        with self._lock:
            if self.state != PENDING:
                return
            self.state = RECORDING
            self._started_at = time.monotonic()
            self._gen += 1
            buffered = list(self._pending_pcm)
            self._pending_pcm.clear()

        try:
            self.sink.begin()
        except Exception as exc:  # noqa: BLE001
            log.error("打开虚拟声卡失败: %r", exc)
            with self._lock:
                self.state = IDLE
            return

        cable_id = self.switcher.find_id(self.cable_capture, kind="capture")
        if cable_id:
            try:
                self.switcher.set_capture(cable_id)
                self._switched = True
            except Exception as exc:  # noqa: BLE001
                log.error("切换默认录音设备失败: %r", exc)
        else:
            log.error("找不到 %r，微信会继续用物理麦克风", self.cable_capture)

        self.cycles += 1
        self.last_action = "正在录音…"
        waited = (time.monotonic() - self._t_first_packet) * 1000
        log.info(
            "▶ 开始录音（首包等待 %.0f ms，预滚 %d ms，默认设备→%s）",
            waited,
            len(buffered) * 5,
            self.cable_capture,
        )
        self._toggle_ime("开始")

        for chunk in buffered:
            self.sink.write(chunk)

    def _finish(self, reason: str) -> None:
        with self._lock:
            if self.state != RECORDING:
                return
            self.state = IDLE
            dur = time.monotonic() - self._started_at
            self._gen += 1
            gen = self._gen

        self.last_action = f"上次录音 {dur:.1f}s"
        log.info("■ 停止（%s，录音 %.1fs）", reason, dur)
        self._toggle_ime("结束")
        threading.Thread(target=self._tail, args=(gen,), daemon=True).start()

    def _tail(self, gen: int) -> None:
        """结束收尾：等微信取完音 → 关流 → 恢复默认设备。"""
        time.sleep(self.cfg.get("tail_ms", 450) / 1000)
        if gen != self._gen:
            return
        self.sink.end()
        if self._switched:
            self._switched = False
            log.info("%s", self.switcher.restore_physical(self.physical_mic))

    def _cancel(self) -> None:
        with self._lock:
            if self.state != PENDING:
                return
            self.state = IDLE
            self._pending_pcm.clear()
        log.debug("确认期内中断，按误触处理，不惊动微信")

    def _toggle_ime(self, tag: str) -> None:
        chord = self.cfg.get("toggle_chord", "ctrl+win+shift")
        try:
            send_combo(chord.split("+"), hold=self.cfg.get("key_hold_ms", 40) / 1000.0)
            log.info("   已发送 %s（%s）", chord.upper(), tag)
        except Exception as exc:  # noqa: BLE001
            log.error("   按键注入失败: %r", exc)

    def monitor(self) -> None:
        confirm = self.cfg.get("confirm_ms", 250) / 1000.0
        hangover = self.cfg.get("hangover_ms", 700) / 1000.0
        limit = self.cfg.get("max_record_seconds", 180)
        next_vendor_check = 0.0
        while not self._stop_evt.is_set():
            time.sleep(0.02)
            now = time.monotonic()
            gap = now - self._last_audio_ts
            state = self.state
            if state == PENDING:
                if gap > 0.25:
                    self._cancel()
                elif now - self._pending_since >= confirm:
                    self._commit()
            elif state == RECORDING:
                short_tap = (now - self._started_at) < 0.7 and gap > 0.30
                if gap > hangover or short_tap:
                    self._finish(f"音频停止 {gap * 1000:.0f}ms")
                elif now - self._started_at > limit:
                    self._finish(f"超过 {limit}s 自动停止")

            if now >= next_vendor_check:
                next_vendor_check = now + 2.0
                self._check_vendor()

    def _check_vendor(self) -> None:
        """官方程序与我们是互斥的。

        priority=bridge（默认）：桥优先，一直占着蓝牙；官方程序会显示"检测不到设备"。
        yield_to_vendor=true   ：反过来，官方一启动桥就让路。
        """
        names = {n.lower() for n in self.cfg.get("vendor_processes", ["Cheerdots.exe"])}
        running = any(
            (p.info.get("name") or "").lower() in names
            for p in psutil.process_iter(["name"])
        )

        if self.cfg.get("yield_to_vendor", False):
            if running and not self._vendor_running:
                self._vendor_running = True
                if self.state != IDLE:
                    self._finish("官方程序启动，先收尾")
                self.ble.pause()
                log.info("检测到官方程序 —— 已让路，暂停占用蓝牙")
            elif not running and self._vendor_running:
                self._vendor_running = False
                self.ble.resume()
                log.info("官方程序已退出 —— 恢复接管蓝牙")
            return

        # 桥优先模式：只做提示，不放开蓝牙
        if running and not self._vendor_running:
            self._vendor_running = True
            log.info("官方程序在运行，但按配置由桥优先占用蓝牙（官方会显示检测不到设备）")
        elif not running and self._vendor_running:
            self._vendor_running = False
            log.info("官方程序已退出")

        # 连不上且官方在跑：多半是官方先连上占着，提示等它退出
        now = time.monotonic()
        if (
            running
            and not self.ble.connected
            and self.ble.last_error
            and now - self._last_hint > 30
        ):
            self._last_hint = now
            log.warning(
                "蓝牙暂时拿不到（官方程序可能已抢连）；退出官方程序后会自动接管"
            )

    # ---------- 生命周期 ----------
    def start(self) -> None:
        self.ensure_physical_default()
        try:
            self.sink.open()  # 预热：保持虚拟声卡端点活跃，录音时不用冷启动
        except Exception as exc:  # noqa: BLE001
            log.error("预热虚拟声卡失败: %r", exc)
        threading.Thread(target=self._prewarm_devices, daemon=True, name="Prewarm").start()
        self._check_vendor()  # 先判断要不要让路，避免无谓的一次连接尝试
        self.ble.start()
        threading.Thread(target=self.monitor, daemon=True, name="Monitor").start()

    def stop(self) -> None:
        self._stop_evt.set()
        self.ble.stop()
        self.sink.close()
        if self._switched:
            self._switched = False
            log.info("%s", self.switcher.restore_physical(self.physical_mic))
        if self._dump:
            self._dump.close()


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-5s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
        ],
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Cheerdots 2 麦克风桥")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--devices", action="store_true", help="列出所有音频设备后退出")
    ap.add_argument("--dump", action="store_true", help="把收到的音频包存成 packets.bin")
    ap.add_argument("--decode", metavar="BIN", help="离线解码 packets.bin 为 out.wav")
    ap.add_argument("--test-keys", action="store_true", help="只发一次切换快捷键，用于排查")
    ap.add_argument(
        "--restore-mic", action="store_true", help="把默认录音设备恢复成物理麦克风后退出"
    )
    args = ap.parse_args()
    setup_logging(args.verbose)

    if args.devices:
        print(list_devices())
        return 0

    if args.decode:
        return decode_dump(Path(args.decode))

    cfg = load_config()
    switch = DeviceSwitcher()

    if args.restore_mic:
        print(switch.restore_physical(cfg.get("pc_mic_device", "Microphone Array")))
        return 0

    if args.test_keys:
        chord = cfg.get("toggle_chord", "ctrl+win+shift")
        log.info("3 秒后发送一次 %s，观察微信语音输入窗口", chord)
        time.sleep(3)
        send_combo(chord.split("+"), 0.04)
        log.info("已发送")
        time.sleep(1)
        return 0

    if args.dump:
        cfg["dump_packets"] = True

    log.info("Cheerdots 麦克风桥启动；鼠标 %s", cfg["address"])
    bridge = Bridge(cfg)
    bridge.start()

    stop_evt = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_evt.set())
    try:
        while not stop_evt.is_set():
            stop_evt.wait(0.5)
    finally:
        log.info("退出…")
        bridge.stop()
    return 0


def decode_dump(path: Path) -> int:
    """离线把采集到的 20 字节包解成 wav，便于和厂商录音对比。"""
    import wave

    dec = SBCCheerdots()
    chunks = []
    with open(path, "rb") as fh:
        while True:
            head = fh.read(2)
            if len(head) < 2:
                break
            n = int.from_bytes(head, "little")
            pkt = fh.read(n)
            if len(pkt) < n:
                break
            chunks.append(dec.decode(pkt))
    pcm = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
    out = path.with_suffix(".wav")
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    print(f"已解码 {dec.frames} 帧 → {out}")
    print(f"CRC 通过 {dec.crc_ok} / 失败 {dec.crc_bad}")
    print(
        f"时长 {len(pcm) / 16000:.2f}s  峰值 {np.abs(pcm).max():.3f}  "
        f"RMS {np.sqrt((pcm ** 2).mean()):.4f}"
    )
    print(f"最后位分配 {dec.last_bits}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

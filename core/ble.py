"""与 Cheerdots 2 (CHP04) 的 BLE 私有服务通信（WinRT 直连，不依赖 bleak）。

bleak 按 MAC 解析设备会报 DeviceNotFound，WinRT 的
BluetoothLEDevice.from_bluetooth_address_async 才能拿到，所以直接用 WinRT。

协议（社区逆向 + 本项目实测）：
  GATT 服务  00010203-0405-0607-0809-0a0b0c0d1910
  2b10  notify  状态/按键：offset 5 为事件字节（0x21 开始/0x22 停止；双击模式 0x42/0x41）
  2b14  notify  20 字节音频包（自定义 SBC）
  2b11  write   初始化命令 0a04a00000

关于"暂停"：只把标志位置位是不够的。WinRT 里只要还持有 service/characteristic
对象引用，GATT 会话就不会释放，设备会继续推音频——表现就是"点了暂停，鼠标麦克风
还能用"。所以断开必须按顺序完整拆除：关通知(CCCD=NONE) → 移除回调 → 释放引用
→ 关闭设备对象。
"""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable

from winrt.windows.devices.bluetooth import BluetoothConnectionStatus, BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue,
    GattWriteOption,
)
from winrt.windows.storage.streams import DataReader, DataWriter

SVC = "00010203-0405-0607-0809-0a0b0c0d1910"
_C = "00010203-0405-0607-0809-0a0b0c0d"
C_STATUS = _C + "2b10"
C_AUDIO = _C + "2b14"
C_CMD = _C + "2b11"

EVT_START = 0x42
EVT_STOP = 0x41
EVT_IDLE = 0x00

log = logging.getLogger("ble")


def addr_to_int(text: str) -> int:
    return int(text.replace(":", "").replace("-", ""), 16)


def buf_bytes(buf) -> bytes:
    if buf is None:
        return b""
    try:
        return bytes(buf)
    except Exception:  # noqa: BLE001
        reader = DataReader.from_buffer(buf)
        return bytes(reader.read_buffer(buf.length))


class CheerdotsBLE:
    def __init__(
        self,
        address: str,
        on_event: Callable[[int, bytes], None] | None = None,
        on_audio: Callable[[bytes], None] | None = None,
        on_state: Callable[[bool], None] | None = None,
    ) -> None:
        self.address = addr_to_int(address)
        self.on_event = on_event or (lambda evt, raw: None)
        self.on_audio = on_audio or (lambda pkt: None)
        self.on_state = on_state or (lambda connected: None)

        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._connected = threading.Event()
        self._enabled = threading.Event()
        self._enabled.set()
        self._device: BluetoothLEDevice | None = None
        self._keepalive: list = []
        self.last_error: str | None = None
        self.packets = 0

    # ---------- 生命周期 ----------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="CheerdotsBLE", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def pause(self) -> None:
        """暂停：下一轮循环会完整断开，并停止重连。"""
        self._enabled.clear()

    def resume(self) -> None:
        self._enabled.set()

    @property
    def paused(self) -> bool:
        return not self._enabled.is_set()

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    # ---------- 回调 ----------
    def _handle_status(self, _sender, args) -> None:
        data = buf_bytes(args.characteristic_value)
        evt = data[5] if len(data) > 5 else None
        log.debug("status %s evt=%s", data.hex(" "), f"0x{evt:02x}" if evt is not None else "?")
        if evt is not None:
            try:
                self.on_event(evt, data)
            except Exception:  # noqa: BLE001
                log.exception("处理状态事件出错")

    def _handle_audio(self, _sender, args) -> None:
        self.packets += 1
        try:
            self.on_audio(buf_bytes(args.characteristic_value))
        except Exception:  # noqa: BLE001
            log.exception("处理音频包出错")

    # ---------- 主循环 ----------
    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main())
        finally:
            loop.close()

    async def _main(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            if not self._enabled.is_set():
                self._set_disconnected()
                await asyncio.sleep(0.3)
                continue
            try:
                await self._session()
                backoff = 1.0
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("连接失败: %s", self.last_error)
            finally:
                self._set_disconnected()
            if self._stop.is_set():
                break
            # 分段睡：一旦恢复（enabled 置位）立刻重连，不用等退避结束
            deadline = asyncio.get_running_loop().time() + backoff
            while (
                not self._stop.is_set()
                and not self._enabled.is_set()
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.1)
            backoff = min(backoff * 1.6, 10.0)

    def _set_disconnected(self) -> None:
        if self._connected.is_set():
            self._connected.clear()
            self.on_state(False)

    async def _session(self) -> None:
        """一次完整的连接周期：建连 → 订阅 → 工作 → 拆除。"""
        dev = await BluetoothLEDevice.from_bluetooth_address_async(self.address)
        if dev is None:
            raise RuntimeError("设备不在（未开机或未连蓝牙）")
        self._device = dev

        if dev.connection_status != BluetoothConnectionStatus.CONNECTED:
            await asyncio.sleep(1.2)

        res = await dev.get_gatt_services_async()
        if res.status != 0:
            raise RuntimeError(f"取服务失败 status={res.status}")
        svc = next((s for s in res.services if str(s.uuid).lower() == SVC), None)
        if svc is None:
            raise RuntimeError("没有厂商服务 1910")

        chars = {
            str(c.uuid).lower(): c
            for c in (await svc.get_characteristics_async()).characteristics
        }
        status_ch = chars.get(C_STATUS)
        audio_ch = chars.get(C_AUDIO)
        if status_ch is None or audio_ch is None:
            raise RuntimeError("缺少 2b10 / 2b14（可能被官方程序占用）")

        tokens: dict = {}
        try:
            tokens[status_ch] = status_ch.add_value_changed(self._handle_status)
            tokens[audio_ch] = audio_ch.add_value_changed(self._handle_audio)
            for ch in (status_ch, audio_ch):
                r = (
                    await ch.write_client_characteristic_configuration_descriptor_with_result_async(
                        GattClientCharacteristicConfigurationDescriptorValue.NOTIFY
                    )
                )
                if getattr(r, "status", 0) != 0:
                    log.warning("订阅 %s 失败 status=%s", str(ch.uuid)[-4:], r.status)

            cmd_ch = chars.get(C_CMD)
            if cmd_ch is not None:
                writer = DataWriter()
                writer.write_bytes(bytes.fromhex("0a04a00000"))
                buf = writer.detach_buffer()
                try:
                    await cmd_ch.write_value_with_result_and_option_async(
                        buf, GattWriteOption.WRITE_WITHOUT_RESPONSE
                    )
                except TypeError:
                    await cmd_ch.write_value_with_result_async(buf)

            self._keepalive = [svc, status_ch, audio_ch]
            self._connected.set()
            self.on_state(True)
            log.info("已连接并订阅")

            while not self._stop.is_set() and self._enabled.is_set():
                await asyncio.sleep(0.4)
                if dev.connection_status != BluetoothConnectionStatus.CONNECTED:
                    if self._enabled.is_set():
                        log.warning("蓝牙连接断开")
                    break
            if not self._enabled.is_set():
                log.info("暂停：主动断开蓝牙")
        finally:
            await self._teardown(dev, tokens)

    async def _teardown(self, dev: BluetoothLEDevice, tokens: dict) -> None:
        """完整拆除，确保设备真的停止推流。顺序不能变。"""
        for ch in tokens:
            try:
                await ch.write_client_characteristic_configuration_descriptor_with_result_async(
                    GattClientCharacteristicConfigurationDescriptorValue.NONE
                )
            except Exception:  # noqa: BLE001
                pass
        for ch, token in tokens.items():
            try:
                ch.remove_value_changed(token)
            except Exception:  # noqa: BLE001
                pass
        tokens.clear()
        self._keepalive.clear()
        try:
            dev.close()
        except Exception:  # noqa: BLE001
            pass
        self._device = None
        log.debug("连接已完全释放")

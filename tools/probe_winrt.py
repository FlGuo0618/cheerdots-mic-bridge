"""直接走 WinRT 的抓包探针（不依赖 bleak）。

记录 2b10 全部通知（找单击/双击/长按分别发什么），以及 2b14 音频包的原始字节。
"""
import asyncio
import sys
import time
from pathlib import Path

from winrt.windows.devices.bluetooth import BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue,
    GattWriteOption,
)
from winrt.windows.storage.streams import DataReader, DataWriter

TARGET = 0xD0A52210005F
SVC = "00010203-0405-0607-0809-0a0b0c0d1910"
C_STATUS = "00010203-0405-0607-0809-0a0b0c0d2b10"
C_CMD = "00010203-0405-0607-0809-0a0b0c0d2b11"
C_AUDIO = "00010203-0405-0607-0809-0a0b0c0d2b14"

HERE = Path(__file__).parent
LOG = HERE / "probe2.log"
AUDIO = HERE / "probe_audio2.bin"

T0 = time.monotonic()
_log = open(LOG, "w", encoding="utf-8")
_audio = open(AUDIO, "wb")
count = {"status": 0, "audio": 0}


def log(msg: str) -> None:
    line = f"[{time.monotonic() - T0:7.3f}] {msg}"
    print(line, flush=True)
    _log.write(line + "\n")
    _log.flush()


def buf_bytes(buf) -> bytes:
    if buf is None:
        return b""
    try:
        return bytes(buf)
    except Exception:  # noqa: BLE001
        reader = DataReader.from_buffer(buf)
        return bytes(reader.read_buffer(buf.length))


def on_status(_sender, args) -> None:
    data = buf_bytes(args.characteristic_value)
    count["status"] += 1
    evt = f"evt=0x{data[5]:02x}" if len(data) > 5 else "evt=?"
    log(f"2b10 #{count['status']:<3d} {len(data):3d}B {evt}  {data.hex(' ')}")


def on_audio(_sender, args) -> None:
    data = buf_bytes(args.characteristic_value)
    count["audio"] += 1
    _audio.write(len(data).to_bytes(2, "little") + data)
    if count["audio"] % 20 == 1:
        log(f"2b14 #{count['audio']:<4d} {len(data)}B {data.hex(' ')}")
    else:
        _log.write(f"[{time.monotonic() - T0:7.3f}] 2b14 #{count['audio']} {len(data)}B\n")


async def main() -> None:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0

    log("获取设备对象 ...")
    dev = await BluetoothLEDevice.from_bluetooth_address_async(TARGET)
    if dev is None:
        log("!! 设备不在，确认鼠标开机并连着蓝牙")
        return
    log(f"设备 {dev.name!r} connection_status={dev.connection_status}")

    log("枚举 GATT ...")
    result = await dev.get_gatt_services_async()
    if result.status != 0:
        log(f"!! 取服务失败 status={result.status}（0=成功）")
        return
    svc = None
    for s in result.services:
        if str(s.uuid).lower() == SVC:
            svc = s
    if svc is None:
        log("!! 没找到厂商服务")
        return

    chars = {}
    for ch in (await svc.get_characteristics_async()).characteristics:
        chars[str(ch.uuid).lower()] = ch
    log(f"找到特征: {', '.join(k[-4:] for k in chars)}")
    if C_STATUS not in chars or C_AUDIO not in chars:
        log("!! 缺少 2b10 / 2b14")
        return

    status_ch, audio_ch = chars[C_STATUS], chars[C_AUDIO]
    status_ch.add_value_changed(on_status)
    audio_ch.add_value_changed(on_audio)
    for ch in (status_ch, audio_ch):
        cccd = await ch.write_client_characteristic_configuration_descriptor_with_result_async(
            GattClientCharacteristicConfigurationDescriptorValue.NOTIFY
        )
        log(f"订阅 {str(ch.uuid)[-4:]} -> status={cccd.status}")

    if C_CMD in chars:
        cmd = chars[C_CMD]
        writer = DataWriter()
        writer.write_bytes(bytes.fromhex("0a04a00000"))
        buf = writer.detach_buffer()
        try:
            wr = await cmd.write_value_with_result_and_option_async(
                buf, GattWriteOption.WRITE_WITHOUT_RESPONSE
            )
        except TypeError:
            wr = await cmd.write_value_with_result_async(buf)
        log(f"初始化命令 0a04a00000 -> status={getattr(wr, 'status', wr)}")

    log(f"==== 开始采集 {duration:.0f} 秒 ====")
    try:
        import winsound
        winsound.Beep(1200, 200)
        winsound.Beep(1600, 200)
    except Exception:  # noqa: BLE001
        pass
    start = time.monotonic()
    while time.monotonic() - start < duration:
        await asyncio.sleep(1.0)
        log(f"      ... t+{time.monotonic() - start:4.0f}s  状态帧={count['status']} 音频包={count['audio']}")
    log("==== 采集结束 ====")
    _audio.close()
    _log.close()
    print(f"LOG={LOG}\nAUDIO={AUDIO} packets={count['audio']}")


try:
    asyncio.run(main())
except KeyboardInterrupt:
    pass

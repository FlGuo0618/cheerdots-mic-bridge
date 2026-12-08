"""Cheerdots 2 (CHP04) BLE 探针
目的：
1) 确认能否在 Windows 上连上厂商私有 GATT 服务
2) 记录按键/状态特征 2b10 的原始通知（找出单击 / 双击 / 停止对应哪些字节）
3) 记录音频特征 2b14 的原始包（供后续 SBC 解码验证）

用法：python probe_ble.py [持续时间秒]
"""
import asyncio
import sys
import time
from pathlib import Path

from bleak import BleakClient, BleakScanner

SVC = "00010203-0405-0607-0809-0a0b0c0d1910"
PREFIX = "00010203-0405-0607-0809-0a0b0c0d"
C_STATUS = PREFIX + "2b10"   # notify: 状态 / 按键
C_AUDIO = PREFIX + "2b14"    # notify: 20 字节音频包
C_CMD = PREFIX + "2b11"      # write-without-response: 命令

HERE = Path(__file__).parent
LOG = HERE / "probe.log"
AUDIO = HERE / "probe_audio.bin"

T0 = time.monotonic()
_logf = open(LOG, "w", encoding="utf-8")
_audiof = open(AUDIO, "wb")
_audio_count = 0


def log(msg: str) -> None:
    line = f"[{(time.monotonic() - T0):7.3f}] {msg}"
    print(line, flush=True)
    _logf.write(line + "\n")
    _logf.flush()


def on_status(_h, data: bytearray) -> None:
    log(f"2b10 {len(data):3d}B  {data.hex(' ')}")


def on_audio(_h, data: bytearray) -> None:
    global _audio_count
    _audio_count += 1
    _audiof.write(len(data).to_bytes(2, "little") + bytes(data))
    if _audio_count % 50 == 1:
        log(f"2b14 #{_audio_count} {len(data)}B {data.hex(' ')}")
    else:
        _logf.write(f"[{(time.monotonic() - T0):7.3f}] 2b14 #{_audio_count} {len(data)}B\n")


async def main() -> None:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 50.0
    known = sys.argv[2] if len(sys.argv) > 2 else "AA:BB:CC:DD:EE:FF"

    log("扫描蓝牙设备 3 秒 ...")
    found = await BleakScanner.discover(timeout=3.0, return_adv=True)
    target = None
    for _addr, (dev, adv) in found.items():
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        name = dev.name or adv.local_name or ""
        mark = ""
        if SVC in uuids:
            mark = "  <== 厂商服务"
            target = dev
        elif "cheer" in name.lower():
            mark = "  <== 名字匹配"
            target = target or dev
        log(f"  {name!r:28s} {dev.address}  rssi={adv.rssi:4d}{mark}")

    if target is None:
        # 已配对的 BLE 设备通常不再广播，直接按 MAC 连
        log(f"扫描未命中，改用已知地址直连 {known} ...")
        try:
            target = await BleakScanner.find_device_by_address(known, timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            log(f"find_device_by_address 失败: {exc!r}")
        if target is None:
            log("!! 仍然找不到设备，尝试直接按地址建连")
            target = known

    label = getattr(target, "name", None) or str(target)
    addr = getattr(target, "address", str(target))
    client = None
    for attempt in range(30):
        log(f"连接 {label!r} ({addr}) 第 {attempt + 1} 次 ...")
        try:
            client = BleakClient(target, timeout=15.0)
            await client.connect()
            break
        except Exception as exc:  # noqa: BLE001
            log(f"   失败: {type(exc).__name__}: {exc}")
            client = None
            await asyncio.sleep(4.0)
    if client is None or not client.is_connected:
        log("!! 始终连不上：请确认鼠标已开机、开关在蓝牙档、并按键唤醒")
        return

    try:
        log(f"已连接={client.is_connected}  MTU={getattr(client, 'mtu_size', '?')}")
        for svc in client.services:
            log(f"SVC {svc.uuid}  {svc.description}")
            for ch in svc.characteristics:
                log(f"    CH {ch.uuid}  props={','.join(ch.properties)}")

        try:
            await client.start_notify(C_STATUS, on_status)
            log("已订阅 2b10 (状态/按键)")
        except Exception as exc:  # noqa: BLE001
            log(f"!! 订阅 2b10 失败: {exc!r}")

        try:
            await client.start_notify(C_AUDIO, on_audio)
            log("已订阅 2b14 (音频)")
        except Exception as exc:  # noqa: BLE001
            log(f"!! 订阅 2b14 失败: {exc!r}")

        log("写入初始化命令 0a04a00000 -> 2b11")
        try:
            await client.write_gatt_char(C_CMD, bytes.fromhex("0a04a00000"), response=False)
        except Exception as exc:  # noqa: BLE001
            log(f"!! 写命令失败: {exc!r}")

        log(f"==== 开始采集 {duration:.0f} 秒 ====")
        try:
            import winsound
            winsound.Beep(1200, 200)
            winsound.Beep(1600, 200)
        except Exception:  # noqa: BLE001
            pass
        start = time.monotonic()
        while time.monotonic() - start < duration:
            await asyncio.sleep(0.5)
            log(f"      ... t+{time.monotonic() - start:4.1f}s  音频包={_audio_count}")
        log("==== 采集结束 ====")
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass
        _logf.close()
        _audiof.close()
        log(f"音频包总数={_audio_count} 已保存到 {AUDIO.name}")
        print(f"LOG={LOG}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

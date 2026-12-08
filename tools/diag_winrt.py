"""诊断：直接用 WinRT 查 BLE 设备，绕开 bleak 的地址解析。"""
import asyncio

from winrt.windows.devices.bluetooth import BluetoothLEDevice
from winrt.windows.devices.enumeration import DeviceInformation

# 改成你自己鼠标的 BLE 地址（去掉冒号，0x 前缀）。不知道就先看下面打印的设备列表。
TARGET = 0xAABBCCDDEEFF


def mac_str(addr: int) -> str:
    h = f"{addr:012X}"
    return ":".join(h[i : i + 2] for i in range(0, 12, 2))


async def main() -> None:
    print("=== from_bluetooth_address_async ===")
    dev = await BluetoothLEDevice.from_bluetooth_address_async(TARGET)
    if dev is None:
        print("  -> None（系统不认识这个地址）")
    else:
        print(f"  name={dev.name!r} connection_status={dev.connection_status}")
        try:
            res = await dev.get_gatt_services_async()
            print(f"  services status={res.status} count={len(res.services)}")
            for s in res.services:
                print(f"    SVC {s.uuid}")
                cr = await s.get_characteristics_async()
                for ch in cr.characteristics:
                    print(f"       CH {ch.uuid} {ch.characteristic_properties}")
        except Exception as exc:  # noqa: BLE001
            print("  gatt 失败:", repr(exc))

    print("=== 已配对/已知 BLE 设备列表 ===")
    selector = BluetoothLEDevice.get_device_selector()
    infos = await DeviceInformation.find_all_async(selector)
    for info in infos:
        print(f"  {info.name!r:30s} {info.id}")


asyncio.run(main())

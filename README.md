# Cheerdots 2 麦克风桥

> 把 Cheerdots 2 录音版鼠标的**自带麦克风**接进 Windows，做成"一直存在的一只麦克风"——
> 微信输入法用"自动检测"就能同时吃到鼠标麦克风和电脑麦克风，不用手动切设备。

![platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4)
![python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![license](https://img.shields.io/badge/license-MIT%20%2B%20LGPL%20component-green)

<p align="center">
  <img src="docs/preview-gui.png" width="486" alt="图形界面：鼠标连接、默认录音设备、官方程序占用情况一眼可见">
</p>

<p align="center"><sub>图形界面：鼠标连接状态 / 当前默认录音设备 / 官方程序是否在抢蓝牙，一眼可见</sub></p>

---

## 为什么要自己写

- 鼠标麦克风不是 Windows 音频设备：它在 BLE 私有 GATT 服务里推自定义 SBC 流，只有厂商 App 能解。
- 社区项目（`Bob-Bo1/cheerdots-voice-key-remap`、无忧论坛的 `CheerdotsVoiceKeyRemap`）只做按键映射，
  音频还是电脑麦克风；`muratangin187/cheerdots-linux` 能抓音频但只支持 Linux。
- 所以缺的是"BLE 音频 → 虚拟麦克风"这一层桥，本项目补的就是它。

## 架构

```
             ┌──────────────── 鼠标按键（BLE 2b10, offset5: 0x42 开始 / 0x41 停止）
             │
   ┌─────────▼──────────┐
   │  bridge.py 状态机   │──── 发 Ctrl+Win+Shift（微信输入法语音输入开关）
   └─────────┬──────────┘
             │ 切音频源
   ┌─────────▼──────────┐   20B SBC 包 → 自研解码器 → 16k PCM
   │  MicRouter (16k)   │◀── 鼠标麦克风
   │                    │◀── 电脑麦克风（空闲时直通）
   └─────────┬──────────┘
             │ 写入
   CABLE Input ──► [VB-CABLE] ──► CABLE Output ──► 微信输入法（自动检测）
```

关键点：虚拟麦克风**一直有音频**。空闲时是电脑麦克风直通，鼠标开录时切成鼠标麦克风，
结束时切回。这样键盘 `Ctrl+Win` 和鼠标键都能用，用户不用碰设备设置。

## 特性

- **BLE 直连**：WinRT 绑定（`winrt-python`），不依赖厂商 App，也不依赖 `bleak`（它在部分机器上解析地址失败）
- **自研 SBC 解码器**：按实测参数（10 blocks / 8 subbands / bitpool 12）解出 16 kHz 单声道 PCM
- **按需占用麦克风**：只在鼠标录音那几秒切默认录音设备，其余时间完全不碰系统设置
- **官方优先让路**：检测到 `Cheerdots.exe` 在跑就主动断开，避免抢蓝牙连接
- **失效保护**：异常退出后下次启动自动把默认录音设备恢复成物理麦克风
- **便携**：`config.json` 和 `bridge.log` 与程序同目录，可放 U 盘；GUI 带托盘、开机自启、单实例
- **可离线分析**：`--dump` 存原始音频包，`--decode` 解成 wav，便于和厂商录音对比

## 环境要求

| 项 | 要求 |
|---|---|
| 系统 | Windows 10 / 11 x64 |
| 鼠标 | Cheerdots 2（录音版），蓝牙已与电脑配对 |
| 虚拟声卡 | VB-CABLE（[官方下载](https://vb-audio.com/Cable/)，**不随本仓库分发**） |
| 运行源码 | Python 3.10+ |
| 输入法 | 微信输入法（默认的 `ctrl+win+shift` 是它的语音输入开关，可在配置里改） |

## 快速开始

```text
1) 装虚拟声卡   双击 install_vbcable.bat → UAC 确认 → Install Driver → 重启（必须）
2) 配对鼠标     Windows 蓝牙里连上 CheerPod2 / Cheerdots
3) 装依赖       pip install -r requirements.txt
4) 填地址       把 config.json 的 "address" 改成自己鼠标的 BLE 地址（见下节）
5) 跑起来       run-gui.bat（图形界面）  或  run.bat（命令行）
```

`config.json` 首次运行会自动生成（内容同 `config.example.json`），
里面的 `address` 是占位值 `AA:BB:CC:DD:EE:FF`，**必须先改成真实地址**。

### 怎么拿到自己鼠标的 BLE 地址

```bat
python tools\diag_winrt.py
```

它会打印系统里已知的 BLE 设备，形如：

```
'CheerPod2'   BluetoothLE#BluetoothLE5c:...-d0:a5:22:10:00:5f
```

末尾那串 `d0:a5:22:10:00:5f` 就是地址，大写后填进 `config.json`。
也可以在「设置 → 蓝牙和其他设备 → 设备」里看，或用手机上的 BLE 扫描 App 辅助确认。

### 检查设备就位

```bat
run.bat --devices
```

应能看到 `CABLE Input`（播放）与 `CABLE Output`（录音），以及你的物理麦克风名字
（默认配置按 `Microphone Array` 匹配，名字不同就改 `pc_mic_device`）。

## 运行方式

```bat
run-gui.bat                     :: 图形界面（推荐；托盘、开机自启、一键装声卡）
run.bat                         :: 命令行
run.bat -v                      :: 带 debug 日志
run.bat --devices               :: 只列出音频设备
run.bat --dump                  :: 同时把音频包存成 packets.bin
run.bat --decode packets.bin    :: 离线解码成 wav
run.bat --test-keys             :: 只发一次切换快捷键，排查输入法侧问题
run.bat --restore-mic           :: 手动把默认录音设备恢复成物理麦克风
```

打包成单文件 exe（产物在 `dist\`）：

```bat
build.bat
```

## 三种工况（必须清楚，绝不能"收不到音"）

| | 系统默认录音设备 | 键盘 Ctrl+Win | 鼠标录音键 | 麦克风图标 |
|---|---|---|---|---|
| **① 只有官方程序** | 物理麦克风 | 微信输入法 → 物理麦克风 ✅ | 官方程序录音（走它自己的 BLE 通道） | 仅官方录音时出现 |
| **② 只有本桥（空闲）** | 物理麦克风 | 微信输入法 → 物理麦克风 ✅ | 长按/双击 → 桥接管：切默认设备 → 微信开录 → 出字 → 切回 | 不显示（不占麦克风） |
| **③ 两者都在（官方优先）** | 物理麦克风（桥不碰） | 微信输入法 → 物理麦克风 ✅ | 官方接管（桥已让路），官方录音可用 | 仅官方录音时出现 |

关键：**本桥只在鼠标录音的那几秒临时切换默认录音设备**，其余时间完全不碰设备。
所以无论哪种工况，默认设备永远是物理麦克风，键盘语音输入永远可用。

### 谁先连上蓝牙，谁就赢

这只鼠标的 BLE 同一时刻只接受一个主机连接：**先连上的那个程序独占**，另一个会显示"检测不到设备"。

默认策略是**官方优先**：只要检测到 `Cheerdots.exe` 在跑，桥就主动断开并暂停，官方独占蓝牙。
所以两个都开着时，鼠标键由官方接管，桥只负责"不添乱"——它不碰默认录音设备，键盘语音输入仍走物理麦克风。

想反过来（桥优先、官方失效），把 `config.json` 的 `yield_to_vendor` 改成 `false` 即可，
但注意：桥后启动时抢不回官方已建立的连接，需要退出官方一次。

失效保护：

- 启动时若发现默认设备停在 `CABLE Output`（上次异常退出），立刻恢复成物理麦克风；
- 每次录音结束、程序退出都会恢复；
- 手动兜底：`run.bat --restore-mic`。

## 配置项（`config.json`）

| 键 | 说明 |
|---|---|
| `address` | 鼠标 BLE 地址，**必填** |
| `cable_device` | 虚拟声卡播放端名字，默认 `CABLE Input` |
| `cable_capture_device` | 虚拟声卡录音端名字，默认 `CABLE Output`（录音时临时设为默认） |
| `pc_mic_device` | 物理麦克风名字，默认 `Microphone Array`（恢复目标） |
| `toggle_chord` | 触发语音输入的组合键，默认 `ctrl+win+shift`（免按住切换式） |
| `confirm_ms` | 确认期，默认 `0`（按下即触发）；调大可过滤误触 |
| `delay_ms` | 音频延迟线，默认 `0`；若每句开头丢字就改回 `120` |
| `tail_ms` | 结束后的尾巴时长，默认 `450` |
| `hangover_ms` | 音频停顿多久算说完，默认 `700` |
| `max_record_seconds` | 超时保护，默认 `180` |
| `yield_to_vendor` | `true` = 官方程序优先（桥让路），`false` = 桥优先 |
| `vendor_processes` | 判定"官方在跑"的进程名列表 |

## 实测到的协议细节（补充社区文档）

| 项 | 结论 |
|---|---|
| 事件字节位置 | `2b10` 通知的 offset 5 |
| 事件码 | `0x21` 开始录音、`0x22` 停止（长按模式）；`0x42` 也见过作为开始；`0x00` 普通状态 |
| 音频包 | `2b14`，20 字节，200 包/秒，每包 80 采样（5 ms） |
| 帧拼法 | `9c 11 0c` + 20 字节；CRC 全通过 → 10 blocks / 8 subbands / bitpool 12 / SNR 分配成立 |
| 解码验证 | 978/978 帧 CRC 通过，包率与 16 kHz 吻合 |

> 这些字段全部来自公开 BLE 抓包与黑盒观察，未反编译厂商程序。

## 性能基线（实测）

| 环节 | 耗时 |
|---|---|
| 设备 ID 解析（首次，后台） | 约 2200 ms，仅启动一次 |
| 设备 ID 解析（缓存命中） | 0 ms |
| 切换默认录音设备 | 26 ms |
| 按键→发键（首包等待） | **16–27 ms**（优化前 1200 ms） |
| 语音面板弹出 | 90–150 ms |

## 目录结构

| 文件 | 作用 |
|---|---|
| `app.py` | 图形界面：状态面板、托盘、开机自启、单实例、日志窗 |
| `bridge.py` | 主程序：状态机、按需切设备、日志、离线解码 |
| `core/ble.py` | BLE 连接 / 订阅 / 断线重连（WinRT） |
| `core/sbc.py` | 自定义 SBC 解码器（10 blocks / 8 subbands / bitpool 12） |
| `core/audio.py` | 虚拟麦克风路由（电脑麦克风 ⇄ 鼠标麦克风） |
| `core/keys.py` | `SendInput` 注入 Ctrl+Win / Ctrl+Win+Shift |
| `core/paths.py` | 便携路径与默认配置 |
| `core/_sbc_tables.py` | 合成滤波器系数（取自 FFmpeg，LGPL-2.1+） |
| `tools/probe_*.py` | 抓包探针：记录按键/音频原始字节（研究用） |
| `tools/diag_winrt.py` | 诊断：列出已知 BLE 设备，取鼠标地址 |
| `run.bat` / `run-gui.bat` | 源码运行入口 |
| `build.bat` + `cheerdots-mic.spec` | 打包成单文件 exe |
| `install_vbcable.bat` | 安装虚拟声卡 |
| `docs/preview-gui.png` | README 用的界面截图 |

## 已知限制

- 只支持 Windows（依赖 WinRT BLE 与 `pycaw` 切默认设备）。
- 只验证了 Cheerdots 2 录音版；其它型号的事件码可能不同。
- 单实例：鼠标 BLE 只能被一个程序独占，官方 App 与桥不能真正同时录音。
- 双击长录音模式未实测；与厂商 App 争抢连接的边界情况仍在观察。
- 依赖微信输入法的 `ctrl+win+shift` 语音输入开关；换输入法需自行改 `toggle_chord`。

## English

**cheerdots-mic-bridge** — a Windows bridge that turns the *built-in microphone of the
Cheerdots 2 recording mouse* into a normal, always-present virtual microphone.

The mouse streams a custom SBC audio stream over a private BLE GATT service
(`2b14`, 20-byte packets, 200 pkt/s) that only the vendor app can decode.
This project connects to the device directly via WinRT, decodes that stream into
16 kHz mono PCM with a hand-written SBC decoder, and writes it into
[VB-CABLE](https://vb-audio.com/Cable/). While the mouse is *not* recording it passes
your physical microphone through instead, so a dictation hotkey (default
`Ctrl+Win+Shift` for the WeChat IME) always works — you never touch audio settings.
If the vendor app is running it yields the BLE link and stays out of the way.

Requirements: Windows 10/11, Python 3.10+, VB-CABLE (not redistributed here), a paired
Cheerdots 2. Build: `pip install -r requirements-build.txt && build.bat`.
Set the mouse BLE address in `config.json` (`python tools\diag_winrt.py` prints it).

## 参与贡献

欢迎提 Issue / PR。提交前请务必读一眼 [CONTRIBUTING.md](CONTRIBUTING.md) ——
尤其是「提交前自查」：`config.json`（含你鼠标的真实地址）、日志、VB-CABLE 驱动包都不能进提交。

- 🐞 [缺陷报告](https://github.com/FlGuo0618/cheerdots-mic-bridge/issues/new?template=bug_report.yml) —— 丢字、爆音、设备没恢复、连不上
- 🔬 [协议 / 兼容性报告](https://github.com/FlGuo0618/cheerdots-mic-bridge/issues/new?template=protocol_report.yml) —— 补 BLE 字节规律，或报告某台机器能不能跑
- 💡 [功能建议](https://github.com/FlGuo0618/cheerdots-mic-bridge/issues/new?template=feature_request.yml)

## 免责声明

- 本项目与 Cheerdots / CheerPod 厂商**无任何关联**，未获其授权或背书。
- 未使用、未反编译厂商 App 或固件；协议字段来自公开 BLE 抓包与黑盒观察。
- 修改系统默认录音设备属于对系统状态的操作，请自行评估风险；项目已做异常恢复，
  但不对数据丢失、设备异常或违反第三方软件许可的后果负责。
- VB-CABLE 需自行从官方渠道获取并遵守其许可（个人使用免费，商业使用需授权）。

## 许可

- 本项目自身代码：**MIT**（见 `LICENSE`）
- `vendor/` 的 SBC 解码源码与 `core/_sbc_tables.py`：派生自 FFmpeg，**LGPL-2.1-or-later**
- 其它第三方组件见 `THIRD_PARTY_NOTICES.md`

## 致谢

- FFmpeg 团队与 SBC 解码器的历位作者（Nokia / Intel / Marcel Holtmann 等）
- VB-Audio 提供的虚拟声卡
- 先行踩坑的社区项目：`Bob-Bo1/cheerdots-voice-key-remap`、`muratangin187/cheerdots-linux`

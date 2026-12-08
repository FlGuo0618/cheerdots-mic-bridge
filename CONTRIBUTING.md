# 参与贡献 / Contributing

感谢有兴趣改进这个项目。它解决的是一个很窄的问题（Cheerdots 2 鼠标麦克风 → Windows 虚拟麦克风），
所以最有价值的贡献往往不是"加功能"，而是**把某台机器上的失效工况补齐**。

## 可以提什么

| 类型 | 举例 |
|---|---|
| 兼容性报告 | 别的 Windows 版本 / 别的蓝牙适配器 / 别的输入法能不能用 |
| 协议补充 | 你自己抓到的 `2b10` / `2b14` 字节规律（附抓包原始数据） |
| 缺陷 | 丢字、爆音、默认录音设备没恢复、和官方 App 抢连接 |
| 文档 | README 里说不清的地方、英文表述、截图 |
| 功能 | 托盘菜单、多鼠标支持、非微信输入法的 chords |

不确定要不要做，先开个 Issue 聊，别直接写一大坨代码。

## 本地开发

```bat
pip install -r requirements.txt          :: 运行时依赖
pip install -r requirements-build.txt    :: 需要打包 exe 时
run-gui.bat                              :: 跑图形界面
run.bat -v                               :: 跑命令行 + debug 日志
```

```bat
:: 协议研究用探针（需要额外装 bleak；主程序不依赖它）
python tools\diag_winrt.py               :: 列出 BLE 设备，取鼠标地址
python tools\probe_ble.py 60 D0:AA:BB:CC:DD:EE
python tools\probe_winrt.py
```

调试音频链路的两把工具：

```bat
run.bat --dump                  :: 收到的原始包存 packets.bin
run.bat --decode packets.bin    :: 离线解成 wav，跟厂商录音对比
```

## 代码地图

| 位置 | 关注点 |
|---|---|
| `bridge.py` | 状态机。**以音频流为准**，别改回依赖事件码（`0x21`/`0x42` 两种"开始"都出现过） |
| `core/ble.py` | WinRT 连接。注意 BLE 同一时刻只允许一个主机，改连接逻辑要测官方 App 同时在场 |
| `core/sbc.py` | 解码器。改了要能过 `--decode` 的 CRC 计数（应 100% 通过） |
| `core/audio.py` | 设备路由。**任何改动都必须保证"异常退出后默认录音设备能恢复成物理麦克风"** |
| `core/keys.py` | `SendInput` 注入，改动留意键盘布局与管理员权限窗口 |
| `app.py` | GUI / 托盘 / 开机自启 / 单实例（命名互斥体 `CheerdotsMicBridge_v1`） |

## 提交前自查

**这几样绝对不能进提交**（`.gitignore` 已覆盖，但别用 `git add -f` 绕过）：

- `config.json` —— 里面有**你鼠标的真实 BLE 地址**
- `bridge.log`、`packets.bin`、`*.wav` —— 运行产物，且日志含设备地址
- `vendor/VBCABLE46/`、`vendor/pack46.zip` —— VB-Audio 的驱动包，版权不允许随仓库分发
- `.build-venv/`、`build/`、`dist/` —— 环境和构建产物

提交 Issue / PR 时，**贴日志请先把 MAC 打码**（`D0:AA:...` → `XX:XX:...`）。

```bat
git status          :: 确认没有上面这些东西
git diff --cached   :: 逐行过一遍再提交
```

## 提交信息

不强制 Conventional Commits，但请让人一眼看懂：

```
fix: 录音结束后偶尔没切回物理麦克风

原因是 XxxAsync 竞态……（一句话说明根因）
```

前缀用 `feat:` `fix:` `docs:` `refactor:` `chore:` 之一即可，中文英文都行。

## 关于协议类改动

只接受**有抓包证据**的改动。做法：

1. `run.bat --dump` 或 `tools/probe_ble.py` 采一段数据
2. 写明设备型号、固件版本（如果知道）、Windows 版本
3. 说明改前/改后的字节差异与验证结果（CRC 通过率、包率、听感）

不希望这个项目变成"猜参数"的仓库 —— 现在的每个常量都是实测出来的。

## 许可

提交 PR 即表示你同意你的贡献按本项目许可发布：
自身代码 **MIT**，`vendor/` 与 `core/_sbc_tables.py` 涉及的 FFmpeg 派生部分为 **LGPL-2.1-or-later**
（详见 `LICENSE` 与 `THIRD_PARTY_NOTICES.md`）。

请只提交你自己有权贡献的代码；从别处移植请注明来源与许可。

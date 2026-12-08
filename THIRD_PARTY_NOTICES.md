# 第三方组件与许可说明 / Third-party notices

本项目自身代码以 MIT 许可发布（见 `LICENSE`）。以下部分来自第三方，遵循各自许可。

## 1. SBC 解码器：FFmpeg（LGPL-2.1-or-later）

`core/_sbc_tables.py` 里的合成滤波器系数与窗函数矩阵，以及 `vendor/` 下的
`sbcdec.c` / `sbcdec_data.c` / `sbcdec_data.h` / `sbc_common.c` / `sbc.h` / `sbc_tables.h`，
均取自 FFmpeg 的 SBC 解码实现：

- 上游：https://ffmpeg.org/ ，路径 `libavcodec/sbcdec.c`、`libavcodec/sbcdec_data.c`
- 版权：© 2017 Aurelien Jacobs、© 2012-2013 Intel Corporation、
  © 2008-2010 Nokia Corporation、© 2004-2010 Marcel Holtmann、
  © 2004-2005 Henryk Ploetz、© 2005-2008 Brad Midgley
- 许可：**GNU Lesser General Public License v2.1 or later**

`vendor/` 中的这些文件属于参考/派生来源，**保留其 LGPL-2.1+ 许可不变**；
`core/_sbc_tables.py` 作为其数据表的移植同样适用 LGPL-2.1+。
LGPL 全文：https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html

如果你分发由本项目构建的二进制（exe），请一并满足 LGPL 的要求
（保留声明、提供对应源码或获取方式）。

## 2. VB-CABLE 虚拟声卡：VB-Audio（不随本仓库分发）

本项目**不包含** VB-CABLE 驱动包（`vendor/VBCABLE46/`、`vendor/pack46.zip` 已在
`.gitignore` 中排除）。运行时依赖它，但需自行从官方渠道下载并遵守其许可：

- 官方下载：https://vb-audio.com/Cable/
- 版权：© VB-Audio Software（Vincent Burel）
- 许可：VB-Audio 自有许可，**仅限个人使用免费**，商业/OEM 使用需另行授权

## 3. Python 依赖

`numpy`(BSD-3-Clause)、`sounddevice`(MIT)、`psutil`(BSD-3-Clause)、
`pycaw`(MIT)、`comtypes`(MIT)、`Pillow`(HPND)、`pystray`(LGPL-3.0)、
`winrt-runtime` 及 `winrt-Windows.*`(MIT)。

## 4. 本项目不含任何厂商代码

Cheerdots / CheerPod 是各自权利人的商标。本项目的 BLE 协议字段（服务 UUID、
事件字节位置、音频包结构、SBC 参数）系通过公开抓包与黑盒观察得到，未使用或反编译
厂商程序，也不分发厂商固件或 App。详见 README 的「免责声明」。

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Cheerdots 麦克风桥 (portable one-file build).

    pyinstaller --noconfirm cheerdots-mic.spec      -> dist\Cheerdots 麦克风桥.exe

vendor/ is bundled so the GUI's "安装虚拟声卡" button can find the installer,
but the VB-CABLE driver pack itself is NOT part of this repository — see
THIRD_PARTY_NOTICES.md.
"""
from PyInstaller.utils.hooks import collect_all

datas = [('assets', 'assets'), ('vendor', 'vendor')]
binaries = []
hiddenimports = ['pystray._win32', 'PIL.Image', 'PIL.ImageDraw']

for pkg in ('winrt', 'sounddevice'):
    tmp_ret = collect_all(pkg)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Cheerdots 麦克风桥',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.ico'],
)

# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/diori/Downloads/Coding/AeroBoost/aeroboost/main.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/diori/Downloads/Coding/AeroBoost/aeroboost/VERSION.txt', '.'), ('C:/Users/diori/Downloads/Coding/AeroBoost/aeroboost/src/web', 'src/web')],
    hiddenimports=['ctypes', 'ctypes.wintypes', 'winreg', 'socket', 'threading', 'subprocess', 'urllib.request', 'webview', 'src.web_ui', 'src.fps_engine', 'tkinter', 'tkinter.ttk', 'tkinter.messagebox'],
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
    name='AeroBoost',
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
    icon=['C:/Users/diori/Downloads/Coding/AeroBoost/aeroboost/assets/icon.ico'],
)

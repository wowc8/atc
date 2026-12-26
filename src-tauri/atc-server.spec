# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files

root = Path(SPECPATH).parent
datas, binaries, hiddenimports = collect_all('atc')
# Exact-schema recovery gates must work in the frozen sidecar too.
datas += collect_data_files('atc', includes=['backup/*.json'])

a = Analysis(
    [str(root / 'src/atc/server_main.py')],
    pathex=[str(root / 'src')],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        'uvicorn.loops.auto',
        'uvicorn.lifespan.on',
        'uvicorn.protocols.http.auto',
        'aiosqlite',
        'sqlite3',
        'anthropic',
    ] + hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='atc-server',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,

)

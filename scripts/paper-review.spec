# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：将 paper-review CLI 打成单文件 exe。

用法（仓库根目录）：
    pixi run pyinstaller scripts/paper-review.spec --noconfirm \
        --distpath dist --workpath scratch/pyinstaller
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
PROMPT = (
    ROOT
    / "src"
    / "paper_ethical_reviewer"
    / "defaults"
    / "default_prompt.md"
)

a = Analysis(
    [str(ROOT / "scripts" / "pyinstaller_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(PROMPT), "paper_ethical_reviewer/defaults"),
    ],
    hiddenimports=[
        "keyring.backends.Windows",
        "keyring.backends.fail",
        "partialjson",
    ],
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
    name="paper-review",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

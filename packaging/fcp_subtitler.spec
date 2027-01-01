# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller macOS x86_64 독립 실행형 .app 번들 빌드 스펙."""

from pathlib import Path

block_cipher = None

project_root = Path(SPECPATH).parent
src_dir = project_root / "src"
icon_path = project_root / "packaging" / "assets" / "icon.icns"
tinyasr_dylib = src_dir / "fcp_subtitler" / "core" / "native" / "libtinyasr.dylib"

a = Analysis(
    [str(src_dir / "fcp_subtitler" / "ui" / "app.py")],
    pathex=[str(src_dir)],
    binaries=[(str(tinyasr_dylib), "fcp_subtitler/core/native")] if tinyasr_dylib.is_file() else [],
    datas=[
        (str(src_dir / "fcp_subtitler" / "ui" / "assets" / "icon.png"), "fcp_subtitler/ui/assets"),
        (str(src_dir / "fcp_subtitler" / "ui" / "assets" / "chevron_down.svg"), "fcp_subtitler/ui/assets"),
    ],
    hiddenimports=[
        "keyring.backends.macOS",
        "pydantic",
        "google.genai",
        "groq",
        "srt",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 무거운 로컬 ML 및 불필요한 Qt WebEngine 제외 (Intel Mac 번들 경량화)
        "torch",
        "torchaudio",
        "tensorflow",
        "whisper",
        "faster_whisper",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtMultimedia",
        "tkinter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FCP Subtitler",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="FCP Subtitler",
)

app = BUNDLE(
    coll,
    name="FCP Subtitler.app",
    icon=str(icon_path) if icon_path.is_file() else None,
    bundle_identifier="com.fcpsubtitler.app",
    info_plist={
        "CFBundleDisplayName": "FCP Subtitler",
        "CFBundleName": "FCP Subtitler",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "0.1.0",
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "LSApplicationCategoryType": "public.app-category.video",
    },
)

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 规格：把后端 + 前端 dist + 内置规则打成 onedir 版 mocore-server。

由 scripts/build_sidecar.py 调用：
  python -m PyInstaller mocore-server.spec --noconfirm --clean --distpath dist/sidecar --workpath build/sidecar

产物：
  dist/sidecar/mocore-server/mocore-server(.exe)
  dist/sidecar/mocore-server/_internal/...（含 frontend_dist 与 app/rules/builtin）

注意：使用 onedir 而不是 onefile —— 启动快、不会被临时解包目录卡住，也方便 Tauri 作为资源整体随安装包分发。
"""
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend_dist"),
    (str(ROOT / "backend" / "app" / "rules" / "builtin"), "app/rules/builtin"),
]

hiddenimports = collect_submodules("uvicorn") + [
    "app.main",
]

# 运行时不依赖、但会被环境里装着的 IPython / notebook 生态顺带拖进来的大包：
# uvicorn.config 会可选导入 dotenv，dotenv.ipython 又 import IPython → ipykernel → jupyter → pandas/matplotlib/scipy。
# 桌面 sidecar 用不到这些，显式排除，安装包能小 250MB+。
excludes = [
    "pytest",
    "tkinter",
    "IPython",
    "jedi",
    "ipykernel",
    "jupyter",
    "jupyter_client",
    "jupyter_core",
    "nbformat",
    "nbconvert",
    "notebook",
    "matplotlib",
    "mpl_toolkits",
    "pandas",
    "scipy",
    "numpy",
    "PIL",
    "openpyxl",
    "lxml",
    "bs4",
    "zmq",
    "tornado",
    "rich",
    "pygments",
    "jsonschema",
    "watchfiles",
    "psutil",
]

a = Analysis(
    [str(ROOT / "backend" / "mocore_server.py")],
    pathex=[str(ROOT / "backend")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="mocore-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=(sys.platform != "win32"),  # Windows 发布版隐藏控制台黑窗；日志写 <数据目录>/logs/server.log
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="mocore-server",
)

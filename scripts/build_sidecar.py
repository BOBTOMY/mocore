#!/usr/bin/env python3
"""构建桌面版 sidecar（PyInstaller onedir），并拷贝到 desktop/src-tauri/binaries/。

用法（在仓库根目录）：
  python scripts/build_sidecar.py              # 前端 dist 不存在时自动构建，再打 sidecar
  python scripts/build_sidecar.py --skip-frontend
  python scripts/build_sidecar.py --skip-copy  # 只打包，不拷贝（给排查用）

依赖：pip install pyinstaller；前端构建需要 Node 22 + npm ci。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DIST_DIR = ROOT / "dist" / "sidecar"
BUILD_DIR = ROOT / "build" / "sidecar"
SIDECAR_OUT = ROOT / "desktop" / "src-tauri" / "binaries" / "mocore-server"


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def _build_frontend() -> None:
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    if not (FRONTEND / "node_modules").is_dir():
        _run([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONTEND)
    _run([npm, "run", "build"], cwd=FRONTEND)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build MoCore desktop sidecar (PyInstaller onedir)")
    parser.add_argument("--skip-frontend", action="store_true", help="不检查/构建前端（直接用现有 frontend/dist）")
    parser.add_argument("--skip-copy", action="store_true", help="不拷贝到 desktop/src-tauri/binaries")
    args = parser.parse_args()

    if not args.skip_frontend and not (FRONTEND / "dist" / "index.html").is_file():
        _build_frontend()
    if not (FRONTEND / "dist" / "index.html").is_file():
        print("错误：frontend/dist/index.html 不存在，请先在 frontend 目录执行 npm run build", file=sys.stderr)
        return 1

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("错误：未安装 PyInstaller，请先执行 python -m pip install pyinstaller", file=sys.stderr)
        return 1

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)

    _run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            str(ROOT / "mocore-server.spec"),
            "--noconfirm",
            "--clean",
            "--distpath",
            str(DIST_DIR),
            "--workpath",
            str(BUILD_DIR),
        ],
        cwd=ROOT,
    )

    built = DIST_DIR / "mocore-server"
    exe_name = "mocore-server.exe" if sys.platform == "win32" else "mocore-server"
    if not (built / exe_name).is_file():
        print(f"错误：未找到打包产物 {built / exe_name}", file=sys.stderr)
        return 1

    if not args.skip_copy:
        if SIDECAR_OUT.exists():
            shutil.rmtree(SIDECAR_OUT)
        SIDECAR_OUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(built, SIDECAR_OUT)
        print(f"sidecar 已拷贝到 {SIDECAR_OUT}")

    size_mb = sum(p.stat().st_size for p in built.rglob("*") if p.is_file()) / 1024 / 1024
    print(f"完成：{built}（{size_mb:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""书稿目录相关的磁盘工具。"""
from __future__ import annotations

import shutil
from pathlib import Path


def ensure_writable_dir(path: Path) -> tuple[bool, str | None]:
    """确保目录存在且可写；返回 (ok, 错误信息)。"""
    try:
        if path.exists() and not path.is_dir():
            return False, "该路径不是目录"
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, None
    except OSError as exc:
        return False, str(exc)


def disk_info(path: Path) -> dict[str, int]:
    target = path
    while not target.exists() and target != target.parent:
        target = target.parent
    usage = shutil.disk_usage(target)
    return {"total": usage.total, "used": usage.used, "free": usage.free}

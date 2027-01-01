"""运行配置：环境变量优先；可持久化项写在 <data_dir>/settings/app.yaml。

与 docs/02-技术方案设计.md 的约定一致：
- 服务器 / 容器：数据根默认 /data（MOCORE_DATA_DIR），书稿默认 <数据根>/novels
- 桌面版（MOCORE_DESKTOP=1）：数据根默认 %APPDATA%\\MoCore（macOS 为 Application Support，
  Linux 为 ~/.local/share/mocore）；书稿默认 「文档/MoCore/novels」
- 端口默认 8787（MOCORE_PORT）；桌面版默认只绑定 127.0.0.1
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

APP_NAME = "墨核 MoCore"
APP_VERSION = os.getenv("MOCORE_VERSION") or "1.0.0"
COOKIE_NAME = "mc_session"

DESKTOP_USERNAME = "local"


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _windows_documents_dir() -> Path:
    """Windows 的「文档」目录可能被重定向（如 OneDrive），能读注册表就读，读不到退回 ~/Documents。"""
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Personal")
        if value:
            return Path(os.path.expandvars(str(value)))
    except Exception:  # noqa: BLE001 - 非 Windows 或注册表不可读时走兜底
        pass
    return Path.home() / "Documents"


def default_data_dir(desktop: bool) -> Path:
    if not desktop:
        return Path("/data")
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "MoCore"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MoCore"
    xdg = os.getenv("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "mocore"


def default_books_dir(desktop: bool, data_dir: Path) -> Path:
    if not desktop:
        return data_dir / "novels"
    if sys.platform == "win32":
        return _windows_documents_dir() / "MoCore" / "novels"
    return Path.home() / "Documents" / "MoCore" / "novels"


class Settings:
    def __init__(self) -> None:
        self.desktop = _truthy(os.getenv("MOCORE_DESKTOP"))
        env_data = os.getenv("MOCORE_DATA_DIR")
        self.data_dir = Path(env_data).expanduser() if env_data else default_data_dir(self.desktop)
        self.port = int(os.getenv("MOCORE_PORT", "8787"))
        self.host = os.getenv("MOCORE_HOST") or ("127.0.0.1" if self.desktop else "0.0.0.0")
        self.public_url = os.getenv("MOCORE_PUBLIC_URL") or None
        self.tz = os.getenv("TZ", "Asia/Shanghai")

        env_books = os.getenv("MOCORE_BOOKS_DIR")
        if env_books:
            self.default_books_dir = Path(env_books).expanduser()
        else:
            self.default_books_dir = default_books_dir(self.desktop, self.data_dir)

        persisted = self._read_app_yaml().get("books_dir")
        self.books_dir = Path(persisted).expanduser() if persisted else self.default_books_dir

    # ---------- 路径 ----------
    @property
    def settings_dir(self) -> Path:
        return self.data_dir / "settings"

    @property
    def db_path(self) -> Path:
        return self.settings_dir / "mocore.db"

    @property
    def app_yaml_path(self) -> Path:
        return self.settings_dir / "app.yaml"

    @property
    def providers_path(self) -> Path:
        return self.settings_dir / "providers.yaml"

    @property
    def routes_path(self) -> Path:
        return self.settings_dir / "routes.yaml"

    @property
    def logs_dir(self) -> Path:
        return Path(os.getenv("MOCORE_LOG_DIR") or (self.data_dir / "logs")).expanduser()

    # ---------- app.yaml ----------
    def _read_app_yaml(self) -> dict[str, Any]:
        try:
            data = yaml.safe_load(self.app_yaml_path.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, OSError, yaml.YAMLError):
            return {}

    def _write_app_yaml(self, data: dict[str, Any]) -> None:
        self.settings_dir.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        fd, tmp = tempfile.mkstemp(dir=self.settings_dir, prefix=".app-", suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, self.app_yaml_path)

    def set_books_dir(self, new_dir: Path) -> None:
        """持久化书稿目录到 app.yaml，并立即生效。"""
        data = self._read_app_yaml()
        data["books_dir"] = str(new_dir)
        self._write_app_yaml(data)
        self.books_dir = new_dir


settings = Settings()

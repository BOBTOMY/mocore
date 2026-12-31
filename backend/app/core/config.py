"""运行配置：环境变量优先；可持久化项写在 <data_dir>/settings/app.yaml。

与 docs/02-技术方案设计.md 的约定一致：
- 数据根默认 /data（MOCORE_DATA_DIR）
- 书稿目录默认 <数据根>/novels（MOCORE_BOOKS_DIR），首次初始化时可改，改后写入 app.yaml
- 端口默认 8787（MOCORE_PORT）
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

APP_NAME = "墨核 MoCore"
APP_VERSION = "0.1.0"
COOKIE_NAME = "mc_session"


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.getenv("MOCORE_DATA_DIR", "/data")).expanduser()
        self.port = int(os.getenv("MOCORE_PORT", "8787"))
        self.public_url = os.getenv("MOCORE_PUBLIC_URL") or None
        self.tz = os.getenv("TZ", "Asia/Shanghai")

        env_books = os.getenv("MOCORE_BOOKS_DIR")
        self.default_books_dir = Path(env_books).expanduser() if env_books else self.data_dir / "novels"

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

"""运行配置：环境变量优先，默认值面向单容器 / NAS 部署。

与 docs/02-技术方案设计.md 的约定一致：
- 数据根默认 /data（MOCORE_DATA_DIR）
- 书稿目录默认 <数据根>/novels（MOCORE_BOOKS_DIR），初始化时可改
- 端口默认 8787（MOCORE_PORT）
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "墨核 MoCore"
APP_VERSION = "0.1.0"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    books_dir: Path
    port: int
    public_url: str | None
    tz: str

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("MOCORE_DATA_DIR", "/data")).expanduser()
        books_raw = os.getenv("MOCORE_BOOKS_DIR") or str(data_dir / "novels")
        return cls(
            data_dir=data_dir,
            books_dir=Path(books_raw).expanduser(),
            port=int(os.getenv("MOCORE_PORT", "8787")),
            public_url=os.getenv("MOCORE_PUBLIC_URL") or None,
            tz=os.getenv("TZ", "Asia/Shanghai"),
        )


settings = Settings.from_env()

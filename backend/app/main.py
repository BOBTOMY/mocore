"""墨核 MoCore 后端入口（M0 骨架）。

当前只提供健康检查与根信息；认证、书架、流水线、账本等接口按
docs/02-技术方案设计.md 的里程碑逐步实现。
"""
from __future__ import annotations

from fastapi import FastAPI

from app.core.config import APP_NAME, APP_VERSION, settings

app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="私有化部署的长篇网文写作智能体",
)


def _books_dir_writable() -> bool:
    try:
        settings.books_dir.mkdir(parents=True, exist_ok=True)
        probe = settings.books_dir / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


@app.get("/")
def root() -> dict:
    return {
        "name": APP_NAME,
        "version": APP_VERSION,
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "name": "mocore",
        "version": APP_VERSION,
        "books_dir_writable": _books_dir_writable(),
    }

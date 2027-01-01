"""墨核 MoCore 后端入口。

M0：首次初始化 / 登录 / 书架 / 新建作品 / 数据目录 / 预置 DeepSeek 路由；
M1：模型服务（服务商 CRUD、连通性测试、路由）+ 流水线前两环节（构思 → 深化构思，SSE 流式）；
M2：开书五环节（人物种子 → 分卷架构 → 章目录，G02 门控、四类锚点锁定）；
M3：章节四环节（章框架 → 初稿 → 审查 → 定稿，G03–G06 / G09 / G11 门控）；
M4：四本账（记忆库：人物 / 事实 / 伏笔 / 摘要，定稿后归纳 → 待确认 → 注入后续章节）；
M5：MVP 收尾（G07 结构废片、G10 人名一致软提示、全书 / 单章 TXT·Markdown 导出）；
M6：v1.0（规则包可编辑、快照备份、PWA）；
M7：v1.0 收尾（一键推进、TXT 旧稿导入、手动新增章节）；
同时托管 frontend/dist 的前端静态文件（存在时）。
"""
from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .api import auth, auto, chapter_plans, chapters, export, importer, ledger, meta, models, pipeline, polish, projects, rules, snapshots
from .api import settings as settings_api
from .core.config import APP_NAME, APP_VERSION, settings
from .services.model_store import migrate_legacy_models
from .services.storage import ensure_writable_dir


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.settings_dir.mkdir(parents=True, exist_ok=True)
    ensure_writable_dir(settings.books_dir)
    migrate_legacy_models()
    db.init_db()
    if settings.desktop:
        conn = db.connect()
        try:
            db.ensure_desktop_user(conn)
        finally:
            conn.close()
    yield
    # 退出前把 WAL 合并回主库，避免直接杀进程后留下半截日志
    db.checkpoint_wal()


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="私有化部署的长篇网文写作智能体",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(meta.router)
api.include_router(projects.router)
api.include_router(settings_api.router)
api.include_router(models.router)
api.include_router(pipeline.router)
api.include_router(chapters.router)
api.include_router(chapter_plans.router)
api.include_router(ledger.router)
api.include_router(export.router)
api.include_router(rules.router)
api.include_router(snapshots.router)
api.include_router(auto.router)
api.include_router(importer.router)
api.include_router(polish.router)


@api.get("/health", tags=["health"])
def health() -> dict:
    ok, _ = ensure_writable_dir(settings.books_dir)
    return {
        "status": "ok",
        "name": "mocore",
        "version": APP_VERSION,
        "desktop": settings.desktop,
        "books_dir_writable": ok,
    }


app.include_router(api)


def _frontend_dist() -> Path | None:
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    env_dir = os.getenv("MOCORE_FRONTEND_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    # PyInstaller 冻结包：前端静态资源与内置规则一起打进 _MEIPASS/frontend_dist
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "frontend_dist")
    candidates.append(here.parents[2] / "frontend" / "dist")  # 仓库内开发：<repo>/frontend/dist
    candidates.append(Path("/app/frontend/dist"))  # 容器内
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate.resolve()
    return None


_dist = _frontend_dist()

if _dist is not None:
    if (_dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        try:
            target = (_dist / full_path).resolve()
            target.relative_to(_dist)
        except (ValueError, OSError):
            raise HTTPException(status_code=404, detail="Not Found") from None
        if full_path and target.is_file():
            return FileResponse(target)
        return FileResponse(_dist / "index.html")

else:

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {"name": APP_NAME, "version": APP_VERSION, "docs": "/api/docs", "health": "/api/health"}

"""导出接口：全书 TXT、单章 TXT / Markdown 下载（已定稿章节）。"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from ..deps import get_current_user
from ..services import export as svc
from ..services.chapters import ChapterError
from ..services.export import ExportError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}", tags=["export"], dependencies=[Depends(get_current_user)])


def _download(res: dict, media_type: str) -> Response:
    filename = str(res["filename"])
    ext = filename[filename.rfind(".") :] if "." in filename else ".txt"
    headers = {"Content-Disposition": f"attachment; filename=\"mocore-export{ext}\"; filename*=UTF-8''{quote(filename)}"}
    return Response(content=str(res["text"]).encode("utf-8"), media_type=media_type, headers=headers)


@router.get("/export/txt")
def export_book_txt(project_id: str) -> Response:
    try:
        res = svc.export_book_txt(project_id)
    except (ExportError, ChapterError, ProjectError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return _download(res, "text/plain; charset=utf-8")


@router.get("/export/chapters/{no}")
def export_chapter(project_id: str, no: int, format: str = Query(default="txt")) -> Response:
    try:
        res = svc.export_chapter(project_id, no, format)
    except (ExportError, ChapterError, ProjectError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    media = "text/markdown; charset=utf-8" if str(res["filename"]).endswith(".md") else "text/plain; charset=utf-8"
    return _download(res, media)

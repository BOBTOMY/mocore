"""TXT 旧稿导入接口：先预览切章结果，再作为新作品导入继续写。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import importer as svc
from ..services.importer import TxtImportError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects", tags=["import"], dependencies=[Depends(get_current_user)])


class TxtPreviewPayload(BaseModel):
    filename: str = ""
    content_b64: str


class TxtImportPayload(BaseModel):
    filename: str = ""
    content_b64: str
    name: str = ""
    genre_line: str = "shuang-gan"
    idea: str = ""


def _http(exc: TxtImportError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.post("/import-txt/preview")
def preview_txt(payload: TxtPreviewPayload) -> dict:
    try:
        return svc.preview(payload.filename, payload.content_b64)
    except (TxtImportError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/import-txt")
def import_txt(payload: TxtImportPayload) -> dict:
    try:
        return svc.import_txt(payload.filename, payload.content_b64, payload.name, payload.genre_line, payload.idea)
    except (TxtImportError, ProjectError) as exc:
        raise _http(exc) from exc

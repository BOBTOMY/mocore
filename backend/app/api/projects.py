"""作品（项目）CRUD —— 文件真源，接口只做校验与读写 project.yaml。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import projects as svc
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects", tags=["projects"], dependencies=[Depends(get_current_user)])


class ProjectCreate(BaseModel):
    name: str = ""
    idea: str = ""
    genre_line: str


class ProjectPatch(BaseModel):
    name: str | None = None
    idea: str | None = None
    genre_line: str | None = None
    status: str | None = None


def _http(exc: ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("")
def list_projects() -> dict:
    items = svc.list_projects()
    return {"items": items, "total": len(items)}


@router.post("", status_code=201)
def create_project(payload: ProjectCreate) -> dict:
    try:
        return svc.create_project(payload.name, payload.idea, payload.genre_line)
    except ProjectError as exc:
        raise _http(exc) from exc


@router.get("/{project_id}")
def get_project(project_id: str) -> dict:
    try:
        return svc.get_project(project_id)
    except ProjectError as exc:
        raise _http(exc) from exc


@router.patch("/{project_id}")
def patch_project(project_id: str, payload: ProjectPatch) -> dict:
    try:
        return svc.update_project(project_id, **payload.model_dump(exclude_unset=True))
    except ProjectError as exc:
        raise _http(exc) from exc


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, confirm: str = Query(default="", description="确认书名，需与作品名一致")):
    try:
        svc.delete_project(project_id, confirm)
    except ProjectError as exc:
        raise _http(exc) from exc

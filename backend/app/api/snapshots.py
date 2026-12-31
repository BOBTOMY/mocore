"""快照备份接口：列出 / 创建 / 恢复 / 删除。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import snapshots as svc
from ..services.projects import ProjectError
from ..services.snapshots import SnapshotError

router = APIRouter(prefix="/projects/{project_id}/snapshots", tags=["snapshots"], dependencies=[Depends(get_current_user)])


class SnapshotPayload(BaseModel):
    note: str = ""


def _http(exc: SnapshotError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("")
def list_snapshots(project_id: str) -> dict:
    try:
        return svc.list_snapshots(project_id)
    except (SnapshotError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("", status_code=201)
def create_snapshot(project_id: str, payload: SnapshotPayload | None = None) -> dict:
    try:
        return svc.create_snapshot(project_id, (payload.note if payload else "") or "")
    except (SnapshotError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/{snap_id}/restore")
def restore_snapshot(project_id: str, snap_id: str) -> dict:
    try:
        return svc.restore_snapshot(project_id, snap_id)
    except (SnapshotError, ProjectError) as exc:
        raise _http(exc) from exc


@router.delete("/{snap_id}")
def delete_snapshot(project_id: str, snap_id: str) -> dict:
    try:
        return svc.delete_snapshot(project_id, snap_id)
    except (SnapshotError, ProjectError) as exc:
        raise _http(exc) from exc

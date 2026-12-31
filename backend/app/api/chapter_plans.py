"""滚动分章规划接口：批次清单、单批存档预览（生成 / 修改 / 确认沿用 /stages/plan_chapters 系列）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..deps import get_current_user
from ..services import chapter_plans as svc
from ..services.pipeline import PipelineError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}/chapter-plans", tags=["chapter-plans"], dependencies=[Depends(get_current_user)])


@router.get("")
def list_batches(project_id: str) -> dict:
    try:
        return svc.list_batches(project_id)
    except (PipelineError, ProjectError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/{batch_no}")
def get_batch(project_id: str, batch_no: int) -> dict:
    try:
        return svc.get_batch(project_id, batch_no)
    except (PipelineError, ProjectError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

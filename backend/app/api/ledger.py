"""四本账（记忆库）接口：四类账目列表 / 手动新增 / 编辑 / 确认 / 驳回 / 删除，章节归纳与本章账本。"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..deps import get_current_user
from ..services import ledger as svc
from ..services.chapters import ChapterError
from ..services.ledger import LedgerError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}", tags=["ledger"], dependencies=[Depends(get_current_user)])


def _http(exc: LedgerError | ChapterError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/ledger")
def ledger_summary(project_id: str) -> dict:
    try:
        return svc.summary(project_id)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.get("/ledger/{kind}")
def list_ledger(
    project_id: str,
    kind: str,
    confirm: str | None = Query(default=None),
    q: str | None = Query(default=None),
    chapter: int | None = Query(default=None),
) -> dict:
    try:
        return svc.list_items(project_id, kind, confirm=confirm, q=q, chapter=chapter)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/ledger/{kind}")
def create_ledger_item(project_id: str, kind: str, payload: dict = Body(...)) -> dict:
    try:
        return svc.create_item(project_id, kind, payload)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.patch("/ledger/{kind}/{item_id}")
def update_ledger_item(project_id: str, kind: str, item_id: str, payload: dict = Body(...)) -> dict:
    try:
        return svc.update_item(project_id, kind, item_id, payload)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.delete("/ledger/{kind}/{item_id}")
def delete_ledger_item(project_id: str, kind: str, item_id: str) -> dict:
    try:
        return svc.delete_item(project_id, kind, item_id)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/ledger/{kind}/{item_id}/confirm")
def confirm_ledger_item(project_id: str, kind: str, item_id: str) -> dict:
    try:
        return svc.confirm_item(project_id, kind, item_id)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/ledger/{kind}/{item_id}/reject")
def reject_ledger_item(project_id: str, kind: str, item_id: str) -> dict:
    try:
        return svc.reject_item(project_id, kind, item_id)
    except (LedgerError, ProjectError) as exc:
        raise _http(exc) from exc


@router.get("/chapters/{no}/ledger")
def chapter_ledger(project_id: str, no: int) -> dict:
    try:
        return svc.chapter_ledger(project_id, no)
    except (LedgerError, ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/chapters/{no}/ledger/extract")
async def extract_chapter_ledger(project_id: str, no: int) -> dict:
    try:
        return await svc.extract_delta(project_id, no)
    except (LedgerError, ChapterError, ProjectError) as exc:
        raise _http(exc) from exc

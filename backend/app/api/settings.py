"""设置：存储与书稿目录。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..core.config import settings
from ..deps import get_current_user
from ..services.storage import disk_info, ensure_writable_dir

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(get_current_user)])


class StoragePayload(BaseModel):
    books_dir: str


def _storage_info() -> dict:
    ok, err = ensure_writable_dir(settings.books_dir)
    return {
        "data_dir": str(settings.data_dir),
        "books_dir": str(settings.books_dir),
        "default_books_dir": str(settings.default_books_dir),
        "writable": ok,
        "error": err,
        "disk": disk_info(settings.books_dir),
    }


@router.get("/storage")
def get_storage() -> dict:
    return _storage_info()


@router.put("/storage")
def put_storage(payload: StoragePayload) -> dict:
    target = Path(payload.books_dir).expanduser()
    if not target.is_absolute():
        raise HTTPException(status_code=422, detail="书稿目录请填写绝对路径")
    ok, err = ensure_writable_dir(target)
    if not ok:
        raise HTTPException(status_code=400, detail=f"该目录不可写：{err or target}")
    settings.set_books_dir(target)
    return _storage_info()

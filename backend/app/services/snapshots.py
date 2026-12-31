"""快照备份：把作品目录（project.yaml、锚点、规划与章节、四本账、运行状态）打成 zip 存进 <作品>/snapshots/，可列出 / 恢复 / 删除。"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import projects as projects_svc

_INCLUDE_DIRS = ("anchors", "stages", "chapters", "ledger")
_INCLUDE_FILES = ("project.yaml",)
_MOCORE_FILES = ("pipeline.json", "chapters.json", "usage.jsonl")
_SNAP_ID_RE = re.compile(r"^snap-\d{8}-\d{6}(?:-\d{2})?$")
MAX_SNAPSHOTS = 30


class SnapshotError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "SNAPSHOT_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _snap_dir(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / "snapshots"


def _index_path(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / ".mocore" / "snapshots.json"


def _now() -> str:
    return projects_svc._now()


def _load_index(project_id: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(_index_path(project_id).read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("items") if isinstance(data, dict) else data
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _save_index(project_id: str, items: list[dict[str, Any]]) -> None:
    path = _index_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def create_snapshot(project_id: str, note: str = "") -> dict[str, Any]:
    project = projects_svc.load_project(project_id)
    book = projects_svc.project_dir(project_id)
    snap_dir = _snap_dir(project_id)
    snap_dir.mkdir(parents=True, exist_ok=True)

    now = _now()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    snap_id = f"snap-{stamp}"
    n = 2
    while (snap_dir / f"{snap_id}.zip").exists():
        snap_id = f"snap-{stamp}-{n:02d}"
        n += 1
    filename = f"{snap_id}.zip"
    target = snap_dir / filename
    tmp = snap_dir / (filename + ".tmp")

    files: list[Path] = []
    for name in _INCLUDE_FILES:
        p = book / name
        if p.is_file():
            files.append(p)
    for d in _INCLUDE_DIRS:
        base = book / d
        if base.is_dir():
            files.extend(p for p in sorted(base.rglob("*")) if p.is_file())
    mocore = book / ".mocore"
    for name in _MOCORE_FILES:
        p = mocore / name
        if p.is_file():
            files.append(p)

    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, p.relative_to(book).as_posix())
    tmp.replace(target)

    meta: dict[str, Any] = {
        "id": snap_id,
        "file": filename,
        "created_at": now,
        "note": (note or "").strip()[:80],
        "size": target.stat().st_size,
        "files": len(files),
        "chapter_count": int(project.get("chapter_count") or 0),
        "word_count": int(project.get("word_count") or 0),
    }
    items = _load_index(project_id)
    items.insert(0, meta)
    while len(items) > MAX_SNAPSHOTS:
        old = items.pop()
        try:
            (snap_dir / str(old.get("file") or "")).unlink(missing_ok=True)
        except OSError:
            pass
    _save_index(project_id, items)
    return meta


def list_snapshots(project_id: str) -> dict[str, Any]:
    projects_svc.load_project(project_id)
    snap_dir = _snap_dir(project_id)
    items: list[dict[str, Any]] = []
    for it in _load_index(project_id):
        f = snap_dir / str(it.get("file") or "")
        items.append({**it, "exists": f.is_file()})
    return {"items": items, "max": MAX_SNAPSHOTS}


def _find(project_id: str, snap_id: str) -> tuple[dict[str, Any], Path]:
    if not _SNAP_ID_RE.match(snap_id or ""):
        raise SnapshotError(404, "快照不存在（可能已被删除）")
    for it in _load_index(project_id):
        if it.get("id") == snap_id:
            path = _snap_dir(project_id) / str(it.get("file") or f"{snap_id}.zip")
            if not path.is_file():
                raise SnapshotError(404, "快照文件不存在（可能已被删除）")
            return it, path
    raise SnapshotError(404, "快照不存在（可能已被删除）")


def restore_snapshot(project_id: str, snap_id: str) -> dict[str, Any]:
    """把快照里的书稿内容覆盖回作品目录：只替换 anchors/ stages/ chapters/ ledger/ 与 project.yaml、.mocore 运行态文件；
    保留 snapshots/（含快照本身）、exports/ 与其它未纳入快照的文件。"""
    projects_svc.load_project(project_id)
    meta, path = _find(project_id, snap_id)
    book = projects_svc.project_dir(project_id)
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SnapshotError(422, f"快照文件损坏，无法恢复：{exc}") from exc
    with zf:
        for n in zf.namelist():
            parts = Path(n).parts
            if n.startswith("/") or "\\" in n or ".." in parts or (parts and ":" in parts[0]):
                raise SnapshotError(422, "快照内容不合法，已拒绝恢复")
        with tempfile.TemporaryDirectory(dir=str(book.parent)) as tmp:
            tmpdir = Path(tmp)
            zf.extractall(tmpdir)
            for d in _INCLUDE_DIRS:
                src = tmpdir / d
                dst = book / d
                if dst.exists():
                    shutil.rmtree(dst)
                if src.is_dir():
                    shutil.copytree(src, dst)
            for name in _INCLUDE_FILES:
                src = tmpdir / name
                if src.is_file():
                    shutil.copy2(src, book / name)
            mocore_dst = book / ".mocore"
            mocore_dst.mkdir(parents=True, exist_ok=True)
            for name in _MOCORE_FILES:
                src = tmpdir / ".mocore" / name
                dst = mocore_dst / name
                if src.is_file():
                    shutil.copy2(src, dst)
                elif dst.exists():
                    dst.unlink()
    return {"snapshot": meta, "project": projects_svc.get_project(project_id)}


def delete_snapshot(project_id: str, snap_id: str) -> dict[str, Any]:
    projects_svc.load_project(project_id)
    _, path = _find(project_id, snap_id)
    try:
        path.unlink()
    except OSError:
        pass
    items = [x for x in _load_index(project_id) if x.get("id") != snap_id]
    _save_index(project_id, items)
    return {"deleted": snap_id}

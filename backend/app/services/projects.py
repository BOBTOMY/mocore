"""作品（项目）的纯文本存储：<books_dir>/<project_id>/project.yaml 是唯一真源。

目录结构与 docs/02-技术方案设计.md §4.1 对齐，M0 只创建骨架目录与 project.yaml。
"""
from __future__ import annotations

import re
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ..core.config import settings

GENRE_LINES: dict[str, dict[str, str]] = {
    "shuang-gan": {"name": "爽感线", "desc": "打脸逆袭、系统、都市玄幻。压抑—释放，章章有钩子。"},
    "zhi-gan": {"name": "质感线", "desc": "历史、权谋、悬疑、行业。智斗反转，白描克制。"},
    "qing-gan": {"name": "情感女频线", "desc": "言情、甜宠、虐恋。暧昧拉扯，关系弧线与名场面。"},
}
STATUSES = ("ideating", "writing", "paused", "completed")
STAGES = (
    "idea",
    "concept",
    "character_seed",
    "plan_volumes",
    "plan_chapters",
    "chapter_frame",
    "draft",
    "review",
    "finalize",
)

PROJECT_ID_RE = re.compile(r"^prj_[0-9a-f]{6}$")
NAME_MAX = 60
IDEA_MAX = 2000
TITLE_FALLBACK = "未命名作品"

SUBDIRS = ("anchors", "stages", "chapters", "ledger", "snapshots", "exports", ".mocore/locks")


class ProjectError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _validate_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        return TITLE_FALLBACK
    if len(name) > NAME_MAX:
        raise ProjectError(422, f"书名最多 {NAME_MAX} 个字")
    return name


def _validate_line(genre_line: str) -> str:
    if genre_line not in GENRE_LINES:
        raise ProjectError(422, "线路只能是 shuang-gan / zhi-gan / qing-gan 之一")
    return genre_line


def _project_dir(project_id: str) -> Path:
    if not PROJECT_ID_RE.match(project_id):
        raise ProjectError(404, "作品不存在")
    return settings.books_dir / project_id


def _yaml_path(project_id: str) -> Path:
    return _project_dir(project_id) / "project.yaml"


def _load(project_id: str) -> dict[str, Any]:
    path = _yaml_path(project_id)
    if not path.is_file():
        raise ProjectError(404, "作品不存在")
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ProjectError(500, f"project.yaml 读取失败：{exc}") from exc
    if not isinstance(data, dict):
        raise ProjectError(500, "project.yaml 内容不合法")
    return data


def _dump(project: dict[str, Any]) -> None:
    path = _yaml_path(project["id"])
    text = yaml.safe_dump(project, allow_unicode=True, sort_keys=False)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _summary(project: dict[str, Any]) -> dict[str, Any]:
    stage = project.get("current_stage", "idea")
    data: dict[str, Any] = {
        "id": project.get("id"),
        "name": project.get("name"),
        "idea": project.get("idea", ""),
        "genre_line": project.get("genre_line"),
        "status": project.get("status", "ideating"),
        "current_stage": stage,
        "stage_index": STAGES.index(stage) if stage in STAGES else 0,
        "word_count": int(project.get("word_count") or 0),
        "chapter_count": int(project.get("chapter_count") or 0),
        "created_at": project.get("created_at"),
        "updated_at": project.get("updated_at"),
    }
    if project.get("imported_from"):
        data["imported_from"] = project["imported_from"]
    return data


def create_project(name: str, idea: str, genre_line: str) -> dict[str, Any]:
    name = _validate_name(name or "")
    genre_line = _validate_line(genre_line)
    idea = (idea or "").strip()
    if len(idea) > IDEA_MAX:
        raise ProjectError(422, f"一句话脑洞最多 {IDEA_MAX} 个字")

    books_dir = settings.books_dir
    books_dir.mkdir(parents=True, exist_ok=True)

    project_id = ""
    for _ in range(20):
        candidate = f"prj_{secrets.token_hex(3)}"
        if not (books_dir / candidate).exists():
            project_id = candidate
            break
    if not project_id:
        raise ProjectError(500, "生成作品编号失败，请重试")

    root = books_dir / project_id
    root.mkdir(parents=True)
    for sub in SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)

    now = _now()
    project: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "idea": idea,
        "genre_line": genre_line,
        "status": "ideating",
        "current_stage": "idea",
        "word_count": 0,
        "chapter_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    _dump(project)
    return _summary(project)


def list_projects() -> list[dict[str, Any]]:
    books_dir = settings.books_dir
    if not books_dir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for child in books_dir.iterdir():
        if not child.is_dir() or not PROJECT_ID_RE.match(child.name):
            continue
        try:
            project = _load(child.name)
        except ProjectError:
            continue
        items.append(_summary(project))
    items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return items


def get_project(project_id: str) -> dict[str, Any]:
    return _summary(_load(project_id))


def update_project(project_id: str, **patch: Any) -> dict[str, Any]:
    project = _load(project_id)
    changed = False
    if "name" in patch and patch["name"] is not None:
        project["name"] = _validate_name(patch["name"])
        changed = True
    if "genre_line" in patch and patch["genre_line"] is not None:
        project["genre_line"] = _validate_line(patch["genre_line"])
        changed = True
    if "status" in patch and patch["status"] is not None:
        if patch["status"] not in STATUSES:
            raise ProjectError(422, "状态只能是 ideating / writing / paused / completed")
        project["status"] = patch["status"]
        changed = True
    if "idea" in patch and patch["idea"] is not None:
        idea = str(patch["idea"]).strip()
        if len(idea) > IDEA_MAX:
            raise ProjectError(422, f"一句话脑洞最多 {IDEA_MAX} 个字")
        project["idea"] = idea
        changed = True
    if changed:
        project["updated_at"] = _now()
        _dump(project)
    return _summary(project)


def delete_project(project_id: str, confirm: str) -> None:
    project = _load(project_id)
    if confirm != project.get("name"):
        raise ProjectError(400, "确认书名不匹配，未删除")
    shutil.rmtree(_project_dir(project_id))


# ---------------------------------------------------------------------------
# M1 起新增的公共访问器（流水线等模块复用这里的路径与原子写）

STAGE_NAMES: dict[str, str] = {
    "idea": "构思",
    "concept": "深化构思",
    "character_seed": "人物种子",
    "plan_volumes": "分卷架构",
    "plan_chapters": "章目录",
    "chapter_frame": "章框架",
    "draft": "初稿",
    "review": "审查",
    "finalize": "定稿",
}


def project_dir(project_id: str) -> Path:
    return _project_dir(project_id)


def load_project(project_id: str) -> dict[str, Any]:
    return _load(project_id)


def save_project(project_id: str, project: dict[str, Any]) -> None:
    """写回 project.yaml；文件名里的 id 以 project['id'] 为准。"""
    project["id"] = project_id
    _dump(project)


def touch_project(project_id: str, **fields: Any) -> dict[str, Any]:
    """局部更新 project.yaml 字段并刷新 updated_at。"""
    project = _load(project_id)
    project.update(fields)
    project["updated_at"] = _now()
    _dump(project)
    return project

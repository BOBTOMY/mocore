"""规则包接口：列出内置规则包、查看 / 编辑自定义覆盖、恢复内置。"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..core.config import settings
from ..deps import get_current_user
from ..services import rules as svc
from ..services.rules import RULES_DIR

router = APIRouter(prefix="/rules", tags=["rules"], dependencies=[Depends(get_current_user)])

MAX_RULE_CHARS = 30000

STAGE_LABEL: dict[str, str] = {
    "idea": "构思",
    "concept": "深化构思",
    "character_seed": "人物种子",
    "plan_volumes": "分卷架构",
    "plan_chapters": "章目录",
    "chapter_frame": "章框架",
    "draft": "初稿",
    "review": "审查",
    "finalize": "定稿",
    "summary": "账本回写",
    "g07_judge": "结构废片判定",
    "style_card": "文风锚定卡规范",
}
STAGE_ORDER: list[str] = ["idea", "concept", "character_seed", "plan_volumes", "plan_chapters", "chapter_frame", "draft", "review", "finalize", "summary", "g07_judge", "style_card"]
LINE_LABEL: dict[str, str] = {"common": "通用", "shuang-gan": "爽感线", "zhi-gan": "质感线", "qing-gan": "情感女频线"}
LINES = ("shuang-gan", "zhi-gan", "qing-gan")


class RulePayload(BaseModel):
    content: str = ""


def _title(text: str, fallback: str) -> str:
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()[:80]
    return fallback


def _describe(name: str) -> tuple[str, str, str]:
    """文件名 → (stage, line, 标题 fallback)。"""
    stem = name[:-3] if name.endswith(".md") else name
    if stem == "style_card":
        return "style_card", "common", "文风锚定卡规范"
    if stem.endswith("_common"):
        return stem[: -len("_common")], "common", stem[: -len("_common")]
    for ln in LINES:
        if stem.endswith("_" + ln):
            return stem[: -len(ln) - 1], ln, stem
    return stem, "common", stem


def _mtime(path: Path) -> str | None:
    import datetime

    try:
        ts = path.stat().st_mtime
    except OSError:
        return None
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _info(name: str, with_content: bool = False) -> dict:
    builtin_path = RULES_DIR / name
    builtin_text = builtin_path.read_text("utf-8") if builtin_path.is_file() else ""
    path, edited = svc.resolve_rule(name)
    content = path.read_text("utf-8") if path is not None else ""
    stage, line, fallback = _describe(name)
    data: dict = {
        "name": name,
        "stage": stage,
        "stage_label": STAGE_LABEL.get(stage, stage),
        "line": line,
        "line_label": LINE_LABEL.get(line, line),
        "title": _title(content, fallback),
        "edited": edited,
        "size": len(content),
        "updated_at": _mtime(path) if path is not None else None,
    }
    if with_content:
        data.update({"content": content, "builtin_content": builtin_text, "builtin_title": _title(builtin_text, fallback), "max_chars": MAX_RULE_CHARS})
    return data


def _get_name(name: str) -> str:
    try:
        return svc.safe_rule_name(name)
    except LookupError:
        raise HTTPException(status_code=404, detail="规则包不存在") from None


def _write_override(name: str, content: str) -> Path:
    d = svc.custom_rules_dir()
    d.mkdir(parents=True, exist_ok=True)
    target = d / name
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(target)
    return target


@router.get("")
def list_rules() -> dict:
    order = {s: i for i, s in enumerate(STAGE_ORDER)}
    items = []
    for name in svc.builtin_rule_names():
        info = _info(name)
        items.append(info)
    items.sort(key=lambda x: (order.get(x["stage"], 99), 0 if x["line"] == "common" else 1, x["name"]))
    return {
        "items": items,
        "custom_dir": str(svc.custom_rules_dir()),
        "edited_count": sum(1 for x in items if x["edited"]),
        "stage_labels": STAGE_LABEL,
    }


@router.get("/{name}")
def get_rule(name: str) -> dict:
    return _info(_get_name(name), with_content=True)


@router.put("/{name}")
def put_rule(name: str, payload: RulePayload) -> dict:
    name = _get_name(name)
    content = (payload.content or "").strip()
    if not content:
        raise HTTPException(status_code=422, detail="规则包内容不能为空")
    if len(content) > MAX_RULE_CHARS:
        raise HTTPException(status_code=422, detail=f"规则包过长（上限 {MAX_RULE_CHARS} 字）")
    first = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
    if not first.startswith("# "):
        raise HTTPException(status_code=422, detail="规则包第一行需要是「# 标题」（Markdown 一级标题）")
    builtin_path = RULES_DIR / name
    builtin_text = builtin_path.read_text("utf-8").strip() if builtin_path.is_file() else ""
    custom_path = svc.custom_rules_dir() / name
    if content == builtin_text:
        # 与内置一致 → 不保留覆盖文件（视为恢复内置）
        try:
            custom_path.unlink()
        except FileNotFoundError:
            pass
    else:
        _write_override(name, content + "\n")
    return _info(name, with_content=True)


@router.delete("/{name}")
def reset_rule(name: str) -> dict:
    name = _get_name(name)
    custom_path = svc.custom_rules_dir() / name
    try:
        custom_path.unlink()
    except FileNotFoundError:
        pass
    return _info(name, with_content=True)

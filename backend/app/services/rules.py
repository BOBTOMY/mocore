"""规则包读取：内置规则在 app/rules/builtin，自定义（覆盖）规则在 <数据根>/rules/<同名文件>。

同名文件自定义优先于内置；删掉自定义文件即恢复内置。加载顺序 common → line → 附加规则。
"""
from __future__ import annotations

import sys
from pathlib import Path

from ..core.config import settings


def _resolve_rules_dir() -> Path:
    here = Path(__file__).resolve().parent.parent / "rules" / "builtin"
    if here.is_dir():
        return here
    # PyInstaller 冻结包：数据文件放在 _MEIPASS/app/rules/builtin
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "app" / "rules" / "builtin"
        if bundled.is_dir():
            return bundled
    return here


RULES_DIR = _resolve_rules_dir()


def custom_rules_dir() -> Path:
    return settings.data_dir / "rules"


def builtin_rule_names() -> list[str]:
    if not RULES_DIR.is_dir():
        return []
    return sorted(p.name for p in RULES_DIR.glob("*.md") if p.is_file())


def safe_rule_name(name: str) -> str:
    """只允许内置规则包文件名（精确匹配），防止路径穿越。"""
    if not name or Path(name).name != name or "/" in name or "\\" in name or name not in builtin_rule_names():
        raise LookupError(name)
    return name


def resolve_rule(name: str) -> tuple[Path | None, bool]:
    """返回 (生效文件路径, 是否为自定义覆盖)。"""
    custom = custom_rules_dir() / name
    if custom.is_file():
        return custom, True
    builtin = RULES_DIR / name
    if builtin.is_file():
        return builtin, False
    return None, False


def rule_files(stage: str, genre_line: str) -> list[str]:
    names = [f"{stage}_common.md", f"{stage}_{genre_line}.md"]
    if stage == "concept":
        names.append("style_card.md")
    return names


def load_rules(stage: str, genre_line: str) -> tuple[str, list[str]]:
    """返回 (拼接后的规则文本, 已加载规则文件名列表)。自定义覆盖优先；缺失的规则文件跳过。"""
    parts: list[str] = []
    loaded: list[str] = []
    for name in rule_files(stage, genre_line):
        path, _ = resolve_rule(name)
        if path is not None:
            parts.append(path.read_text("utf-8").strip())
            loaded.append(name)
    return "\n\n---\n\n".join(parts), loaded

"""规则包读取：app/rules/builtin 下的 Markdown；加载顺序 common → line → 附加规则。"""
from __future__ import annotations

from pathlib import Path

RULES_DIR = Path(__file__).resolve().parent.parent / "rules" / "builtin"


def rule_files(stage: str, genre_line: str) -> list[str]:
    names = [f"{stage}_common.md", f"{stage}_{genre_line}.md"]
    if stage == "concept":
        names.append("style_card.md")
    return names


def load_rules(stage: str, genre_line: str) -> tuple[str, list[str]]:
    """返回 (拼接后的规则文本, 已加载规则文件名列表)。缺失的规则文件跳过。"""
    parts: list[str] = []
    loaded: list[str] = []
    for name in rule_files(stage, genre_line):
        path = RULES_DIR / name
        if path.is_file():
            parts.append(path.read_text("utf-8").strip())
            loaded.append(name)
    return "\n\n---\n\n".join(parts), loaded

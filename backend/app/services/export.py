"""导出：把已定稿章节导出为全书 TXT、单章 TXT / Markdown，并在作品目录 exports/ 留一份副本。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import chapters as chapters_svc
from . import projects as projects_svc
from .projects import ProjectError

_SAFE_RE = re.compile(r'[\\/:*?"<>|\r\n\t]+')


class ExportError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "EXPORT_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _safe_name(name: str, fallback: str = "未命名作品") -> str:
    s = _SAFE_RE.sub("_", (name or "").strip()).strip(" ._")
    return s[:60] or fallback


_H1_RE = re.compile(r"^\s*#\s+")


def _strip_h1(content: str) -> str:
    """去掉正文里的 Markdown 一级标题行（如「# 第 N 章 标题」）——TXT 里章标题单独成行，正文不再重复。"""
    lines = [ln for ln in (content or "").strip().splitlines() if not _H1_RE.match(ln)]
    return "\n".join(lines).strip()


def _write_copy(project_id: str, filename: str, text: str) -> Path:
    """在 <书稿目录>/exports/ 留一份导出副本（临时文件 → 原子替换）。"""
    exports_dir = projects_svc.project_dir(project_id) / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    target = exports_dir / filename
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    return target


def export_book_txt(project_id: str) -> dict[str, Any]:
    """导出全书 TXT：只含已定稿（finalize 已确认）的章节，按章号排序。"""
    project = projects_svc.load_project(project_id)
    chapters = chapters_svc.finalized_chapters(project_id)
    if not chapters:
        raise ExportError(409, "还没有已定稿的章节，确认第 1 章「定稿」后才能导出全书 TXT")
    title = project.get("name") or "未命名作品"
    total_words = sum(int(c["word_count"]) for c in chapters)
    parts: list[str] = [f"《{title}》", f"全书 {len(chapters)} 章 · 共 {total_words} 字", ""]
    for c in chapters:
        parts.append(f"第 {c['no']} 章 {c['title']}".strip())
        parts.append("")
        parts.append(_strip_h1(c["content"]))
        parts.append("")
        parts.append("")
    text = "\n".join(parts).rstrip() + "\n"
    filename = f"{_safe_name(title)}-全书.txt"
    _write_copy(project_id, filename, text)
    return {"filename": filename, "text": text, "chapters": len(chapters), "word_count": total_words}


def export_chapter(project_id: str, no: int, fmt: str = "txt") -> dict[str, Any]:
    """导出单章：txt（投稿格式）或 md（定稿原文）。只有已定稿的章节可以导出。"""
    projects_svc.load_project(project_id)
    fmt = (fmt or "txt").strip().lower()
    if fmt not in ("txt", "md"):
        raise ExportError(422, "导出格式只支持 txt 或 md")
    chapters_svc._find_item(project_id, no)  # 不在章目录里 → ChapterError 404
    chapters = chapters_svc.finalized_chapters(project_id)
    ch = next((c for c in chapters if c["no"] == no), None)
    if ch is None:
        raise ExportError(409, f"第 {no} 章还没有定稿，确认定稿后才能导出")
    base = f"第{no:04d}章-{_safe_name(ch['title'], '未命名')}"
    if fmt == "md":
        text = ch["content"].rstrip() + "\n"
    else:
        text = f"第 {no} 章 {ch['title']}\n\n{_strip_h1(ch['content'])}\n"
    filename = f"{base}.{fmt}"
    _write_copy(project_id, filename, text)
    return {"filename": filename, "text": text, "no": no, "title": ch["title"], "word_count": int(ch["word_count"])}

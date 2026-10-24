"""把命中的 regional rows 渲染成短小、可注入 user prompt 的參考區塊。"""

from __future__ import annotations

from collections.abc import Iterable

from .store import RegionalTerm


def render_terms(rows: Iterable[RegionalTerm]) -> str:
    """零命中回空串；有命中才插入，避免留下空標題。"""
    lines: list[str] = []
    for term in rows:
        domain = f"（{term.domain}）" if term.domain else ""
        lines.append(f"- {term.source} → {term.target}{domain}")
    if not lines:
        return ""
    return "\n".join(
        ("【區域用語參考（僅列本批命中；依語境判斷，不硬套）】", *lines)
    )

"""编者注记渲染：把 `Segment.meta["editor_notes"]` 依输出格式渲染成文本 / EPUB 脚注。

设计定位（见 `agents/editor_notes.py`）：注记是**译文之外的平行层**，因此本模块
只读不写：不改 `Segment`、不改译文 `target`，只把注记叠加到输出字符串上。

闸门只有一个：`Config.enabled_editor_note_kinds()` 的结果由调用方传入。空集
（总闸关闭 / 分闸全关）→ 一律不渲染，输出与关闭功能前逐位元组相同。渲染端**必须**
再按启用集过滤一次，避免关闭 preset 后残留在 state 里的旧注记泄漏到产物
（PRD 验收 3）。

两条 EPUB 路径共用本模块的标记/脚注 markup：

* 模板回填（`epub_writer._assemble_epub`、`_build_epub_from_html_templates`）按
  Segment 锚点插入段尾 ``<sup>`` 标记，章/资源末追加 ``<aside>`` 脚注区；
* 章节重建（`epub_writer._build_epub_from_chapters`）按段落追加标记，章末追加
  ``<aside>`` 脚注区。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from html import escape

from ..agents.editor_notes import (
    EDITOR_NOTE_PRESETS,
    EditorNote,
    kind_marker_label,
    validate_editor_notes,
)
from ..ingest.models import Chapter, Segment
from .writer_common import _paragraph_segment_groups

__all__ = [
    "EPUB_NOTE_NAMESPACE",
    "NOTE_ASIDE_CLASS",
    "NOTEREF_CLASS",
    "EpubNotePlan",
    "chapter_note_blocks",
    "chapter_paragraph_note_text",
    "epub_note_plan",
    "noteref_markup",
    "render_notes_for_segment",
    "segment_notes",
    "visible_notes",
]

# EPUB3 脚注语义所需的命名空间声明（缺失时 epub:type 不合法）。
EPUB_NOTE_NAMESPACE = "http://www.idpf.org/2007/ops"
# 段尾脚注标记 / 脚注区块的 CSS 类名（仅作样式挂载点，本模块不注入样式表）。
NOTEREF_CLASS = "tn-editor-note-ref"
NOTE_ASIDE_CLASS = "tn-editor-note"


@dataclass(frozen=True)
class EpubNotePlan:
    """一个物理 XHTML / 章节的 EPUB 脚注渲染计划。

    ``markup_by_anchor``：Segment 锚点 → 段尾 ``<sup>`` 标记串（同锚点可累积多条）；
    ``asides_html``：该文件末的 ``<aside>`` 脚注区串。
    """

    markup_by_anchor: dict[str, str] = field(default_factory=dict)
    asides_html: str = ""

    def is_empty(self) -> bool:
        """没有任何可见注记时返回 True（调用方据此走零改动路径）。"""
        return not self.markup_by_anchor and not self.asides_html


def _enabled_set(enabled_kinds: Iterable[str] | None) -> frozenset[str]:
    """把启用 kind 入参规整为集合；None/空 → 空集（渲染端默认关闭）。"""
    if not enabled_kinds:
        return frozenset()
    return frozenset(
        kind.strip() for kind in enabled_kinds if isinstance(kind, str) and kind.strip()
    )


def visible_notes(
    segment: Segment,
    enabled_kinds: Iterable[str] | None,
) -> list[EditorNote]:
    """返回该段**应当渲染**的注记列表（按落盘顺序）。

    生成端已过三闸，此处仍复跑 `validate_editor_notes`：state 可被人工编辑 /
    旧版本写入，渲染端不能信任输入。校验成本极低（纯字符串判断，零 LLM）。
    kind 不在启用集内的注记在此被丢弃（关闭 preset 后残留注记不渲染）。
    """
    kinds = _enabled_set(enabled_kinds)
    if not kinds:
        return []
    raw = segment.meta.get("editor_notes")
    if not raw:
        return []
    return validate_editor_notes(raw, segment.source, kinds)


# 兼容别名：语义就是「该段可见注记」，沿用 segment 命名便于调用方阅读。
segment_notes = visible_notes


def _inline_note(note: EditorNote) -> str:
    """渲染单条注记的行内文本；未注册 kind（标签缺失）返回空串。"""
    label = kind_marker_label(note.kind)
    if not label:
        return ""
    return f"〔{label}：{note.text}〕"


def render_notes_for_segment(
    segment: Segment,
    enabled_kinds: Iterable[str] | None,
    fmt: str = "txt",
) -> str:
    """把一段的可见注记渲染成**行内文本**（追加到该段译文之后）。

    ``fmt="txt"`` → ``〔編注：…〕`` / ``〔編補：…〕``（按落盘顺序拼接）。
    ``fmt="epub"`` → 同一种行内文本，仅在「拿不到锚点、无法插脚注标记」的降级路径
    使用；正常 EPUB 路径走 :func:`epub_note_plan` / :func:`chapter_note_blocks`
    产出脚注标记。

    未知格式 fail-loud（防拼错静默失效）。
    """
    if fmt not in {"txt", "epub"}:
        raise ValueError(f"不支持的注记渲染格式：{fmt}（支持 txt / epub）")
    return "".join(_inline_note(note) for note in visible_notes(segment, enabled_kinds))


def chapter_paragraph_note_text(
    chapter: Chapter,
    enabled_kinds: Iterable[str] | None,
) -> list[str]:
    """按段落返回行内注记文本，与 ``_merged_paragraphs`` 的段落顺序一一对位。

    纯文本输出用：每段的多条注记按落盘顺序拼在该段译文末尾。
    """
    return [
        "".join(_inline_note(note) for note in _group_notes(group, enabled_kinds))
        for group in _paragraph_segment_groups(chapter)
    ]


def _group_notes(
    group: Sequence[Segment],
    enabled_kinds: Iterable[str] | None,
) -> list[EditorNote]:
    """展平一个段落组内所有段的可见注记（保持段内、段的原始顺序）。"""
    return [note for segment in group for note in visible_notes(segment, enabled_kinds)]


def noteref_markup(fn_id: str, label: str, number: int) -> str:
    """段尾脚注标记：``<sup><a epub:type="noteref" href="#fn…">〔編注3〕</a></sup>``。"""
    text = f"〔{label}{number}〕" if label else f"〔{number}〕"
    safe_id = escape(fn_id, quote=True)
    return (
        f'<sup class="{NOTEREF_CLASS}">'
        f'<a epub:type="noteref" href="#{safe_id}" id="{safe_id}-ref">'
        f"{escape(text)}</a></sup>"
    )


def note_aside_markup(fn_id: str, note: EditorNote, label: str | None = None) -> str:
    """章末脚注区块：``<aside epub:type="footnote" id="fn…">``，正文后附原文引例。"""
    marker = kind_marker_label(note.kind) if label is None else label
    # 引文標籤依 preset 的輸入面分派（2026-11-01 主上定案）：source-based 的 quote 是
    # 原文子串（語文教學／文義補充），tgt-only 的是譯文子串——標成「原文」會誤導讀者。
    preset = EDITOR_NOTE_PRESETS.get(note.preset)
    quote_label = "原文" if preset is not None and preset.text_base == "source+target" else "引文"
    quote = f"（{quote_label}：「{escape(note.quote)}」）" if note.quote else ""
    return (
        f'<aside epub:type="footnote" id="{escape(fn_id, quote=True)}" '
        f'class="{NOTE_ASIDE_CLASS}"><p>【{escape(marker)}】'
        f"{escape(note.text)}{quote}</p></aside>"
    )


def _note_markup_pair(
    notes: Sequence[EditorNote],
    *,
    prefix: str,
    number: int,
) -> tuple[str, str, int]:
    """为一组注记连续编号，返回 ``(段尾标记串, 脚注区串, 下一个编号)``。"""
    if not notes:
        return "", "", number
    refs: list[str] = []
    asides: list[str] = []
    for note in notes:
        fn_id = f"fn-{prefix}{number}" if prefix else f"fn-{number}"
        label = kind_marker_label(note.kind)
        refs.append(noteref_markup(fn_id, label, number))
        asides.append(note_aside_markup(fn_id, note, label))
        number += 1
    return "".join(refs), "".join(asides), number


def epub_note_plan(
    segments: Sequence[Segment],
    enabled_kinds: Iterable[str] | None,
    *,
    prefix: str = "",
) -> EpubNotePlan:
    """按 Segment 锚点生成 EPUB 脚注计划（模板回填路径用）。

    cont 续段没有自己的锚点，其注记归并到前一个锚点（与 `_segment_render_maps`
    的译文合并规则一致）；无锚点的段不产出标记（其正文本来就不在该模板里）。
    """
    markup: dict[str, str] = {}
    asides: list[str] = []
    number = 1
    current_anchor: str | None = None
    for segment in segments:
        if not (segment.cont and current_anchor is not None):
            current_anchor = segment.anchor or None
        anchor = current_anchor
        if anchor is None:
            continue
        notes = visible_notes(segment, enabled_kinds)
        if not notes:
            continue
        ref_markup, aside_markup, number = _note_markup_pair(
            notes, prefix=prefix, number=number
        )
        markup[anchor] = markup.get(anchor, "") + ref_markup
        asides.append(aside_markup)
    return EpubNotePlan(markup_by_anchor=markup, asides_html="".join(asides))


def chapter_note_blocks(
    chapter: Chapter,
    enabled_kinds: Iterable[str] | None,
    *,
    prefix: str = "",
) -> tuple[list[str], str]:
    """按段落生成 EPUB 脚注计划（章节重建路径用）。

    返回 ``(每段的段尾标记串列表, 章末脚注区串)``；标记列表与
    ``_merged_paragraphs`` 的段落顺序一一对位（可直接按段落下标取用）。
    """
    refs: list[str] = []
    asides: list[str] = []
    number = 1
    for group in _paragraph_segment_groups(chapter):
        ref_markup, aside_markup, number = _note_markup_pair(
            _group_notes(group, enabled_kinds), prefix=prefix, number=number
        )
        refs.append(ref_markup)
        asides.append(aside_markup)
    return refs, "".join(asides)

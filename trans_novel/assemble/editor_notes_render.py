"""编者注记渲染：把 `Segment.meta["editor_notes"]` 依输出格式渲染成文本 / EPUB 注记卡片。

设计定位（见 `agents/editor_notes.py`）：注记是**译文之外的平行层**，因此本模块
只读不写：不改 `Segment`、不改译文 `target`，只把注记叠加到输出字符串上。

闸门只有一个：`Config.enabled_editor_note_kinds()` 的结果由调用方传入。空集
（总闸关闭 / 分闸全关）→ 一律不渲染，输出与关闭功能前逐位元组相同。渲染端**必须**
再按启用集过滤一次，避免关闭 preset 后残留在 state 里的旧注记泄漏到产物
（PRD 验收 3）。

EPUB 注记的呈现形狀（2026-11-01 主上定案 **取代** 旧脚注机制）：

* 模板回填（`epub_writer._assemble_epub`、`_build_epub_from_html_templates`）按
  Segment 锚点生成**行内内缩卡片**，插在该段（或该段对话泡泡）之后；
* 章节重建（`epub_writer._build_epub_from_chapters`）按段落生成同一種卡片。

卡片是 `<blockquote class="tn-note">`：外层承载「注记正文」，内层
`<blockquote class="tn-note-supplement">` 承载原文引例（對應「摘要 → 補充」兩級
內縮）。舊的 `<sup>` 段尾標記 + 章末 `<aside epub:type="footnote">` 腳註機制
**已整套退役**（2026-11-01 主上定案：內縮卡片取代，不是並存），因此 EPUB 也不再
需要 `xmlns:epub` 宣告。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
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
    "NOTE_CARD_CLASS",
    "NOTE_CARD_LABEL_CLASS",
    "NOTE_CARD_SUPPLEMENT_CLASS",
    "NOTE_CARD_TEXT_CLASS",
    "NOTE_CSS",
    "chapter_note_cards",
    "chapter_paragraph_note_text",
    "epub_note_cards_by_anchor",
    "note_card_markup",
    "render_notes_for_segment",
    "segment_notes",
    "visible_notes",
]

# 行内注记卡片的 CSS 类名（模板路径与重建路径共用同一组类名与样式）。
NOTE_CARD_CLASS = "tn-note"
NOTE_CARD_LABEL_CLASS = "tn-note-label"
NOTE_CARD_TEXT_CLASS = "tn-note-text"
NOTE_CARD_SUPPLEMENT_CLASS = "tn-note-supplement"

# 注记卡片样式：iBooks 浮卡觀感，但常駐在版面上而非點擊彈出。
#
# 兩條硬約束（改樣式時不得違反）：
#   1. 禁用 float / position: fixed / absolute —— EPUB 無可靠 modal，直書下的
#      浮動與定位行為未驗證（見 `dialog_render` 的同名約束）。
#   2. 內縮靠 `margin-inline-start`，不靠 `padding`，這樣巢狀的補充引例才能
#      再往內一級（讀者看到「摘要 → 補充」兩段層級）。
NOTE_CSS = """\
blockquote.tn-note {
  display: block;
  margin-block: 0.7em 0.9em;
  margin-inline-start: 1.5em;
  padding-block: 0.5em 0.55em;
  padding-inline: 0.75em;
  border-inline-start: 3px solid #c9b48a;
  border-radius: 6px;
  background-color: #fbf8f1;
  font-size: 0.9em;
  line-height: 1.6;
}
blockquote.tn-note > p.tn-note-label {
  margin: 0 0 0.2em;
  font-size: 0.86em;
  font-weight: 600;
  color: #8a6d3b;
  letter-spacing: 0.02em;
}
blockquote.tn-note > p.tn-note-text {
  margin: 0;
}
blockquote.tn-note > blockquote.tn-note-supplement {
  display: block;
  margin-block: 0.45em 0;
  margin-inline-start: 1.2em;
  padding: 0;
  border: 0;
  background: none;
  font-size: 0.94em;
  color: #6b6b6b;
}
@media (prefers-color-scheme: dark) {
  blockquote.tn-note {
    background-color: #26221b;
    border-inline-start-color: #8a6d3b;
  }
  blockquote.tn-note > p.tn-note-label {
    color: #d0b184;
  }
  blockquote.tn-note > blockquote.tn-note-supplement {
    color: #a8a8a8;
  }
}
"""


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
    ``fmt="epub"`` → 同一种行内文本，仅在「拿不到锚点/段落位置、无法插卡片」的
    降级路径使用；正常 EPUB 路径走 :func:`epub_note_cards_by_anchor`（模板回填）
    或 :func:`chapter_note_cards`（章节重建）产出卡片。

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


def chapter_note_cards(
    chapter: Chapter,
    enabled_kinds: Iterable[str] | None,
) -> list[str]:
    """按段落返回行內注記卡片串，與 ``_merged_paragraphs`` 的段落順序一一對位。

    章節重建路徑用：每段的多條卡片依落盤順序串接，插在該段 ``</p>`` 之後。
    空集 → 每段都是空串（呼叫方據此走零改動路徑）。
    """
    return [
        "".join(note_card_markup(note) for note in _group_notes(group, enabled_kinds))
        for group in _paragraph_segment_groups(chapter)
    ]


def _quote_supplement(note: EditorNote) -> str:
    """渲染注记的引文補充串（``（原文：「…」）``）；無引文回空串。

    引文標籤依 preset 的輸入面分派（2026-11-01 主上定案）：source-based 的 quote
    是原文子串（語文教學／文義補充），tgt-only 的是譯文子串——標成「原文」會誤導
    讀者。卡片與腳註兩條渲染路徑共用此分派，不得各寫一份。
    """
    if not note.quote:
        return ""
    preset = EDITOR_NOTE_PRESETS.get(note.preset)
    quote_label = "原文" if preset is not None and preset.text_base == "source+target" else "引文"
    return f"（{quote_label}：「{escape(note.quote)}」）"


def note_card_markup(note: EditorNote, label: str | None = None) -> str:
    """行内注记卡片：``<blockquote class="tn-note">``，巢狀 ``blockquote`` 承載引文。

    形狀對應「摘要 → 補充」兩級內縮：

    ``<blockquote class="tn-note">`` → ``【編注】`` + 注記正文
    ``<blockquote class="tn-note-supplement">`` → ``（原文：「…」）``

    未註冊 kind（標籤缺失）回空串——與 :func:`_inline_note` 的 fail-soft 語意一致，
    避免輸出 ``【】`` 空標籤。
    """
    marker = kind_marker_label(note.kind) if label is None else label
    if not marker:
        return ""
    quote = _quote_supplement(note)
    supplement = (
        f'<blockquote class="{NOTE_CARD_SUPPLEMENT_CLASS}">{quote}</blockquote>' if quote else ""
    )
    return (
        f'<blockquote class="{NOTE_CARD_CLASS} tn-note--{escape(note.kind, quote=True)}">'
        f'<p class="{NOTE_CARD_LABEL_CLASS}">【{escape(marker)}】</p>'
        f'<p class="{NOTE_CARD_TEXT_CLASS}">{escape(note.text)}</p>'
        f"{supplement}</blockquote>"
    )


def epub_note_cards_by_anchor(
    segments: Sequence[Segment],
    enabled_kinds: Iterable[str] | None,
) -> dict[str, str]:
    """按 Segment 锚点生成行内注记卡片串（模板回填路径用）。

    cont 续段没有自己的锚点，其注记归并到前一个锚点（与 `_segment_render_maps`
    的译文合并规则一致）；无锚点的段不产出卡片（其正文本来就不在该模板里）。

    返回的 dict 只含**有可见注记**的锚点；调用方据 `dict.get(anchor, "")` 取用，
    空串即走零改动路径。
    """
    cards: dict[str, str] = {}
    current_anchor: str | None = None
    for segment in segments:
        if not (segment.cont and current_anchor is not None):
            current_anchor = segment.anchor or None
        anchor = current_anchor
        if anchor is None:
            continue
        markup = "".join(
            note_card_markup(note) for note in visible_notes(segment, enabled_kinds)
        )
        if markup:
            cards[anchor] = cards.get(anchor, "") + markup
    return cards

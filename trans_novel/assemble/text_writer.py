"""纯文本和 Markdown 输出。

从 RunStore 按章读取，使用 _merged_paragraphs 合并段落，
根据 bilingual 和 order 生成单语或双语对照文本。

编者注记（editor notes）只挂在纯文本输出的**译文侧段尾**（双语时只跟译文块走），
Markdown 与其他格式本轮不渲染（后续任务）。
"""

from __future__ import annotations

from collections.abc import Iterable

from ..ingest.models import KIND_HEADING
from ..pipeline.runstore import RunStore
from .editor_notes_render import chapter_paragraph_note_text
from .writer_common import _bilingual_source, _merged_paragraphs, _ordered_pair


def _assemble_plain_text(
    store: RunStore,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
    markdown: bool = False,
    editor_note_kinds: Iterable[str] | None = None,
) -> str:
    """文本和 Markdown 的共享实现。markdown=True 时标题加 # 前缀。

    ``editor_note_kinds`` 是启用中的注记 kind 集合（来自
    `Config.enabled_editor_note_kinds()`）；None/空集 → 输出与关闭注记层前
    逐位元组相同。Markdown 本轮不渲染注记。
    """
    m = store.load_manifest()
    chapter_blocks: list[str] = []
    for c in m["chapters"]:
        ch = store.load_chapter(c["index"])
        if markdown:
            level = ch.meta.get("heading_level", 1)
            level = level if isinstance(level, int) and 1 <= level <= 6 else 1
            heading_prefix = "#" * level + " "
        else:
            heading_prefix = ""
        notes_by_paragraph: list[str] = (
            chapter_paragraph_note_text(ch, editor_note_kinds)
            if (editor_note_kinds and not markdown)
            else []
        )
        blocks: list[str] = []
        for position, (kind, target, source) in enumerate(_merged_paragraphs(ch)):
            note_text = notes_by_paragraph[position] if position < len(notes_by_paragraph) else ""
            if note_text:
                target = target + note_text
            if kind == KIND_HEADING and heading_prefix:
                target = heading_prefix + target
            src = _bilingual_source(source, target) if (bilingual and kind != KIND_HEADING) else ""
            if not src:
                blocks.append(target)
            else:
                first, second = _ordered_pair(src, target, order)
                blocks.extend((first, second))
        chapter_blocks.append("\n\n".join(blocks))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(chapter_blocks) + "\n")
    return out_path


# ── 纯文本 ──────────────────────────────────────────────────────────────────
def _assemble_text(
    store: RunStore,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
    editor_note_kinds: Iterable[str] | None = None,
) -> str:
    """按章节和段落重建 UTF-8 文本，可选插入双语对照原文与编者注记。

    双语模式下注记只挂在译文侧（`notes_by_paragraph` 追加进 target 块），
    原文块不带注记。
    """
    return _assemble_plain_text(
        store,
        out_path,
        bilingual=bilingual,
        order=order,
        editor_note_kinds=editor_note_kinds,
    )


# ── markdown ──────────────────────────────────────────────────────────────────
def _assemble_markdown(
    store: RunStore,
    out_path: str,
    *,
    bilingual: bool = False,
    order: str = "target_first",
) -> str:
    """按章节和段落重建 Markdown，标题加 # 前缀，可选双语对照。"""
    return _assemble_plain_text(store, out_path, bilingual=bilingual, order=order, markdown=True)

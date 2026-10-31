"""`understand --clear` 的清除契約（2026-10-31）。

背景：`ensure_understanding` 以 `ca_complete and has_digest` 跳過章，prompt 契約改了
（如 digest 的 ③ 規範落差子欄位）就必須先清 `source_digest`/`source_state` 才會重打。
這兩鍵是純字串/字典 meta，清除邏輯必須可測、且**不動** `chapter_analysis`（digest-only
分支會保留既有證據，比重跑證據便宜）。
"""

from __future__ import annotations

from trans_novel.ingest.models import Chapter, Segment
from trans_novel.pipeline.understanding import (
    CLEARABLE_STATE_KEYS,
    clear_chapter_state,
    count_chapter_state,
)


def _chapter(meta: dict | None = None) -> Chapter:
    return Chapter(
        index=3,
        title="第3章",
        segments=[Segment(index=0, source="源", target="譯", kind="text", meta={})],
        meta=meta or {},
    )


def test_counts_and_clears_only_digest_and_state() -> None:
    chapter = _chapter(
        {
            "source_digest": "梗概",
            "source_state": {"菜実": "全裸"},
            "chapter_analysis": {"characters": []},  # 必須保留
            "editor_notes_keep": 1,  # 無關鍵也保留
        }
    )

    assert count_chapter_state(chapter) == {"source_digest": 1, "source_state": 1}
    cleared = clear_chapter_state(chapter)

    assert cleared == {"source_digest": 1, "source_state": 1}
    for key in CLEARABLE_STATE_KEYS:
        assert key not in chapter.meta
    # 不清證據、不清無關鍵。
    assert chapter.meta["chapter_analysis"] == {"characters": []}
    assert chapter.meta["editor_notes_keep"] == 1
    # 冪等：再清一次是空操作。
    assert clear_chapter_state(chapter) == {}
    assert count_chapter_state(chapter) == {}


def test_empty_chapter_counts_nothing() -> None:
    chapter = _chapter()
    assert count_chapter_state(chapter) == {}
    assert clear_chapter_state(chapter) == {}

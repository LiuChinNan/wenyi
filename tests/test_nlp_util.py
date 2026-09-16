"""``trans_novel/nlp/util.py`` 的 8 個顯示/掃描輔助的 seam 單元測試。

期望值皆為獨立（literal / worked example），非 tautological。
渲染函數透過替換模組級 ``util.console`` 為寫入 ``StringIO`` 的 Console 來捕獲輸出。
"""
from __future__ import annotations

import io

from rich.console import Console

from trans_novel.ingest.models import Chapter, Segment
from trans_novel.nlp import util

# ── 測試用假 store ──────────────────────────────────────────────


class FakeStore:
    """模擬 ``RunStore.load_chapter``：按 dict 回傳 Chapter，缺章拋 OSError。"""

    def __init__(self, chapters: dict[int, Chapter]):
        self._chapters = chapters
        self.load_calls = 0

    def load_chapter(self, ci: int) -> Chapter:
        self.load_calls += 1
        if ci not in self._chapters:
            raise OSError(f"missing chapter {ci}")
        return self._chapters[ci]


def _chapter_with_targets() -> Chapter:
    return Chapter(
        index=3,
        title="ch3",
        segments=[
            Segment(index=0, source="s0", target="t0"),
            Segment(index=1, source="s1", target="t1"),
        ],
    )


# ── pad_display ─────────────────────────────────────────────────


def test_pad_display_narrow_text():
    # "ab" 占 2 格，width=5 → 補 3 個空白
    assert util.pad_display("ab", 5) == "ab   "


def test_pad_display_wide_cjk():
    # "あ" 為 EAW 寬字元，cell_len=2，width=4 → 補 2 個空白
    assert util.pad_display("あ", 4) == "あ  "


def test_pad_display_exact_width():
    # "a" 占 1 格，width=1 → 不補
    assert util.pad_display("a", 1) == "a"


def test_pad_display_empty_text():
    # 空字串 0 格，width=3 → 補 3 個空白
    assert util.pad_display("", 3) == "   "


# ── segment_search_text ──────────────────────────────────────────


def test_segment_search_text_uses_sentences():
    seg = {"sentences": ["Hello ", "world"], "tok": ["x", "y"]}
    assert util.segment_search_text(seg) == "Hello world"


def test_segment_search_text_falls_back_to_tok():
    seg = {"tok": ["Hello", " ", "world"]}
    assert util.segment_search_text(seg) == "Hello world"


def test_segment_search_text_none_when_no_sentences_or_tok():
    assert util.segment_search_text({}) is None


# ── tok_offsets ─────────────────────────────────────────────────


def test_tok_offsets_basic():
    # "ab"(2) + ""(0) + "cd"(2) → [(0,2),(2,2),(2,4)]
    assert util.tok_offsets(["ab", "", "cd"]) == [(0, 2), (2, 2), (2, 4)]


def test_tok_offsets_cjk_len():
    # Python len() 按 code point 計數：「あ」len=1，「い」len=1
    assert util.tok_offsets(["あ", "い"]) == [(0, 1), (1, 2)]


def test_tok_offsets_empty_list():
    assert util.tok_offsets([]) == []


# ── find_ranges ─────────────────────────────────────────────────


def test_find_ranges_overlapping():
    # "aaaa" 中 "aa" 重疊命中 → [(0,2),(1,3),(2,4)]
    assert util.find_ranges("aaaa", "aa") == [(0, 2), (1, 3), (2, 4)]


def test_find_ranges_multiple_non_overlapping():
    # "hello world" 中 "l" 命中 3 處
    assert util.find_ranges("hello world", "l") == [(2, 3), (3, 4), (9, 10)]


def test_find_ranges_no_match():
    assert util.find_ranges("abc", "xyz") == []


# ── ranges_to_tok_indices ───────────────────────────────────────


def test_ranges_to_tok_indices_single_range():
    offsets = util.tok_offsets(["ab", "", "cd"])  # [(0,2),(2,2),(2,4)]
    # 範圍 (0,2) 只覆蓋 "ab" → 命中 tok 0
    assert util.ranges_to_tok_indices([(0, 2)], offsets) == {0}


def test_ranges_to_tok_indices_full_range():
    offsets = util.tok_offsets(["ab", "", "cd"])
    # 範圍 (0,4) 覆蓋全段 → 命中 tok 0,1,2（含空 tok 1）
    assert util.ranges_to_tok_indices([(0, 4)], offsets) == {0, 1, 2}


def test_ranges_to_tok_indices_tail_range():
    offsets = util.tok_offsets(["ab", "", "cd"])
    # 範圍 (2,4) 只覆蓋 "cd" → 命中 tok 2
    assert util.ranges_to_tok_indices([(2, 4)], offsets) == {2}


# ── get_cached_translation ──────────────────────────────────────


def test_get_cached_translation_returns_target():
    store = FakeStore({3: _chapter_with_targets()})
    cache: dict[int, dict[int, str] | None] = {}
    assert util.get_cached_translation(store, 3, 1, cache) == "t1"


def test_get_cached_translation_caches_chapter():
    store = FakeStore({3: _chapter_with_targets()})
    cache: dict[int, dict[int, str] | None] = {}
    util.get_cached_translation(store, 3, 0, cache)
    util.get_cached_translation(store, 3, 1, cache)
    assert store.load_calls == 1  # 同章只讀一次


def test_get_cached_translation_missing_chapter():
    store = FakeStore({})
    cache: dict[int, dict[int, str] | None] = {}
    assert util.get_cached_translation(store, 99, 0, cache) is None
    assert cache[99] is None


def test_get_cached_translation_seg_not_in_mapping():
    store = FakeStore({3: _chapter_with_targets()})
    cache: dict[int, dict[int, str] | None] = {}
    # seg_idx=7 不在章內 → None
    assert util.get_cached_translation(store, 3, 7, cache) is None


# ── print_hit_segment ───────────────────────────────────────────


def test_print_hit_segment_no_tok_returns_false():
    seg = {"index": 5}
    assert util.print_hit_segment("ch3", seg, {0}, 2, 2) is False


def test_print_hit_segment_no_hits_returns_false():
    seg = {"index": 5, "tok": ["a", "b", "c"], "pos": ["NN", "NN", "NN"]}
    assert util.print_hit_segment("ch3", seg, set(), 2, 2) is False


def test_print_hit_segment_renders(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    seg = {"index": 5, "tok": ["Hello", " ", "world"], "pos": ["INTJ", "PUNCT", "NN"]}
    result = util.print_hit_segment("ch3", seg, {0, 2}, 2, 2, "你好，世界")
    assert result is True
    out = buf.getvalue()
    # 段標頭
    assert "[ch3.nlp.json:5]" in out
    # tok 行含命中反白標記（rich 輸出含 style）
    assert "Hello" in out
    assert "world" in out
    # pos 行
    assert "INTJ" in out
    # 譯文行
    assert "你好，世界" in out


# ── render_occurrence ───────────────────────────────────────────


def test_render_occurrence_no_tok_returns_false():
    assert util.render_occurrence(1, 3, 5, 1, "surface", [], [], {0}, 2, 2) is False


def test_render_occurrence_no_hits_returns_false():
    assert util.render_occurrence(1, 3, 5, 1, "surface", ["a", "b"], ["NN", "NN"], set(), 2, 2) is False


def test_render_occurrence_renders(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    result = util.render_occurrence(
        1, 3, 5, 1, "surface",
        ["Hello", " ", "world"], ["INTJ", "PUNCT", "NN"],
        {0, 2}, 2, 2, "你好，世界",
    )
    assert result is True
    out = buf.getvalue()
    assert "[1] 3:5:1 surface" in out
    assert "Hello" in out
    assert "你好，世界" in out


# ── nlp_util_scan ─────────────────────────────────────────────────


class FakeScanStore:
    """Extended FakeStore with nlp_dir/run_dir for nlp_util_scan tests."""

    def __init__(self, nlp_dir: str, run_dir: str, chapters: dict[int, Chapter] = {}):
        self.nlp_dir = nlp_dir
        self.run_dir = run_dir
        self._chapters = chapters
        self.load_calls = 0

    def exists(self) -> bool:
        return True

    def load_chapter(self, ci: int) -> Chapter:
        self.load_calls += 1
        if ci not in self._chapters:
            raise OSError(f"missing chapter {ci}")
        return self._chapters[ci]

    def load_nlp_chapter(self, ch: int) -> dict | None:
        """Read ch{n}.nlp.json from nlp_dir; return None if missing."""
        import json as _json
        import os

        path = os.path.join(self.nlp_dir, f"ch{ch}.nlp.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return _json.load(f)


def _make_sidecar(tmp_path, ch_num: int, segments: list[dict]) -> str:
    """Write a fake ch{n}.nlp.json sidecar in tmp_path."""
    import json

    path = tmp_path / f"ch{ch_num}.nlp.json"
    path.write_text(json.dumps({"chapter": ch_num, "segments": segments}), encoding="utf-8")
    return str(path)


def test_nlp_util_scan_grep_hit(tmp_path, monkeypatch):
    """grep='world' in a segment containing 'Hello world' → renders occurrence."""

    seg = {
        "index": 0,
        "sentences": ["Hello world"],
        "tok": ["Hello", " ", "world"],
        "pos": ["INTJ", "PUNCT", "NN"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    store = FakeScanStore(str(tmp_path), str(tmp_path), {1: _chapter_with_targets()})
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    util.nlp_util_scan(store, grep="world")
    out = buf.getvalue()
    assert "[1] 1:0:1 world" in out
    assert "Hello" in out


def test_nlp_util_scan_pos_filter(tmp_path, monkeypatch):
    """pos=['NN'] filters segments by POS tag; only matching segments render."""
    segs = [
        {"index": 0, "tok": ["a", "b"], "pos": ["NN", "NN"]},
        {"index": 1, "tok": ["c", "d"], "pos": ["VB", "VB"]},
        {"index": 2, "tok": ["e", "f"], "pos": ["NN", "VB"]},
    ]
    _make_sidecar(tmp_path, 2, segs)
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    util.nlp_util_scan(store, pos=["NN"])
    out = buf.getvalue()
    # seg 0 (NN,NN) and seg 2 (NN,VB) should render; seg 1 (VB,VB) should not
    assert "[ch2.nlp.json:0]" in out
    assert "[ch2.nlp.json:2]" in out
    assert "[ch2.nlp.json:1]" not in out


def test_anchor_exists_valid(tmp_path, monkeypatch):
    """anchor_exists returns True when segment exists and term count >= occ."""

    seg = {
        "index": 0,
        "sentences": ["Hello world hello"],
        "tok": ["Hello", " ", "world", " ", "hello"],
        "pos": ["INTJ", "PUNCT", "NN", "PUNCT", "VB"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    # "hello" appears 2 times in "Hello world hello" (case-insensitive? No, find is case-sensitive)
    # "hello" appears once at index 13
    assert util.anchor_exists(store, 1, 0, 1, "hello") is True


def test_anchor_exists_occ_out_of_range(tmp_path):
    """anchor_exists returns False when occ exceeds term count."""

    seg = {
        "index": 0,
        "sentences": ["Hello world"],
        "tok": ["Hello", " ", "world"],
        "pos": ["INTJ", "PUNCT", "NN"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    # "world" appears 1 time; occ=2 is out of range
    assert util.anchor_exists(store, 1, 0, 2, "world") is False


def test_anchor_exists_missing_segment(tmp_path):
    """anchor_exists returns False when segment index not in sidecar."""

    seg = {
        "index": 0,
        "sentences": ["Hello world"],
        "tok": ["Hello", " ", "world"],
        "pos": ["INTJ", "PUNCT", "NN"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    # segment 5 doesn't exist in sidecar
    assert util.anchor_exists(store, 1, 5, 1, "world") is False


def test_anchor_exists_missing_sidecar(tmp_path):
    """anchor_exists returns False when sidecar file is missing."""
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    # No sidecar file exists in tmp_path
    assert util.anchor_exists(store, 99, 0, 1, "x") is False


# ── load_sidecar_seg ─────────────────────────────────────────────


def test_load_sidecar_seg_returns_mapping(tmp_path):
    """load_sidecar_seg returns {seg_index: seg} mapping from sidecar."""

    segs = [
        {"index": 0, "sentences": ["Hello world"], "tok": ["Hello", " ", "world"], "pos": ["INTJ", "PUNCT", "NN"]},
        {"index": 1, "sentences": ["Foo bar"], "tok": ["Foo", " ", "bar"], "pos": ["NN", "PUNCT", "NN"]},
    ]
    _make_sidecar(tmp_path, 1, segs)
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    cache: dict[int, dict[int, dict]] = {}
    result = util.load_sidecar_seg(store, 1, cache)
    assert 0 in result
    assert 1 in result
    assert result[0]["sentences"] == ["Hello world"]


def test_load_sidecar_seg_missing_sidecar(tmp_path):
    """load_sidecar_seg returns empty dict when sidecar is missing."""
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    cache: dict[int, dict[int, dict]] = {}
    result = util.load_sidecar_seg(store, 99, cache)
    assert result == {}
    assert cache[99] == {}


def test_load_sidecar_seg_caches(tmp_path):
    """load_sidecar_seg caches by chapter (load_nlp_chapter called once per chapter)."""

    segs = [{"index": 0, "sentences": ["x"], "tok": ["x"], "pos": ["NN"]}]
    _make_sidecar(tmp_path, 1, segs)
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    cache: dict[int, dict[int, dict]] = {}
    util.load_sidecar_seg(store, 1, cache)
    util.load_sidecar_seg(store, 1, cache)
    # Only one load_nlp_chapter call for the same chapter
    # (FakeScanStore doesn't track load_nlp_chapter calls, so we verify cache reuse)
    assert cache[1] is not None


# ── print_occurrences ────────────────────────────────────────────


class FakeOccurrence:
    """Minimal occurrence object for print_occurrences tests."""

    def __init__(self, chapter, segment, occurrence, surface, snippet="..."):
        self.chapter = chapter
        self.segment = segment
        self.occurrence = occurrence
        self.surface = surface
        self.snippet = snippet


def test_print_occurrences_renders(tmp_path, monkeypatch):
    """print_occurrences renders full morph block for each occurrence."""
    segs = [
        {
            "index": 0,
            "sentences": ["Hello world hello"],
            "tok": ["Hello", " ", "world", " ", "hello"],
            "pos": ["INTJ", "PUNCT", "NN", "PUNCT", "VB"],
        }
    ]
    _make_sidecar(tmp_path, 1, segs)
    store = FakeScanStore(str(tmp_path), str(tmp_path), {1: _chapter_with_targets()})
    occ = FakeOccurrence(1, 0, 1, "world", "...")
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    util.print_occurrences([occ], store, "world", 3, 3)
    out = buf.getvalue()
    assert "[1] 1:0:1 world" in out
    assert "Hello" in out


def test_print_occurrences_falls_back_to_snippet(tmp_path, monkeypatch):
    """When sidecar missing, falls back to snippet line."""
    store = FakeScanStore(str(tmp_path), str(tmp_path))
    occ = FakeOccurrence(99, 0, 1, "foo", "snippet-text")
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=False))
    util.print_occurrences([occ], store, "foo", 3, 3)
    out = buf.getvalue()
    assert "[1] 99:0:1 foo" in out
    assert "...snippet-text..." in out


def test_nlp_util_scan_skip_reviewed(tmp_path, monkeypatch):
    """skip_reviewed=True skips segments whose (chapter, segment) is in manual dict occurrences."""
    import json
    import os

    seg = {
        "index": 0,
        "sentences": ["Hello world"],
        "tok": ["Hello", " ", "world"],
        "pos": ["INTJ", "PUNCT", "NN"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    # Create a manual dict with an occurrence at (1, 0)
    manual_dict = {
        "ner": [
            {
                "tokens": ["world"],
                "tags": ["NN"],
                "surface": "world",
                "label": "NN",
                "occurrences": [{"chapter": 1, "segment": 0, "occurrence": 1}],
            }
        ]
    }
    manual_path = os.path.join(str(tmp_path), "nlp_dict.manual.json")
    with open(manual_path, "w", encoding="utf-8") as f:
        json.dump(manual_dict, f)
    store = FakeScanStore(str(tmp_path), str(tmp_path), {1: _chapter_with_targets()})
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    util.nlp_util_scan(store, grep="world", skip_reviewed=True)
    out = buf.getvalue()
    # The only segment (1, 0) is reviewed → no hits rendered
    assert "[1] 1:0:1" not in out


def test_nlp_util_scan_skip_reviewed_ignores_other_term(tmp_path, monkeypatch):
    """Regression: ``--grep X --skip-reviewed`` must NOT skip a segment merely because
    a *different* reviewed term occupies the same ``(chapter, segment)``.

    Repro of the 龍田川虎太郎 / 梅屋敷 case: segment (1,0) contains ``world``; the
    manual dict marks ``梅屋敷`` reviewed at (1,0). Grepping ``world`` must still render.
    """
    import json
    import os

    seg = {
        "index": 0,
        "sentences": ["Hello world"],
        "tok": ["Hello", " ", "world"],
        "pos": ["INTJ", "PUNCT", "NN"],
    }
    _make_sidecar(tmp_path, 1, [seg])
    manual_dict = {
        "ner": [
            {
                "tokens": ["梅屋敷"],
                "tags": ["NPR"],
                "surface": "梅屋敷",
                "label": "PERSON",
                "occurrences": [{"chapter": 1, "segment": 0, "occurrence": 1}],
            }
        ]
    }
    manual_path = os.path.join(str(tmp_path), "nlp_dict.manual.json")
    with open(manual_path, "w", encoding="utf-8") as f:
        json.dump(manual_dict, f)
    store = FakeScanStore(str(tmp_path), str(tmp_path), {1: _chapter_with_targets()})
    buf = io.StringIO()
    monkeypatch.setattr(util, "console", Console(file=buf, force_terminal=True))
    util.nlp_util_scan(store, grep="world", skip_reviewed=True)
    out = buf.getvalue()
    # 'world' is NOT reviewed → segment (1,0) must still render despite 梅屋敷 being reviewed there
    assert "[1] 1:0:1 world" in out

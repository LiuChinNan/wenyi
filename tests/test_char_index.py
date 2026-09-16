"""char_index 確定性邏輯單測：四信號各一例 + 併集 + 空回退 + count<=3 直通。"""

from __future__ import annotations

from trans_novel.agents.char_index import chapter_character_index


def _make_characters() -> list[dict]:
    """構建測試用角色列表。"""
    return [
        {
            "source": "柊木",
            "target": "柊木",
            "gender": "male",
            "note": "直率吐槽",
            "aliases": ["柊木さん"],
        },
        {
            "source": "波多江",
            "target": "波多江",
            "gender": "female",
            "note": "害羞但願意",
            "aliases": ["波多江さん"],
        },
        {
            "source": "秀一",
            "target": "秀一",
            "gender": "male",
            "note": "溫和",
            "aliases": [],
        },
        {
            "source": "静音",
            "target": "静音",
            "gender": "female",
            "note": "內斂",
            "aliases": ["静音ちゃん"],
        },
    ]


def test_signal_speaker():
    """信號 1：meta.speaker 命中即入索引。"""
    chars = _make_characters()
    result = chapter_character_index(
        chars,
        speakers=["波多江", None, "柊木"],
        annotated_texts=["", "", ""],
        chapter_text="",
    )
    names = {c["source"] for c in result}
    assert names == {"柊木", "波多江"}


def test_signal_xner():
    """信號 2：X-NER 標注命中即入索引。"""
    chars = _make_characters()
    # 模擬 source_annotated 含 X-NER 標注
    annotated = [
        '<X-NER type="PERSON" alias-to="柊木">柊木さん</X-NER> 走進了房間',
        "",
        '<X-NER type="PERSON" alias-to="静音">静音</X-NER> 低聲說',
    ]
    result = chapter_character_index(
        chars,
        speakers=[None, None, None],
        annotated_texts=annotated,
        chapter_text="",
    )
    names = {c["source"] for c in result}
    assert names == {"柊木", "静音"}


def test_signal_name_grep():
    """信號 3：章文本 grep 角色名（source/target）命中。"""
    chars = _make_characters()
    chapter_text = "柊木さん 和 波多江 在公園相遇。"
    result = chapter_character_index(
        chars,
        speakers=[None],
        annotated_texts=[""],
        chapter_text=chapter_text,
    )
    names = {c["source"] for c in result}
    assert names == {"柊木", "波多江"}


def test_signal_alias_grep():
    """信號 4：章文本 grep 別名命中。"""
    chars = _make_characters()
    # 只含別名 静音ちゃん，不含 静音
    chapter_text = "静音ちゃん 偷偷看了他一眼。"
    result = chapter_character_index(
        chars,
        speakers=[None],
        annotated_texts=[""],
        chapter_text=chapter_text,
    )
    names = {c["source"] for c in result}
    assert names == {"静音"}


def test_union_signals():
    """四信號併集：各信號各命中不同角色，結果為並集。"""
    chars = _make_characters()
    # speaker 命中 波多江；X-NER 命中 柊木；grep 命中 秀一
    result = chapter_character_index(
        chars,
        speakers=["波多江", None],
        annotated_texts=['<X-NER type="PERSON" alias-to="柊木">柊木</X-NER> 說', ""],
        chapter_text="秀一 站在門口。",
    )
    names = {c["source"] for c in result}
    assert names == {"柊木", "波多江", "秀一"}


def test_empty_index():
    """空索引：四信號全未命中 → 回傳空列表（調用方回退書級 + 事件）。"""
    chars = _make_characters()
    result = chapter_character_index(
        chars,
        speakers=[None, None],
        annotated_texts=["", ""],
        chapter_text="今天天氣不錯。",  # 無角色名
    )
    assert result == []


def test_count_leq3_passthrough():
    """count ≤ 3 直通：過濾後角色數 ≤ 3 時，調用方直通書級全量 + 事件。

    此處只驗證函數回傳正確子集；直通邏輯在 translation.py 調用方。
    """
    chars = _make_characters()
    # 只命中 2 個角色（≤ 3）
    result = chapter_character_index(
        chars,
        speakers=["柊木"],
        annotated_texts=[""],
        chapter_text="波多江 微笑。",
    )
    assert len(result) == 2
    names = {c["source"] for c in result}
    assert names == {"柊木", "波多江"}


def test_no_characters_input():
    """空 characters 輸入 → 回傳空列表。"""
    result = chapter_character_index([], speakers=[None], annotated_texts=[""], chapter_text="x")
    assert result == []


def test_speaker_not_in_whitelist_ignored():
    """speaker 不在白名單（source/alias）→ 不入索引。"""
    chars = _make_characters()
    result = chapter_character_index(
        chars,
        speakers=["不明人物"],  # 不在白名單
        annotated_texts=[""],
        chapter_text="今天天氣不錯。",
    )
    assert result == []


def test_width_case_normalization():
    """NFKC + casefold 正規化：全半形/大小寫變體仍命中（design.md 正規化口徑）。"""
    chars = [{"source": "Hide", "target": "希德", "aliases": []}]
    result = chapter_character_index(
        chars,
        speakers=["ｈｉｄｅ"],  # 全形小寫
        annotated_texts=[""],
        chapter_text="",
    )
    assert [c["source"] for c in result] == ["Hide"]
    # 章文本含半形大寫也命中
    result = chapter_character_index(
        chars, speakers=[None], annotated_texts=[""], chapter_text="HIDE 站起來。"
    )
    assert [c["source"] for c in result] == ["Hide"]


def test_speaker_exact_membership_no_substring():
    """speaker 匹配是集合成員（正規化後全等），非子串：短 speaker 不誤配長名。"""
    chars = [{"source": "柊木", "target": "柊木", "aliases": ["柊木さん"]}]
    result = chapter_character_index(chars, speakers=["木"], annotated_texts=[""], chapter_text="")
    assert result == []


def test_xner_alias_to_only():
    """X-NER 僅 alias-to 命中（surface 與 source 不同形）仍入索引。"""
    chars = [{"source": "柊木", "target": "柊木", "aliases": []}]
    annotated = ['<X-NER type="PERSON" alias-to="柊木">ヒーラギ</X-NER> 笑了']
    result = chapter_character_index(
        chars, speakers=[None], annotated_texts=annotated, chapter_text=""
    )
    assert [c["source"] for c in result] == ["柊木"]


def test_malformed_items_ignored():
    """非 dict 角色項 / 字串 aliases（舊 state 畸形）不誤配、不崩潰。"""
    chars = [
        "柊木",  # 非 dict：跳過
        {"source": "波多江", "target": "波多江", "aliases": "波多江さん"},  # aliases 非 list
        {"source": "秀一", "target": "秀一", "aliases": ["秀一ちゃん"]},
    ]
    # 字串 aliases 不得逐字元迭代（否則「さ」「ん」等單字鍵大量誤配）；
    # 章文本只含 さん/秀一ちゃん：波多江 source 不在文本、畸形 aliases 不算命中。
    result = chapter_character_index(
        chars, speakers=[None], annotated_texts=[""], chapter_text="さんの話。秀一ちゃん 來了。"
    )
    names = {c["source"] for c in result}
    assert names == {"秀一"}


# --- 調用方層測試（translation.py::_chapter_char_index 真調用路徑，非 prompt 模板） ---


class _EventStore:
    """stub RunStore：只提供 _chapter_char_index 所需的兩個方法。"""

    def __init__(self, analysis: dict | None = None):
        self._analysis = analysis
        self.events: list[tuple[str, dict]] = []

    def load_analysis(self) -> dict | None:
        return self._analysis

    def log_event(self, name: str, **kwargs) -> None:
        self.events.append((name, kwargs))


class _RecordingAnalyzer:
    """stub analyzer：記錄 style_brief 調用參數。"""

    def __init__(self):
        self.calls: list[tuple[dict, bool]] = []

    def style_brief(self, analysis: dict, *, include_note: bool = True) -> str:
        self.calls.append((analysis, include_note))
        return f"style({include_note}, n={len(analysis.get('characters') or [])})"


def _make_service(analyzer: _RecordingAnalyzer):
    """構建僅服務於 _chapter_char_index 的 TranslationService（runtime/annotations stub）。"""
    from types import SimpleNamespace

    from trans_novel.pipeline.translation import TranslationService

    return TranslationService(SimpleNamespace(analyzer=analyzer), annotations=None)


def _seg(index: int, source: str, speaker: str | None = None):
    from trans_novel.ingest.models import Segment

    meta = {"speaker": speaker} if speaker else {}
    return Segment(index=index, source=source, meta=meta)


def test_caller_empty_index_fallback_event():
    """空索引 → 回退書級全量 + chapter_char_index_empty_fallback 事件（真調用方路徑）。"""
    analyzer = _RecordingAnalyzer()
    service = _make_service(analyzer)
    store = _EventStore(analysis={"genre": "x"})
    chars = _make_characters()
    segs = [_seg(0, "今天天氣不錯。"), _seg(1, "風很溫柔。")]
    ch_index, chapter_style = service._chapter_char_index(3, store, chars, segs, "orig-style")
    assert ch_index == chars  # 回退書級全量
    assert [(name, kw.get("chapter")) for name, kw in store.events] == [
        ("chapter_char_index_empty_fallback", 3)
    ]
    # 章 style 以 include_note=False 重渲染（書級 characters）
    assert analyzer.calls == [({"genre": "x", "characters": chars}, False)]
    assert chapter_style == "style(False, n=4)"


def test_caller_small_passthrough_event():
    """count ≤ 3 → 直通書級全量 + chapter_char_index_small_passthrough 事件。"""
    analyzer = _RecordingAnalyzer()
    service = _make_service(analyzer)
    store = _EventStore()
    chars = _make_characters()
    segs = [_seg(0, "柊木 微笑。"), _seg(1, "波多江 點頭。")]
    ch_index, _ = service._chapter_char_index(1, store, chars, segs, "orig-style")
    assert len(ch_index) == 4  # 直通書級全量
    assert store.events == [("chapter_char_index_small_passthrough", {"chapter": 1, "count": 2})]
    assert analyzer.calls[0][1] is False  # 章 style 仍以 include_note=False 重渲染


def test_caller_large_index_no_event():
    """count > 3 → 用章級索引子集（不回退、不直通、不記事件）。"""
    analyzer = _RecordingAnalyzer()
    service = _make_service(analyzer)
    store = _EventStore()
    chars = _make_characters() + [{"source": "路人甲", "target": "路人甲", "aliases": []}]
    segs = [_seg(0, "柊木 波多江 秀一 静音 都在場。")]
    ch_index, _ = service._chapter_char_index(2, store, chars, segs, "orig-style")
    names = [c["source"] for c in ch_index]
    assert names == ["柊木", "波多江", "秀一", "静音"]  # 4 命中（路人甲 索引外）
    assert store.events == []
    assert analyzer.calls[0][1] is False


def test_style_brief_identity_short_line():
    """R3：include_note=False → 角色行恰為 target(source)（無 gender/note）；預設行為不變。"""
    from types import SimpleNamespace

    from trans_novel.agents.analyzer import Analyzer

    analyzer = Analyzer(client=None, config=SimpleNamespace(source_lang="ja", target_lang="zh_TW"))
    analysis = {
        "characters": [
            {"source": "柊木", "target": "柊木", "gender": "male", "note": "直率吐槽"},
        ]
    }
    identity = analyzer.style_brief(analysis, include_note=False)
    assert "  - 柊木(柊木)" in identity
    assert "male" not in identity
    assert "直率吐槽" not in identity
    # 預設 True → gender/note 都在（既有 6 處調用點 byte-identical）
    full = analyzer.style_brief(analysis)
    assert "  - 柊木(柊木，male，直率吐槽)" in full


def test_caller_index_fn_empty_still_falls_back():
    """translation 委派 select_chapter_characters（SSOT）後直接消費其結果。

    09-12 A-03 後 fallback/事件/永不空契約收斂在 ``select_chapter_characters``
    內部（見 tests/test_understanding_dialog_filter.py），translation 只透傳結果、
    不再自持第二份 fallback 邏輯；本測試釘住委派透傳行為（索引回空 → 章角色空、
    章 style 退回原 style，不額外發事件）。
    """
    from unittest.mock import patch

    import trans_novel.pipeline.translation as translation_mod

    analyzer = _RecordingAnalyzer()
    service = _make_service(analyzer)
    store = _EventStore()
    chars = _make_characters()
    segs = [_seg(0, "今天天氣不錯。")]
    with patch.object(translation_mod, "select_chapter_characters", return_value=([], 0)):
        ch_index, chapter_style = service._chapter_char_index(
            0, store, chars, segs, "orig-style"
        )
    assert ch_index == []
    assert chapter_style == "orig-style"
    assert store.events == []

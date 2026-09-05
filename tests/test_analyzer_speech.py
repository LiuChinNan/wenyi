"""Ticket 01 — analyzer 吐 pragmatics（pragmatics 結構欄 + 三閘 + 投票收斂）。

覆蓋：
- normalize_chapter_evidence 保留 pragmatics 嵌套 dict（三閘：source 命中 / 無控制符 / 白名單）。
- vote_merge_character 對 pragmatics 離散欄位做 MAJOR VOTING（多數→抽樣 tie-break→LLM 裁決）。
- prompt schema 含 pragmatics 結構（_ANALYZER_ENTITY_FIELDS 含 pragmatics 欄位）。
- glossary 零污染（drop_speech_marks 照舊，代名詞/敬語不進 glossary 主條）。
"""

from __future__ import annotations

import unittest

from trans_novel.agents import prompts as prompts_mod
from trans_novel.agents.analyzer import (
    _CHARACTER_FIELDS,
    Analyzer,
    _count_votes,
    _resolve_votes,
    normalize_chapter_evidence,
)
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient

# pragmatics 7 欄扁平字串 schema（design.md D1）：
# tenor/deixis/stance/act/modality/register/target_voice。
PRAGMATICS_FIELDS = (
    "tenor",
    "deixis",
    "stance",
    "act",
    "modality",
    "register",
    "target_voice",
)


def _pragmatics(**kw) -> dict:
    """构造含 7 欄的 pragmatics dict（缺省空串，按需覆寫）。"""
    d = {f: "" for f in PRAGMATICS_FIELDS}
    d.update(kw)
    return d


class TestNormalizePragmatics:
    """normalize_chapter_evidence 保留 pragmatics 嵌套 dict。"""

    def test_pragmatics_preserved(self) -> None:
        """pragmatics 7 欄（全字串）經三閘後保留（source 命中 + 無控制符 + 白名單）。"""
        src = "与野在教室裡。"
        raw = {
            "characters": [
                {
                    "source": "与野",
                    "target": "与野",
                    "pragmatics": _pragmatics(
                        tenor="平輩、親近、可直接說話",
                        deixis="中文用「我/你」，直呼名字",
                        target_voice="台灣繁中自然口語；不用老子/本大爺/您",
                    ),
                }
            ]
        }
        out = normalize_chapter_evidence(src, raw)
        chars = out["characters"]
        assert len(chars) == 1
        assert "pragmatics" in chars[0]
        prag = chars[0]["pragmatics"]
        assert prag["tenor"] == "平輩、親近、可直接說話"
        assert prag["deixis"] == "中文用「我/你」，直呼名字"
        assert prag["target_voice"] == "台灣繁中自然口語；不用老子/本大爺/您"
        # 未填欄位保持空串（7 欄全在）
        assert set(prag.keys()) == set(PRAGMATICS_FIELDS)

    def test_pragmatics_fabricated_source_dropped(self) -> None:
        """捏造 source（不在章源文）→ 整條角色丟棄，pragmatics 不進證據。"""
        src = "与野在教室裡。"
        raw = {
            "characters": [
                {
                    "source": "捏造人物",
                    "target": "X",
                    "pragmatics": _pragmatics(tenor="支配、疏遠"),
                }
            ]
        }
        out = normalize_chapter_evidence(src, raw)
        assert out["characters"] == []

    def test_pragmatics_control_char_dropped(self) -> None:
        """pragmatics 內含控制字符 → 整條角色丟棄（防注入）。"""
        src = "与野在教室裡。"
        raw = {
            "characters": [
                {
                    "source": "与野",
                    "target": "与野",
                    "pragmatics": _pragmatics(tenor="平輩\x00"),
                }
            ]
        }
        out = normalize_chapter_evidence(src, raw)
        assert out["characters"] == []

    def test_pragmatics_missing_is_backward_compatible(self) -> None:
        """舊 state 缺 pragmatics → 管線不崩潰；pragmatics 欄位以空串落盤（向後相容）。"""
        src = "与野在教室裡。"
        raw = {"characters": [{"source": "与野", "target": "与野"}]}
        out = normalize_chapter_evidence(src, raw)
        assert len(out["characters"]) == 1
        # pragmatics 缺失時 _clean_field(None) → ""（空串），不崩潰
        assert out["characters"][0].get("pragmatics") in ("", None)

    def test_pragmatics_whitelist_drops_source_echo_keys(self) -> None:
        """白名單外子鍵（舊 speech schema 的 jishou/keigo/habits）在准入閘丟棄；
        7 欄固定補齊（缺欄補空串），防 source-echo 欄位塞回 state（design D1a）。"""
        src = "与野在教室裡。"
        raw = {
            "characters": [
                {
                    "source": "与野",
                    "target": "与野",
                    "pragmatics": {
                        "tenor": "平輩、親近",
                        "jishou": {"surface": "俺", "script": "kanji"},
                        "keigo": {"level": "tame"},
                        "habits": ["ぞ"],
                        "register": "口語、短句",
                    },
                }
            ]
        }
        out = normalize_chapter_evidence(src, raw)
        prag = out["characters"][0]["pragmatics"]
        assert set(prag.keys()) == set(PRAGMATICS_FIELDS)
        assert "jishou" not in prag
        assert "keigo" not in prag
        assert "habits" not in prag
        assert prag["tenor"] == "平輩、親近"
        assert prag["register"] == "口語、短句"
        assert prag["target_voice"] == ""  # 缺欄補空串

    def test_pragmatics_nested_value_coerced_to_flat_string(self) -> None:
        """子值非字串 → 轉字串或空串（prompts-conventions §7.4）：巢狀 dict 展開
        為「k: v」文本（保內容），list → 空串，標量轉字串；7 欄恆為扁平字串。"""
        src = "与野在教室裡。"
        raw = {
            "characters": [
                {
                    "source": "与野",
                    "target": "与野",
                    "pragmatics": {
                        "tenor": {"power": "平輩", "distance": "親近"},
                        "stance": ["害羞"],
                        "modality": 3,
                        "register": "口語、短句",
                    },
                }
            ]
        }
        out = normalize_chapter_evidence(src, raw)
        prag = out["characters"][0]["pragmatics"]
        assert prag["tenor"] == "power: 平輩；distance: 親近"
        assert prag["stance"] == ""  # list 非 schema 形狀 → 空串
        assert prag["modality"] == "3"
        assert prag["register"] == "口語、短句"
        assert all(isinstance(v, str) for v in prag.values())


class TestPragmaticsVoting:
    """vote_merge_character 對 pragmatics 離散欄位做 MAJOR VOTING。"""

    def test_pragmatics_leaf_keys_voted(self) -> None:
        """pragmatics 7 欄經 _count_votes 展開為 leaf keys（pragmatics.tenor 等）。"""
        entries = [
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": _pragmatics(tenor="平輩、親近", target_voice="自然口語"),
            },
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": _pragmatics(tenor="平輩、親近", target_voice="自然口語"),
            },
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": _pragmatics(tenor="支配、疏遠", target_voice="書面腔"),
            },
        ]
        counts = _count_votes(entries)
        # pragmatics.tenor: 平輩、親近×2, 支配、疏遠×1 → 多數 平輩、親近
        assert counts["pragmatics.tenor"]["平輩、親近"] == 2
        assert counts["pragmatics.tenor"]["支配、疏遠"] == 1
        # pragmatics.target_voice: 自然口語×2, 書面腔×1 → 多數 自然口語
        assert counts["pragmatics.target_voice"]["自然口語"] == 2
        assert counts["pragmatics.target_voice"]["書面腔"] == 1

    def test_pragmatics_resolve_votes(self) -> None:
        """_resolve_votes 對 pragmatics leaf keys 做多數裁決。"""
        base = {
            "source": "与野",
            "target": "与野",
            "pragmatics": _pragmatics(tenor="平輩、親近", target_voice="自然口語"),
        }
        entries = [
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="支配、疏遠")},
        ]
        resolved, unresolved, reasons = _resolve_votes(base, entries)
        # 多數裁決：平輩、親近(2) > 支配、疏遠(1)
        assert resolved.get("pragmatics.tenor") == "平輩、親近"
        assert reasons.get("pragmatics.tenor") == "多数"

    def test_reconstruct_nested_rebuilds_list_leaves(self) -> None:
        """列表叶键（key[i]）重建回 list，不得殘留 key[i] dict 鍵（通用基礎設施）。"""
        from trans_novel.agents.analyzer import _reconstruct_nested

        nested = _reconstruct_nested(
            {"illustrate_reference.hair": "長", "enders[0]": "ぞ", "enders[1]": "ぜ"}
        )
        assert nested["enders"] == ["ぞ", "ぜ"]
        assert "enders[0]" not in nested
        assert nested["illustrate_reference"]["hair"] == "長"

    def test_leaf_value_supports_list_index(self) -> None:
        """抽樣 tie-break 對列表叶鍵有效（_leaf_value 解析 key[i]）。"""
        from trans_novel.agents.analyzer import _leaf_value

        base = {"enders": ["ぞ", "ぜ"], "tenor": "平輩"}
        assert _leaf_value(base, "enders[0]") == "ぞ"
        assert _leaf_value(base, "enders[1]") == "ぜ"
        assert _leaf_value(base, "enders[2]") is None  # 越界
        assert _leaf_value(base, "tenor") == "平輩"  # 平鋪字串葉鍵

    def test_resolve_votes_tie_break_uses_sampling_list_value(self) -> None:
        """平票 + 抽樣列表有值 → 抽樣 tie-break 生效（不落入 unresolved）。"""
        base = {"source": "与野", "enders": ["ぞ"]}
        entries = [
            {"source": "与野", "enders": ["ぞ"]},
            {"source": "与野", "enders": ["ぜ"]},
        ]
        resolved, unresolved, reasons = _resolve_votes(base, entries)
        assert resolved.get("enders[0]") == "ぞ"
        assert reasons.get("enders[0]") == "抽样"
        assert "enders[0]" not in unresolved


class TestPragmaticsPromptSchema:
    """prompt schema 含 pragmatics 結構（_ANALYZER_ENTITY_FIELDS 含 pragmatics 欄位）。"""

    def test_analyzer_chapter_system_contains_pragmatics(self) -> None:
        """analyzer_chapter_system 渲染結果含 pragmatics 結構描述。"""
        text = prompts_mod.render("analyzer_chapter_system", src="ja", tgt="zh_TW")
        assert "pragmatics" in text
        assert "tenor" in text
        assert "target_voice" in text

    def test_analyzer_system_contains_pragmatics(self) -> None:
        """analyzer_system（書級）渲染結果含 pragmatics 結構描述。"""
        text = prompts_mod.render("analyzer_system", src="ja", tgt="zh_TW")
        assert "pragmatics" in text
        assert "deixis" in text

    def test_vote_merge_character_system_contains_pragmatics(self) -> None:
        """vote_merge_character_system 渲染結果含 pragmatics 結構描述。"""
        text = prompts_mod.render("vote_merge_character_system", src="ja", tgt="zh_TW")
        assert "pragmatics" in text
        assert "modality" in text


class TestGlossaryZeroPollution:
    """glossary 零污染：drop_speech_marks 照舊，代名詞/敬語不進 glossary 主條。"""

    def test_pragmatics_in_character_fields(self) -> None:
        """pragmatics 在 _CHARACTER_FIELDS 中（白名單），確保 normalize 保留。"""
        assert "pragmatics" in _CHARACTER_FIELDS

    def test_pragmatics_not_in_rich_field_set(self) -> None:
        """pragmatics 不在 _RICH_FIELD_SET（其 7 欄 leaf keys 參與 MAJOR VOTING）。"""
        from trans_novel.agents.analyzer import _RICH_FIELD_SET

        assert "pragmatics" not in _RICH_FIELD_SET


class TestVoteMergePragmatics:
    """vote_merge_character 端到端：pragmatics 投票形狀正確、已知值不丟失。"""

    @staticmethod
    def _analyzer(handler) -> Analyzer:
        cfg = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
            }
        )
        return Analyzer(FakeClient(handler=handler), cfg)

    def test_vote_merge_pragmatics_shape_and_sampling_fill(self) -> None:
        """投票多數勝出；LLM 漏欄時未投票子鍵保留抽樣值（已知值不丟失）。"""
        import json as _json

        def vote_handler(messages, tier, json_mode):
            # 角色 MAJOR VOTING：LLM 輸出不含 pragmatics（模擬漏欄）。
            return _json.dumps(
                {"source": "与野", "target": "与野", "gender": "女", "conflicts": []},
                ensure_ascii=False,
            )

        analyzer = self._analyzer(vote_handler)
        sampling = {
            "source": "与野",
            "target": "与野",
            "pragmatics": _pragmatics(tenor="平輩、親近", target_voice="自然口語"),
        }
        evidence = [
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
        ]
        merged, conflicts = analyzer.vote_merge_character("与野", sampling, evidence, [])
        prag = merged["pragmatics"]
        # 投票多數 → tenor 權威；未投票的 target_voice 由抽樣兜底（已知值不丟失）
        assert prag["tenor"] == "平輩、親近"
        assert prag["target_voice"] == "自然口語"
        # 空字串視同 absence，merge 只保留非空值；鍵必屬 7 欄白名單
        assert set(prag.keys()) <= set(PRAGMATICS_FIELDS)

    def test_vote_merge_failure_fallback_keeps_sampling_pragmatics(self) -> None:
        """LLM 失敗回退：投票子鍵套用、未投票子鍵保留抽樣 pragmatics（不整包覆寫）。"""
        import json as _json

        def fail_handler(messages, tier, json_mode):
            if "角色多数投票归并" in messages[0]["content"]:
                raise RuntimeError("merge failure")
            return _json.dumps({}, ensure_ascii=False)

        analyzer = self._analyzer(fail_handler)
        sampling = {
            "source": "与野",
            "target": "与野",
            "pragmatics": _pragmatics(tenor="平輩、親近", target_voice="自然口語"),
        }
        evidence = [
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
        ]
        merged, conflicts = analyzer.vote_merge_character("与野", sampling, evidence, [])
        prag = merged["pragmatics"]
        # 投票 resolved 的 tenor 套用；未投票的 target_voice 保留抽樣值
        assert prag["tenor"] == "平輩、親近"
        assert prag["target_voice"] == "自然口語"


class TestPragmaticsUnknownCleanup:
    """unknown 占位（`不明…`/`未知…`/空白）清理 + 穩定 7 欄 dict。"""

    def test_is_unknown_value(self) -> None:
        from trans_novel.agents.analyzer import _is_unknown_value

        assert _is_unknown_value(None)
        assert _is_unknown_value("")
        assert _is_unknown_value("   ")
        assert _is_unknown_value("不明")
        assert _is_unknown_value("不明（本章截斷）")
        assert _is_unknown_value("未知：…")
        assert _is_unknown_value("未知")
        assert not _is_unknown_value("平輩、親近")
        assert not _is_unknown_value("自然口語")

    def test_pragmatics_leaf_blanks_unknown(self) -> None:
        from trans_novel.agents.analyzer import _pragmatics_leaf

        assert _pragmatics_leaf("不明（本章截斷於「臆面」") == ""
        assert _pragmatics_leaf("未知：…") == ""
        assert _pragmatics_leaf("平輩、親近") == "平輩、親近"
        assert _pragmatics_leaf(None) == ""

    def test_normalize_pragmatics_dict_stable_shape(self) -> None:
        from trans_novel.agents.analyzer import _normalize_pragmatics_dict

        # dict 輸入 → 7 欄全在，未知占位清空、已知值保留
        d = _normalize_pragmatics_dict(
            {"tenor": "不明（本章截斷）", "stance": "威壓、主導", "target_voice": "未知：…"}
        )
        assert set(d.keys()) == set(PRAGMATICS_FIELDS)
        assert d["tenor"] == ""
        assert d["stance"] == "威壓、主導"
        assert d["target_voice"] == ""
        # 非 dict 輸入 → 全空 7 欄 dict
        empty = _normalize_pragmatics_dict(None)
        assert set(empty.keys()) == set(PRAGMATICS_FIELDS)
        assert all(v == "" for v in empty.values())

    def test_drop_unknown_skips_prefix(self) -> None:
        from trans_novel.agents.analyzer import drop_unknown

        assert drop_unknown("不明（本章截斷）") is None
        assert drop_unknown("未知：…") is None
        assert drop_unknown("平輩、親近") == "平輩、親近"

    def test_count_votes_skips_unknown(self) -> None:
        entries = [
            {"source": "与野", "pragmatics": _pragmatics(tenor="不明（本章截斷）")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
        ]
        counts = _count_votes(entries)
        # 不明（…）前綴不計票；平輩、親近 ×2 為唯一值
        assert counts["pragmatics.tenor"] == {"平輩、親近": 2}

    def test_vote_merge_fallback_stable_pragmatics(self) -> None:
        """LLM 失敗回退：pragmatics 恆為 7 欄 dict，未知占位清空、已知值保留。"""
        import json as _json

        def fail_handler(messages, tier, json_mode):
            if "角色多数投票归并" in messages[0]["content"]:
                raise RuntimeError("merge failure")
            return _json.dumps({}, ensure_ascii=False)

        analyzer = TestVoteMergePragmatics._analyzer(fail_handler)
        sampling = {
            "source": "与野",
            "target": "与野",
            "pragmatics": _pragmatics(
                tenor="不明（本章截斷）",
                stance="威壓、主導",
                target_voice="未知：…",
            ),
        }
        evidence = [
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
            {"source": "与野", "pragmatics": _pragmatics(tenor="平輩、親近")},
        ]
        merged, _ = analyzer.vote_merge_character("与野", sampling, evidence, [])
        prag = merged["pragmatics"]
        assert set(prag.keys()) == set(PRAGMATICS_FIELDS)
        assert prag["tenor"] == "平輩、親近"   # 投票多數勝出
        assert prag["stance"] == "威壓、主導"   # 已知值保留
        assert prag["target_voice"] == ""        # 未知占位清空
        assert all(isinstance(v, str) for v in prag.values())


class TestSeedGlossarySpeechMarker:
    """seed_glossary 拦截代名词/敬语 stoplist（09-04-speech-dialog-attrib）。"""

    @staticmethod
    def _analyzer() -> Analyzer:
        cfg = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
            }
        )
        return Analyzer(FakeClient(), cfg)

    def test_seed_glossary_skips_speech_markers(self) -> None:
        """说话标记（きみ/あたし）不种入 glossary 主条目；普通角色/术语保留。"""
        import os
        import tempfile

        from trans_novel.glossary.store import GlossaryStore

        analyzer = self._analyzer()
        analysis = {
            "characters": [
                {"source": "与野", "target": "与野", "first_chapter": 1},
            ],
            "terms": [
                {"source": "きみ", "target": "你", "type": "TITLE", "first_chapter": 1},
                {"source": "あたし", "target": "我", "type": "TERM", "first_chapter": 1},
                {"source": "屋上", "target": "天台", "type": "GPE", "first_chapter": 1},
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            count = analyzer.seed_glossary(store, analysis, final=True)
            sources = {t.source for t in store.all_terms()}
            # 说话标记被 stoplist 拦截，普通角色/术语保留
            assert "きみ" not in sources
            assert "あたし" not in sources
            assert "与野" in sources
            assert "屋上" in sources
            assert count == 2
            store.close()


if __name__ == "__main__":
    unittest.main()

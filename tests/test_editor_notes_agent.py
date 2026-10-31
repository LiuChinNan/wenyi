"""編者註記 Agent（偵測批 / 生成批）測試：fake provider + 三閘落點。

守恆點：
- 偵測只接受白名單 kind、越界/非整數 index 丟棄（結構性反捏造）；
- 生成逐段過三閘：quote 非源文子串 → 丟；缺 index → 丟；preset 一律回填 registry key；
- 失敗/畸形 JSON → 空結果 + 事件（Agent 契約，不 raise、不中斷管線）。
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from trans_novel.agents.editor_notes import (
    EDITOR_NOTE_PRESETS,
    EditorNoteAgent,
    EditorNoteContext,
)
from trans_novel.config import Config
from trans_novel.ingest.models import Segment
from trans_novel.llm.providers.fake import FakeClient

LANG_PRESET = EDITOR_NOTE_PRESETS["preset_translator_master"]
R18_PRESET = EDITOR_NOTE_PRESETS["preset_R18_female_master"]
DIRECTOR_PRESET = EDITOR_NOTE_PRESETS["preset_R18_director_master"]


def _make_config() -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh_TW"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "x"},
                },
            },
        }
    )


def _segments() -> list[Segment]:
    return [
        # target 也含同一個 token：tgt-only preset 的 quote 閘比對譯文（2026-11-01）。
        Segment(index=0, source="彼女は「食べられる」と言った。", target="她說「食べられる」可以吃。"),
        Segment(
            index=1,
            source="そして「食べられる」と笑った。",
            target="然後笑著說「食べられる」會被吃掉。",
        ),
    ]


def _collect_events(client: FakeClient) -> list[dict[str, Any]]:
    """綁定事件收集器（sink 形狀：``sink(event, **data)``）。"""
    events: list[dict[str, Any]] = []

    def sink(event: str, **data: Any) -> None:
        events.append({"event": event, **data})

    client.set_event_sink(sink)
    return events


class TestDetect(unittest.TestCase):
    def test_candidate_mapping_filters_unknown_kinds_and_out_of_range(self) -> None:
        """候選映射：白名單外的 kind 與越界/非整數 index 一律丟棄。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "candidates": [
                        {"index": 0, "kinds": ["lang_teaching", "bogus_kind"]},
                        {"index": 1, "kinds": ["r18_supplement"]},
                        {"index": 99, "kinds": ["lang_teaching"]},
                        {"index": "1", "kinds": ["lang_teaching"]},
                        {"index": True, "kinds": ["lang_teaching"]},
                        "not-a-dict",
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        found = agent.detect(_segments(), ["lang_teaching", "r18_supplement"])
        self.assertEqual(found, {0: ["lang_teaching"], 1: ["r18_supplement"]})

    def test_disabled_kind_not_reported(self) -> None:
        """未啟用的 kind 即使模型回傳也不得進候選（config 分閘即白名單）。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {"candidates": [{"index": 0, "kinds": ["r18_supplement"]}]},
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        self.assertEqual(agent.detect(_segments(), ["lang_teaching"]), {})

    def test_invalid_response_returns_empty_with_event(self) -> None:
        """畸形回應（非物件/缺 candidates）→ 空 dict + `editor_notes_detect_invalid` 事件。"""

        def handler(messages, tier, json_mode):
            return json.dumps(["nope"], ensure_ascii=False)

        client = FakeClient(handler=handler)
        events = _collect_events(client)
        agent = EditorNoteAgent(client, _make_config())
        self.assertEqual(agent.detect(_segments(), ["lang_teaching"]), {})
        self.assertIn("editor_notes_detect_invalid", [e["event"] for e in events])

    def test_llm_exception_falls_back_and_logs(self) -> None:
        """LLM 例外 → Agent 回退（空 dict）並記 `llm_ask_fallback`。"""

        def handler(messages, tier, json_mode):
            raise RuntimeError("boom")

        client = FakeClient(handler=handler)
        events = _collect_events(client)
        agent = EditorNoteAgent(client, _make_config())
        self.assertEqual(agent.detect(_segments(), ["lang_teaching"]), {})
        self.assertIn("llm_ask_fallback", [e["event"] for e in events])

    def test_no_segments_or_no_kinds_makes_no_call(self) -> None:
        """零段或零啟用 kind → 零 LLM 呼叫。"""
        client = FakeClient()
        agent = EditorNoteAgent(client, _make_config())
        self.assertEqual(agent.detect([], ["lang_teaching"]), {})
        self.assertEqual(agent.detect(_segments(), []), {})
        self.assertEqual(client.calls, [])


class TestGenerate(unittest.TestCase):
    def test_valid_notes_pass_three_gates(self) -> None:
        """合法註記：過三閘、preset 回填 registry key、at 預設段尾。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {
                            "index": 0,
                            "kind": "lang_teaching",
                            "quote": "食べられる",
                            "text": "「食べられる」是「食べる」的可能形，此處兼指「被吃」。",
                        },
                        {
                            "index": 1,
                            "kind": "lang_teaching",
                            "quote": "笑った",
                            "text": "此處的笑是掩飾，不是真心。",
                        },
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        batch = agent.generate_batch(_segments(), LANG_PRESET)
        produced = batch.notes_by_position
        self.assertTrue(batch.ok)
        self.assertEqual(sorted(produced), [0, 1])
        note = produced[0][0]
        self.assertEqual(note.kind, "lang_teaching")
        self.assertEqual(note.preset, LANG_PRESET.key)
        self.assertEqual(note.at, "segment_end")
        self.assertEqual(note.quote, "食べられる")

    def test_note_text_purified_quote_untouched(self) -> None:
        """字形純化（10-29-llm-zh-glyph-purity）：text 簡體轉繁，quote 源文逐字不動。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {
                            "index": 0,
                            "kind": "lang_teaching",
                            "quote": "食べられる",
                            "text": "可能形与可能义在此叠加，注意动作的节奏。",
                        }
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        note = agent.generate_batch(_segments(), LANG_PRESET).notes_by_position[0][0]
        self.assertEqual(note.text, "可能形與可能義在此疊加，注意動作的節奏。")
        self.assertEqual(note.quote, "食べられる")

    def test_fabricated_quote_and_bad_index_dropped(self) -> None:
        """quote 非源文子串（捏造）與越界 index → 條目級丟棄，其餘照常。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {"index": 0, "kind": "lang_teaching", "quote": "捏造原文", "text": "X"},
                        {"index": 7, "kind": "lang_teaching", "quote": "笑った", "text": "越界"},
                        {"index": 1, "kind": "lang_teaching", "quote": "笑った", "text": "合法"},
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        produced = agent.generate_batch(_segments(), LANG_PRESET).notes_by_position
        self.assertEqual(sorted(produced), [1])
        self.assertEqual(produced[1][0].text, "合法")

    def test_kind_mismatch_dropped(self) -> None:
        """模型把 kind 寫成別的類型 → preset:kind 1:1 不符，整條丟棄。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {
                            "index": 0,
                            "kind": "r18_supplement",
                            "quote": "食べられる",
                            "text": "類型錯",
                        }
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        batch = agent.generate_batch(_segments(), LANG_PRESET)
        self.assertEqual(batch.notes_by_position, {})
        self.assertFalse(batch.ok)

    def test_invalid_response_returns_empty_with_event(self) -> None:
        """notes 非 list → 空結果 + `editor_notes_generate_invalid` 事件。"""

        def handler(messages, tier, json_mode):
            return json.dumps({"notes": "oops"}, ensure_ascii=False)

        client = FakeClient(handler=handler)
        events = _collect_events(client)
        agent = EditorNoteAgent(client, _make_config())
        batch = agent.generate_batch(_segments(), R18_PRESET)
        self.assertEqual(batch.notes_by_position, {})
        self.assertFalse(batch.ok)
        self.assertIn("editor_notes_generate_invalid", [e["event"] for e in events])

    def test_single_segment_helper(self) -> None:
        """`generate(segment, preset)` 是批量為 1 的便捷入口。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {"index": 0, "kind": "lang_teaching", "quote": "食べられる", "text": "說明"}
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        notes = agent.generate(_segments()[0], LANG_PRESET)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].text, "說明")


if __name__ == "__main__":
    unittest.main()


class TestContextInjection(unittest.TestCase):
    """進度感知上下文注入（10-29 r18-note-roles-split 第二輪）。

    偵測：梗概＋角色基線入 user prompt；生成：梗概＋角色基線入 system、
    章內上下文入 user prompt。None 時區塊渲染為空（舊書相容）。
    """

    def _capture(self) -> tuple[list[tuple[str, str, str]], Any]:
        calls: list[tuple[str, str, str]] = []

        def handler(messages, tier, json_mode):
            calls.append((tier, messages[0]["content"], messages[1]["content"]))
            if json_mode:
                return "{}"

        return calls, handler

    def test_detect_injects_digest_and_char_brief(self):
        calls, handler = self._capture()
        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        context = EditorNoteContext(digest="標記-梗概X", char_brief="標記-角色Y")
        agent.detect(_segments(), ["lang_teaching"], context=context)
        combined = "\n".join(system + user for _, system, user in calls)
        self.assertIn("標記-梗概X", combined)
        self.assertIn("標記-角色Y", combined)

    def test_generate_injects_context_into_system_and_user(self):
        calls, handler = self._capture()
        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        # female＝tgt-only（2026-11-01）：章內上下文取 chapter_target，不餵原文節錄。
        context = EditorNoteContext(
            digest="標記-梗概X",
            char_brief="標記-角色Y",
            chapter_source="標記-原文Z",
            chapter_target="標記-譯文Z",
        )
        agent.generate_batch(_segments(), R18_PRESET, context=context)
        self.assertEqual(calls[0][0], "strong")
        _, system, user = calls[0]
        self.assertIn("標記-梗概X", system)
        self.assertIn("標記-角色Y", system)
        self.assertNotIn("標記-譯文Z", system)
        self.assertIn("標記-譯文Z", user)
        self.assertNotIn("標記-原文Z", user)  # 原文節錄不得進 tgt-only prompt

    def test_generate_prompt_respects_text_base(self):
        """輸入面契約（2026-11-01）：tgt-only preset 的生成 prompt 不得出現原文。

        這不是風格偏好，是結構保證——模型看不到原文，就不可能從原文借假名或補寫
        譯文沒有的事實。
        """
        calls, handler = self._capture()
        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        agent.generate_batch(_segments(), R18_PRESET)  # female＝tgt-only
        _, _system, user = calls[0]
        self.assertIn("譯文：", user)
        self.assertNotIn("原文：", user)

        calls, handler = self._capture()
        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        agent.generate_batch(_segments(), LANG_PRESET)  # lang_teaching＝source+target
        _, _system, user = calls[0]
        # numbered_pairs 的標籤沿用既有簡體「原文／译文」（不動既有渲染器）。
        self.assertIn("原文：", user)
        self.assertIn("译文：", user)

    def test_none_context_renders_empty_blocks(self):
        calls, handler = self._capture()
        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        agent.generate_batch(_segments(), LANG_PRESET)
        combined = calls[0][1] + calls[0][2]
        self.assertNotIn("editor_note_digest", combined)
        self.assertNotIn("editor_note_char_brief", combined)
        self.assertNotIn("editor_note_chapter_context", combined)


if __name__ == "__main__":
    unittest.main()


class TestContractResidueEvents(unittest.TestCase):
    """契約殘留觀測（10-29 r18-kana-and-glyph-p1）：假名／編輯旁白只發事件不改 text。"""

    def _run(self, kind: str, text: str) -> tuple[Any, list[dict]]:
        events: list[dict] = []

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "notes": [
                        {"index": 0, "kind": kind, "quote": "食べられる", "text": text}
                    ]
                },
                ensure_ascii=False,
            )

        agent = EditorNoteAgent(FakeClient(handler=handler), _make_config())
        agent._emit_event = lambda name, **kw: events.append({"event": name, **kw})
        preset = (
            R18_PRESET if kind == "r18_supplement" else DIRECTOR_PRESET
        )
        result = agent.generate_batch(_segments(), preset)
        return result, events

    def test_kana_residue_emits_event_and_keeps_text(self):
        result, events = self._run("r18_supplement", "「ひああっ」と声が出た。")
        names = [e["event"] for e in events]
        self.assertIn("editor_note_kana_residue", names)
        # 不修改、不丟棄（llm-output-preservation）
        self.assertIn("ひああっ", result.notes_by_position[0][0].text)

    def test_female_narration_residue_emits_event(self):
        """禁旁白的是 female（director 的規則 3 反而示範「此處……」）。"""
        result, events = self._run("r18_supplement", "此處是她被壓住的瞬間。")
        names = [e["event"] for e in events]
        self.assertIn("editor_note_narration_residue", names)
        self.assertIn("此處", result.notes_by_position[0][0].text)

    def test_director_narration_is_allowed(self):
        """director 是第三人稱編導拆解，用「此處」不算違規（不得誤報）。"""
        _result, events = self._run("r18_director_supplement", "此處是突襲的瞬間。")
        self.assertEqual(events, [])

    def test_third_person_residue_emits_event(self):
        """第三人稱破功（10-31 實測 3/46）：引號外「她」發事件，不改 text。"""
        result, events = self._run("r18_supplement", "她被頂得整個人抬不起腰。")
        self.assertIn("editor_note_third_person_residue", [e["event"] for e in events])
        self.assertIn("她", result.notes_by_position[0][0].text)

    def test_third_person_inside_quotes_is_ignored(self):
        """引號內引用她自己的話含「她」不算破功（不得誤報）。"""
        _result, events = self._run("r18_supplement", "我喊「她不會懂的」，喉嚨就啞了。")
        self.assertNotIn(
            "editor_note_third_person_residue", [e["event"] for e in events]
        )

    def test_director_third_person_is_allowed(self):
        """director 本體就是第三人稱；「她」不該觸發 female 的破功觀測。"""
        _result, events = self._run("r18_director_supplement", "她被逼著把腿撐開。")
        self.assertNotIn(
            "editor_note_third_person_residue", [e["event"] for e in events]
        )

    def test_automation_run_emits_event(self):
        """連續自動化句（≥2）→ 事件；ch12 實測「穴口自己張開、自己吞」即此類。"""
        _result, events = self._run(
            "r18_supplement", "人家穴口自己張開、自己吞了那一頂。小穴自己夾。"
        )
        self.assertIn("editor_note_automation_run", [e["event"] for e in events])
        self.assertEqual(events[0]["run"], 2)

    def test_single_automation_sentence_is_fine(self):
        """單句自動化是契約允許的佐料（全條至多一次）→ 不誤報。"""
        _result, events = self._run("r18_supplement", "小穴自己夾了一下，可人家偏要。")
        self.assertNotIn("editor_note_automation_run", [e["event"] for e in events])

    def test_decorative_adverb_emits_event(self):
        """裝飾性副詞（慢慢地／狠狠地…）→ 觀測事件；不改寫（llm-output-preservation）。"""
        result, events = self._run("r18_supplement", "他慢慢地頂進來，人家狠狠地夾。")
        self.assertIn("editor_note_adverb_residue", [e["event"] for e in events])
        self.assertIn("慢慢地", result.notes_by_position[0][0].text)

    def test_pronoun_drift_emits_event(self):
        """章內混用自稱（人家＋我，引號外）→ 事件；引號內的「我」不算漂移。"""
        _result, events = self._run("r18_supplement", "人家偏要。我又夾緊了。")
        self.assertIn("editor_note_pronoun_drift", [e["event"] for e in events])
        _result, clean = self._run("r18_supplement", "人家說「我不管」，可是偏要。")
        self.assertNotIn("editor_note_pronoun_drift", [e["event"] for e in clean])

    def test_clean_text_emits_nothing(self):
        _result, events = self._run("r18_supplement", "腿中間自己就濕了。")
        self.assertEqual(events, [])

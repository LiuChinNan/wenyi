"""編者註記產生流程（pipeline/editor_notes_run.py）測試：fake provider + 真實 RunStore。

守恆點（PRD 驗收 1/2/3/6）：
- 總閘關閉 → 零 LLM 呼叫、章節檔 byte-identical；
- 命中段寫入 `meta.editor_notes`，`target` 不變；
- 同 kind 舊註記幂等替換（不累積）、未啟用 kind 的既有註記原樣保留；
- `chapters=` 限章時只動指定章。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any

from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Document, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.editor_notes_run import run_editor_notes
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore

LANG_OK = "食べられる"


def _make_config(
    *, master: bool = True, r18: bool = False, concurrency: int = 1
) -> Config:
    return Config.from_dict(
        {
            "language": {
                "source": "ja",
                "target": "zh_TW",
                "editor_notes": master,
                "editor_presets": {
                    "preset_translator_master": True,
                    "preset_R18_female_master": r18,
                },
            },
            "pipeline": {"editor_notes_concurrency": concurrency},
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


def _chapter(index: int, sources_and_targets: list[tuple[str, str]], extra_meta=None) -> Chapter:
    """構建一章：text 段（含定稿譯文）＋ 可選既有 meta。"""
    segments = []
    for i, (source, target) in enumerate(sources_and_targets):
        meta = dict((extra_meta or {}).get(i, {}))
        segments.append(Segment(index=i, source=source, target=target, kind="text", meta=meta))
    return Chapter(index=index, title=f"第{index}章", segments=segments)


def _setup_store(root: str, chapters: list[Chapter]) -> RunStore:
    """用 stage_document 建立帶 manifest 的狀態目錄。"""
    store = RunStore(os.path.join(root, "state"))
    doc = Document(
        title="註記測試",
        source_lang="ja",
        target_lang="zh_TW",
        fmt="txt",
        chapters=chapters,
    )
    store.save_manifest(store.stage_document(doc))
    return store


def _handler(candidates: list[dict[str, Any]], notes: list[dict[str, Any]]):
    """偵測批與生成批各回固定 JSON（依 system 身份句路由）。"""

    def handler(messages, tier, json_mode):
        system = messages[0]["content"]
        if "候選分類器" in system:
            return json.dumps({"candidates": candidates}, ensure_ascii=False)
        return json.dumps({"notes": notes}, ensure_ascii=False)

    return handler


def _runtime(config: Config, handler) -> Any:
    """走 Orchestrator 裝配，取共享 runtime（Agent 單一來源）。"""
    orch = Orchestrator(config, client=FakeClient(handler=handler))
    return orch._runtime


class TestRunEditorNotes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def _main_chapter(self) -> Chapter:
        """3 段：0 新註記、1 同 kind 舊註記（應替換）、2 未啟用 kind 舊註記（應保留）。"""
        return _chapter(
            0,
            [
                (f"彼女は「{LANG_OK}」と言った。", "她說「可以吃」。"),
                (f"そして「{LANG_OK}」と笑った。", "然後笑著說「會被吃掉」。"),
                ("彼は黙った。", "他沉默了。"),
            ],
            extra_meta={
                1: {
                    "editor_notes": [
                        {
                            "kind": "lang_teaching",
                            "preset": "preset_translator_master",
                            "at": "segment_end",
                            "quote": LANG_OK,
                            "text": "舊的教學註記（應被替換）",
                        }
                    ]
                },
                2: {
                    "editor_notes": [
                        {
                            "kind": "r18_supplement",
                            "preset": "preset_R18_female_master",
                            "at": "segment_end",
                            "quote": "彼は",
                            "text": "未啟用 kind 的舊註記（應保留）",
                        }
                    ]
                },
            },
        )

    def _notes(self) -> list[dict[str, Any]]:
        return [
            {"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "可能形兼被動的雙關。"},
            {"index": 1, "kind": "lang_teaching", "quote": LANG_OK, "text": "此處的笑是掩飾。"},
        ]

    def test_master_switch_off_is_noop_without_llm_calls(self) -> None:
        """總閘關閉 → summary.enabled=False、零 LLM 呼叫、章節檔不動。"""
        store = _setup_store(self.root, [self._main_chapter()])
        before = open(store.chapter_path(0), "rb").read()
        client = FakeClient(handler=_handler([], []))
        orch = Orchestrator(_make_config(master=False), client=client)
        summary = run_editor_notes(orch._runtime, store)
        self.assertFalse(summary["enabled"])
        self.assertEqual(client.calls, [])
        self.assertEqual(open(store.chapter_path(0), "rb").read(), before)

    def test_notes_written_and_target_unchanged(self) -> None:
        """命中段寫入 meta；同 kind 舊註記替換、未啟用 kind 保留；target 不變。"""
        store = _setup_store(self.root, [self._main_chapter()])
        before = store.load_chapter(0)
        runtime = _runtime(
            _make_config(),
            _handler(
                [
                    {"index": 0, "kinds": ["lang_teaching"]},
                    {"index": 1, "kinds": ["lang_teaching"]},
                ],
                self._notes(),
            ),
        )
        summary = run_editor_notes(runtime, store)
        self.assertTrue(summary["enabled"])
        self.assertEqual(summary["kinds"], ["lang_teaching"])
        self.assertEqual(summary["segments_scanned"], 3)
        self.assertEqual(summary["candidates"], 2)
        self.assertEqual(summary["notes_written"], 2)
        self.assertEqual(summary["notes_replaced"], 1)  # seg1 的舊同 kind 註記被換掉

        after = store.load_chapter(0)
        # target 全文不變（譯文契約零接觸）
        self.assertEqual(
            [seg.target for seg in after.segments],
            [seg.target for seg in before.segments],
        )
        # 新註記
        notes0 = after.segments[0].meta["editor_notes"]
        self.assertEqual(len(notes0), 1)
        self.assertEqual(notes0[0]["kind"], "lang_teaching")
        self.assertEqual(notes0[0]["preset"], "preset_translator_master")
        # 同 kind → 幂等替換（不累積）
        notes1 = after.segments[1].meta["editor_notes"]
        self.assertEqual(len(notes1), 1)
        self.assertEqual(notes1[0]["text"], "此處的笑是掩飾。")
        # 未啟用 kind → 原樣保留
        notes2 = after.segments[2].meta["editor_notes"]
        self.assertEqual(len(notes2), 1)
        self.assertEqual(notes2[0]["kind"], "r18_supplement")

    def test_rerun_is_idempotent(self) -> None:
        """重跑不累積；hash 命中時第二輪 **0 生成 0 替換**（2026-11-01 快取契約）。"""
        store = _setup_store(self.root, [self._main_chapter()])
        handler = _handler(
            [{"index": 0, "kinds": ["lang_teaching"]}, {"index": 1, "kinds": ["lang_teaching"]}],
            self._notes(),
        )
        runtime = _runtime(_make_config(), handler)
        run_editor_notes(runtime, store)
        second = run_editor_notes(runtime, store)
        # 輸入文字與契約簽章都沒變 → 全部命中快取，不重打、不替換。
        self.assertEqual(second["notes_replaced"], 0)
        self.assertEqual(second["notes_written"], 0)
        after = store.load_chapter(0)
        self.assertEqual(len(after.segments[0].meta["editor_notes"]), 1)
        self.assertEqual(len(after.segments[1].meta["editor_notes"]), 1)
        self.assertEqual(len(after.segments[2].meta["editor_notes"]), 1)

    def test_second_run_hits_cache_with_zero_calls(self) -> None:
        """hash 快取（2026-11-01）：輸入與契約沒變 → 第二輪 **0 LLM 呼叫**。"""
        calls = {"n": 0}
        base = _handler(
            [{"index": 0, "kinds": ["lang_teaching"]}], self._notes()
        )

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            return base(messages, tier, json_mode)

        store = _setup_store(self.root, [self._main_chapter()])
        runtime = _runtime(_make_config(), handler)
        run_editor_notes(runtime, store)
        first = calls["n"]
        self.assertGreater(first, 0)
        run_editor_notes(runtime, store)
        self.assertEqual(calls["n"], first, "第二輪不該有任何 LLM 呼叫")

    def test_changed_target_regenerates_only_that_segment(self) -> None:
        """改一段譯文（review-apply／polish 情境）→ 只重打那一段。"""
        calls = {"n": 0}
        base = _handler(
            [
                {"index": 0, "kinds": ["lang_teaching"]},
                {"index": 1, "kinds": ["lang_teaching"]},
            ],
            self._notes(),
        )

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            return base(messages, tier, json_mode)

        store = _setup_store(self.root, [self._main_chapter()])
        runtime = _runtime(_make_config(), handler)
        run_editor_notes(runtime, store)

        chapter = store.load_chapter(0)
        chapter.segments[1].target = "改過的譯文（術語更新）"
        store.save_chapter(chapter)
        before = calls["n"]
        summary = run_editor_notes(runtime, store)
        # 只有一段過期 → 偵測 1 次 + 生成 1 次。
        self.assertEqual(calls["n"] - before, 2)
        self.assertEqual(summary["notes_written"], 1)

    def test_contract_change_invalidates_cache(self) -> None:
        """prompt 文案一改（契約簽章變）→ 全部重打，避免舊 hash 吃掉新規則。"""
        from dataclasses import replace

        from trans_novel.agents.editor_notes import EDITOR_NOTE_PRESETS

        calls = {"n": 0}
        base = _handler(
            [{"index": 0, "kinds": ["lang_teaching"]}], self._notes()
        )

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            return base(messages, tier, json_mode)

        store = _setup_store(self.root, [self._main_chapter()])
        runtime = _runtime(_make_config(), handler)
        run_editor_notes(runtime, store)

        preset = EDITOR_NOTE_PRESETS["preset_translator_master"]
        before = calls["n"]
        EDITOR_NOTE_PRESETS["preset_translator_master"] = replace(
            preset, action_clause=preset.action_clause + "（新規則）"
        )
        try:
            summary = run_editor_notes(runtime, store)
        finally:
            EDITOR_NOTE_PRESETS["preset_translator_master"] = preset
        self.assertGreater(calls["n"], before, "契約變更後必須重打")
        self.assertGreaterEqual(summary["notes_written"], 1)

    def test_detect_failure_is_not_cached_negatively(self) -> None:
        """偵測失敗（壞 JSON）不得寫進負向快取——否則一次故障讓該批永久跳過。"""
        calls = {"n": 0}

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            if "候選分類器" in messages[0]["content"]:
                return "{}"  # 缺 candidates → detect 失敗
            return json.dumps({"notes": []}, ensure_ascii=False)

        store = _setup_store(self.root, [self._main_chapter()])
        runtime = _runtime(_make_config(), handler)
        run_editor_notes(runtime, store)
        first = calls["n"]
        run_editor_notes(runtime, store)
        self.assertGreater(calls["n"], first, "偵測失敗後重跑必須再試一次")

    def test_chapter_scope_limits_to_given_chapter(self) -> None:
        """`chapters=` 限章：只處理指定章，其他章節檔不動。"""
        ch0 = self._main_chapter()
        ch1 = _chapter(1, [(f"彼女は「{LANG_OK}」と言った。", "她說「可以吃」。")])
        store = _setup_store(self.root, [ch0, ch1])
        before0 = open(store.chapter_path(0), "rb").read()
        runtime = _runtime(
            _make_config(),
            _handler(
                [{"index": 0, "kinds": ["lang_teaching"]}],
                [{"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "限章註記。"}],
            ),
        )
        summary = run_editor_notes(runtime, store, chapters=1)
        self.assertEqual([row["chapter"] for row in summary["chapters"]], [1])
        self.assertEqual(open(store.chapter_path(0), "rb").read(), before0)
        self.assertEqual(
            store.load_chapter(1).segments[0].meta["editor_notes"][0]["text"],
            "限章註記。",
        )

    def test_r18_preset_enabled_gets_its_own_kind(self) -> None:
        """兩個 preset 全開時，r18 候選段產生 r18_supplement 註記。"""
        store = _setup_store(
            self.root,
            [_chapter(0, [("彼は彼女を抱いた。", "他抱住了她。")])],
        )

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "候選分類器" in system:
                return json.dumps(
                    {"candidates": [{"index": 0, "kinds": ["r18_supplement"]}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "notes": [
                        {
                            "index": 0,
                            "kind": "r18_supplement",
                            # tgt-only（2026-11-01）：quote 取譯文子串
                            "quote": "他抱住了她",
                            "text": "此處女性角色的反應以身體緊繃為主。",
                        }
                    ]
                },
                ensure_ascii=False,
            )

        summary = run_editor_notes(_runtime(_make_config(r18=True), handler), store)
        self.assertEqual(summary["notes_written"], 1)
        notes = store.load_chapter(0).segments[0].meta["editor_notes"]
        self.assertEqual(notes[0]["kind"], "r18_supplement")
        self.assertEqual(notes[0]["preset"], "preset_R18_female_master")

    def test_male_gaze_presets_produce_their_own_kinds(self) -> None:
        """两个男凝 preset 全开：literary/coach 各按候选段写入自己的 kind。"""
        config = Config.from_dict(
            {
                "language": {
                    "source": "ja",
                    "target": "zh_TW",
                    "editor_notes": True,
                    "editor_presets": {
                        "preset_translator_master": False,
                        "preset_R18_literary_master": True,
                        "preset_R18_coach_master": True,
                    },
                },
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
        store = _setup_store(
            self.root,
            [
                _chapter(
                    0,
                    [
                        ("彼女は肩を强張らせた。", "她僵硬了肩膀。"),
                        ("指先が俺の胸を搔いた。", "指尖搔过我的胸口。"),
                    ],
                )
            ],
        )

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "候選分類器" in system:
                return json.dumps(
                    {
                        "candidates": [
                            {"index": 0, "kinds": ["r18_literary"]},
                            {"index": 1, "kinds": ["r18_coach"]},
                        ]
                    },
                    ensure_ascii=False,
                )
            kind = "r18_literary" if "文義補充" in system else "r18_coach"
            # r18_literary 是 source+target（quote 取原文）；r18_coach 是 tgt-only
            # （2026-11-01）→ quote 必須是譯文子串。
            quote = "肩を" if kind == "r18_literary" else "指尖搔过我的胸口"
            return json.dumps(
                {
                    "notes": [
                        {
                            "index": 0,
                            "kind": kind,
                            "quote": quote,
                            "text": f"{kind} 因果链注记。",
                        }
                    ]
                },
                ensure_ascii=False,
            )

        summary = run_editor_notes(_runtime(config, handler), store)
        self.assertEqual(summary["notes_written"], 2)
        ch = store.load_chapter(0)
        self.assertEqual(ch.segments[0].meta["editor_notes"][0]["kind"], "r18_literary")
        self.assertEqual(
            ch.segments[0].meta["editor_notes"][0]["preset"], "preset_R18_literary_master"
        )
        self.assertEqual(ch.segments[1].meta["editor_notes"][0]["kind"], "r18_coach")
        self.assertEqual(
            ch.segments[1].meta["editor_notes"][0]["preset"], "preset_R18_coach_master"
        )

    def test_clear_preview_counts_and_changes_nothing(self) -> None:
        """--clear 未帶 --yes：只報數量，0 次 LLM 呼叫、狀態逐字不動。"""
        store = _setup_store(self.root, [self._main_chapter()])

        def handler(messages, tier, json_mode):
            raise AssertionError("預覽閘不得呼叫任何模型")

        summary = run_editor_notes(
            _runtime(_make_config(), handler), store, clear=True, assume_yes=False
        )
        self.assertIs(summary.get("ran"), False)
        preview = summary["clear_preview"]
        # 只計啟用 kind（lang_teaching 1 條）；r18_supplement 非啟用 → 保留列。
        self.assertEqual(preview["total"], 1)
        self.assertEqual(preview["by_kind"], {"lang_teaching": 1})
        self.assertEqual(preview["preserved"], 1)
        after = store.load_chapter(0)
        self.assertEqual(
            after.segments[1].meta["editor_notes"][0]["text"], "舊的教學註記（應被替換）"
        )
        self.assertEqual(
            after.segments[2].meta["editor_notes"][0]["text"], "未啟用 kind 的舊註記（應保留）"
        )

    def test_clear_yes_wipes_enabled_notes_without_candidates(self) -> None:
        """--clear --yes：偵測不提任何候選也要清空啟用 kind 舊註記（revisit 缺口修復）。"""
        store = _setup_store(self.root, [self._main_chapter()])

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "候選分類器" in system:
                return json.dumps({"candidates": []}, ensure_ascii=False)
            raise AssertionError("無候選時不應進入生成批")

        summary = run_editor_notes(
            _runtime(_make_config(), handler), store, clear=True, assume_yes=True
        )
        self.assertEqual(summary["notes_cleared"], 1)
        self.assertEqual(summary["notes_written"], 0)
        after = store.load_chapter(0)
        self.assertNotIn("editor_notes", after.segments[1].meta)
        self.assertEqual(
            after.segments[2].meta["editor_notes"][0]["text"], "未啟用 kind 的舊註記（應保留）"
        )
        events = [
            json.loads(line)
            for line in open(os.path.join(store.run_dir, "events.jsonl"), encoding="utf-8")
            if line.strip()
        ]
        cleared = [e for e in events if e.get("event") == "editor_notes_cleared"]
        self.assertEqual(len(cleared), 1)
        self.assertEqual(cleared[0]["total"], 1)
        self.assertEqual(cleared[0]["by_kind"], {"lang_teaching": 1})

    def test_default_run_reports_zero_cleared(self) -> None:
        """非 clear 路徑行為不變：摘要 notes_cleared=0，舊註記走原幂等替換。"""
        store = _setup_store(self.root, [self._main_chapter()])
        handler = _handler(
            [{"index": 1, "kinds": ["lang_teaching"]}],
            [{"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "新註記"}],
        )
        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_cleared"], 0)
        self.assertEqual(summary["notes_replaced"], 1)
        self.assertNotIn("clear_preview", summary)
        self.assertNotIn("ran", summary)

    def test_generate_failure_keeps_existing_notes(self) -> None:
        """P0：偵測成功但生成批失敗 → 候選段的既有註記不得被清掉。"""
        store = _setup_store(self.root, [self._main_chapter()])

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "候選分類器" in system:
                return json.dumps(
                    {"candidates": [{"index": 1, "kinds": ["lang_teaching"]}]},
                    ensure_ascii=False,
                )
            raise RuntimeError("provider down")

        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_written"], 0)
        self.assertEqual(summary["notes_replaced"], 0)
        after = store.load_chapter(0)
        self.assertEqual(
            after.segments[1].meta["editor_notes"][0]["text"], "舊的教學註記（應被替換）"
        )

    def test_generate_empty_result_still_replaces(self) -> None:
        """生成成功但模型回空 → 仍視為「判定不需要」，舊註記移除（語意不回歸）。"""
        store = _setup_store(self.root, [self._main_chapter()])

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "候選分類器" in system:
                return json.dumps(
                    {"candidates": [{"index": 1, "kinds": ["lang_teaching"]}]},
                    ensure_ascii=False,
                )
            return json.dumps({"notes": []}, ensure_ascii=False)

        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_written"], 0)
        self.assertEqual(summary["notes_replaced"], 1)
        after = store.load_chapter(0)
        self.assertNotIn("editor_notes", after.segments[1].meta)

    def test_llm_failure_keeps_state_and_continues(self) -> None:
        """LLM 全失敗 → 不寫入、不拋例外（管線續跑），既有註記原樣保留。"""

        def handler(messages, tier, json_mode):
            raise RuntimeError("provider down")

        store = _setup_store(self.root, [self._main_chapter()])
        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_written"], 0)
        after = store.load_chapter(0)
        self.assertEqual(len(after.segments[1].meta["editor_notes"]), 1)
        self.assertEqual(
            after.segments[1].meta["editor_notes"][0]["text"], "舊的教學註記（應被替換）"
        )

    def test_concurrency_matches_serial_state(self) -> None:
        """concurrency=2 的章級 wave 必須與序列產生逐位元組相同的章節狀態。"""
        snapshots: list[tuple[int, list[str]]] = []
        for concurrency in (1, 2):
            with tempfile.TemporaryDirectory() as directory:
                chapters = [
                    _chapter(
                        i,
                        [
                            (f"彼女は「{LANG_OK}」と言った。", "她說「可以吃」。"),
                            ("彼は黙った。", "他沉默了。"),
                        ],
                    )
                    for i in range(4)
                ]
                store = _setup_store(directory, chapters)
                config = _make_config(concurrency=concurrency)
                handler = _handler(
                    [{"index": 0, "kinds": ["lang_teaching"]}],
                    [{"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "注"}],
                )
                summary = run_editor_notes(_runtime(config, handler), store)
                bodies = []
                for i in range(4):
                    path = os.path.join(directory, "state", "chapters", f"ch{i}.json")
                    with open(path, encoding="utf-8") as f:
                        bodies.append(f.read())
                snapshots.append((summary["notes_written"], bodies))
        self.assertEqual(snapshots[0][0], 4)
        self.assertEqual(snapshots[0], snapshots[1])

    def test_chapter_context_injected_into_prompts(self) -> None:
        """進度感知：章 digest＋章角色索引＋章內上下文要抵達 LLM 呼叫（偵測與生成）。"""
        store = _setup_store(self.root, [self._main_chapter()])
        chapter = store.load_chapter(0)
        chapter.meta["source_digest"] = "標記-梗概D"
        store.save_chapter(chapter)
        store.save_analysis(
            {
                "characters": [
                    {
                        "source": "彼女",
                        "target": "她",
                        "kind": "person",
                        "pragmatics": {"deixis": "自稱「あたし」，稱對方「あなた」"},
                    }
                ]
            }
        )
        seen: list[str] = []

        base_handler = _handler(
            [{"index": 0, "kinds": ["lang_teaching"]}],
            [{"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "注"}],
        )

        def handler(messages, tier, json_mode):
            seen.append(messages[0]["content"] + "\n" + messages[1]["content"])
            return base_handler(messages, tier, json_mode)

        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_written"], 1)
        combined = "\n".join(seen)
        self.assertIn("標記-梗概D", combined)
        # 角色基線來自 style_brief（身份短行含 target(source)）。
        self.assertIn("她(彼女)", combined)
        # 自稱基線（10-31 重生成實測：註記自稱漂離譯文）——pragmatics.deixis 的自稱
        # 要抵達生成端，讓自稱「由角色基線決定」。
        self.assertIn("自稱基線", combined)
        self.assertIn("自稱「あたし」", combined)
        # 章內上下文＝本章原文節錄（生成端 user 區塊）。
        self.assertIn("彼は黙った。", combined)

    def test_norm_subfield_reaches_prompts_without_extra_call(self) -> None:
        """規範落差走既有角色掃描（state 子欄位）：注入 prompt 且**不新增 LLM 呼叫**。

        2026-10-31 主上定案：章級摘要 prompt 已有角色掃描，norm 只能當它的子欄位，
        不得新增頂層 key，也不得為此多開一次 LLM 呼叫。
        """
        store = _setup_store(self.root, [self._main_chapter()])
        chapter = store.load_chapter(0)
        chapter.meta["source_state"] = {
            "菜実": "①關係/性進度：本章僅被看 ②衣著：全裸 "
            "③規範落差：世界已解禁、她仍遮；本章曲線＝試探→放開一次",
        }
        store.save_chapter(chapter)

        calls = {"n": 0}
        seen: list[str] = []

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            seen.append(messages[0]["content"] + "\n" + messages[1]["content"])
            if "候選分類器" in messages[0]["content"]:
                return json.dumps(
                    {"candidates": [{"index": 0, "kinds": ["lang_teaching"]}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"notes": [{"index": 0, "kind": "lang_teaching", "quote": LANG_OK, "text": "注"}]},
                ensure_ascii=False,
            )

        summary = run_editor_notes(_runtime(_make_config(), handler), store)
        self.assertEqual(summary["notes_written"], 1)
        # 只有偵測＋生成兩次呼叫：不得為規範推導多開一步。
        self.assertEqual(calls["n"], 2)
        combined = "\n".join(seen)
        self.assertIn("世界已解禁", combined)
        self.assertIn("試探→放開一次", combined)

    def test_segment_without_target_is_skipped(self) -> None:
        """未翻譯段（無 target）不進掃描範圍。"""
        store = _setup_store(
            self.root,
            [_chapter(0, [(f"「{LANG_OK}」", "她說「可以吃」。")])],
        )
        chapter = store.load_chapter(0)
        chapter.segments[0].target = None
        store.save_chapter(chapter)
        runtime = _runtime(_make_config(), _handler([], []))
        summary = run_editor_notes(runtime, store)
        self.assertEqual(summary["segments_scanned"], 0)


if __name__ == "__main__":
    unittest.main()

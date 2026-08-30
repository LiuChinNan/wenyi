"""编排器端到端 + 断点续跑测试（离线 FakeClient）。"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.agents.polisher import PolisherError
from trans_novel.agents.reviewer import ReviewOutputError
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.llm.usage import UsageSample
from trans_novel.pipeline.orchestrator import Orchestrator, _normalize_lang
from trans_novel.pipeline.runstore import STATUS_DONE, STATUS_PENDING, RunStore
from trans_novel.pipeline.understanding import UnderstandingService


def _translated_para_count(calls) -> int:
    """统计送进翻译模型的源段总数（按编号行计）。"""
    n = 0
    for c in calls:
        if "文学翻译" in c["messages"][0]["content"]:
            n += len(re.findall(r"^\[(\d+)\]", c["messages"][-1]["content"], re.MULTILINE))
    return n


def _review_json(user: str, issues: list[dict]) -> str:
    """构造带完整性回执的 Reviewer 测试响应。"""
    return json.dumps(
        {
            "issues": issues,
            "reviewed_segments": len(re.findall(r"^\[(\d+)\]", user, re.MULTILINE)),
            "complete": True,
        },
        ensure_ascii=False,
    )


def _fix_json(user: str, replacement: str) -> str:
    """从 Fixer 请求回显身份字段，并构造完整临时替换协议。"""

    def field(name: str) -> str:
        match = re.search(rf"^{name}:\s*(.+)$", user, re.MULTILINE)
        if match is None:
            raise AssertionError(f"Fixer prompt missing {name}")
        return match.group(1).strip()

    return json.dumps(
        {
            "segment_ref": field("segment_ref"),
            "before_hash": field("before_hash"),
            "issue_ids": json.loads(field("issue_ids")),
            "replacement": replacement,
            "complete": True,
        },
        ensure_ascii=False,
    )


def _config(state_dir: str):
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "segment": {"max_chars_per_batch": 1800},
            "pipeline": {
                "review": True,
                "backtranslate_sample": 0.0,
                "consistency_qa": True,
            },
            "paths": {"state_dir": state_dir},
        }
    )


class MeteredFakeClient(FakeClient):
    """每次离线调用都记录一小笔用量，用于验证 Review 用量隔离。"""

    def complete(
        self,
        messages,
        *,
        tier="strong",
        json_mode=False,
        max_tokens=None,
        stage=None,
        schema=None,
    ):
        self.usage.record(
            tier,
            UsageSample(
                prompt_tokens=5,
                completion_tokens=3,
                total_tokens=8,
                cache_miss_tokens=5,
            ),
            stage,
        )
        return super().complete(
            messages,
            tier=tier,
            json_mode=json_mode,
            max_tokens=max_tokens,
            stage=stage,
            schema=schema,
        )


class TestOrchestrator(unittest.TestCase):
    def test_annotation_alignment_merges_continuations_and_persists_offsets(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = _config(os.path.join(directory, "state"))
            cfg.source_lang = "en"
            cfg.pipeline.annotation_alignment = True

            def handler(messages, tier, json_mode):
                if "align EPUB annotation markers" in messages[0]["content"]:
                    self.assertEqual(tier, "cheap")
                    return json.dumps(
                        {
                            "items": [
                                {
                                    "unit_id": "ch0:tn0_0",
                                    "marked_target": "阿尔法⟪tn0_0_annotation_0⟫ 贝塔",
                                }
                            ],
                        },
                        ensure_ascii=False,
                    )
                return routing_handler(messages, tier, json_mode)

            chapter = Chapter(
                index=0,
                segments=[
                    Segment(
                        index=0,
                        source="Alpha ",
                        target="阿尔法 ",
                        anchor="tn0_0",
                        meta={
                            "epub_annotations": {
                                "version": 1,
                                "source_length": len("Alpha beta"),
                                "items": [
                                    {
                                        "id": "tn0_0_annotation_0",
                                        "mode": "point",
                                        "source_start": 5,
                                        "source_end": 5,
                                        "source_text": "",
                                        "marker_text": "1",
                                    }
                                ],
                            }
                        },
                    ),
                    Segment(index=1, source="beta", target="贝塔", cont=True),
                ],
            )
            store = RunStore(os.path.join(directory, "state", "book"))
            client = FakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)

            orch._align_annotations_after_batch(
                0,
                chapter,
                0,
                2,
                store,
            )

            saved = store.load_chapter(0)
            metadata = saved.segments[0].meta["epub_annotations"]
            self.assertEqual(metadata["placements"][0]["target_start"], len("阿尔法"))
            self.assertEqual(metadata["placements"][0]["target_end"], len("阿尔法"))
            self.assertEqual(metadata["placements"][0]["status"], "aligned")
            self.assertTrue(metadata["target_digest"])
            calls = [
                call
                for call in client.calls
                if "align EPUB annotation markers" in call["messages"][0]["content"]
            ]
            self.assertEqual(len(calls), 1)

    def test_annotation_alignment_waits_for_final_continuation(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = _config(os.path.join(directory, "state"))
            cfg.source_lang = "en"
            cfg.pipeline.annotation_alignment = True
            requested: list[str] = []

            def handler(messages, tier, json_mode):
                if "align EPUB annotation markers" in messages[0]["content"]:
                    requested.append(messages[-1]["content"])
                    return json.dumps(
                        {
                            "items": [
                                {
                                    "unit_id": "ch0:tn0_0",
                                    "marked_target": "甲⟪tn0_0_annotation_0⟫乙",
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                return routing_handler(messages, tier, json_mode)

            chapter = Chapter(
                index=0,
                segments=[
                    Segment(
                        index=0,
                        source="Alpha ",
                        target="甲",
                        anchor="tn0_0",
                        meta={
                            "epub_annotations": {
                                "version": 1,
                                "source_length": len("Alpha beta"),
                                "items": [
                                    {
                                        "id": "tn0_0_annotation_0",
                                        "mode": "point",
                                        "source_start": 5,
                                        "source_end": 5,
                                        "source_text": "",
                                        "marker_text": "1",
                                    }
                                ],
                            }
                        },
                    ),
                    Segment(index=1, source="beta", target=None, cont=True),
                ],
            )
            store = RunStore(os.path.join(directory, "state", "book"))
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))

            orch._align_annotations_after_batch(0, chapter, 0, 1, store)
            self.assertEqual(requested, [])

            chapter.segments[1].target = "乙"
            orch._align_annotations_after_batch(0, chapter, 1, 1, store)

            self.assertEqual(len(requested), 1)
            self.assertIn('"immutable_target": "甲乙"', requested[0])
            saved = store.load_chapter(0)
            self.assertEqual(
                saved.segments[0].meta["epub_annotations"]["placements"][0]["target_start"],
                1,
            )

    def test_annotation_alignment_processes_multiple_segments_sequentially(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = _config(os.path.join(directory, "state"))
            cfg.source_lang = "en"
            cfg.pipeline.annotation_alignment = True
            requested_units: list[str] = []

            def annotation_meta(annotation_id: str) -> dict:
                return {
                    "epub_annotations": {
                        "version": 1,
                        "source_length": 1,
                        "items": [
                            {
                                "id": annotation_id,
                                "mode": "point",
                                "source_start": 1,
                                "source_end": 1,
                                "source_text": "",
                                "marker_text": "1",
                            }
                        ],
                    }
                }

            def handler(messages, tier, json_mode):
                if "align EPUB annotation markers" not in messages[0]["content"]:
                    return routing_handler(messages, tier, json_mode)
                user = messages[-1]["content"]
                if '"unit_id": "ch0:a"' in user:
                    unit_id, target, annotation_id = "ch0:a", "甲", "a_note"
                else:
                    unit_id, target, annotation_id = "ch0:b", "乙", "b_note"
                requested_units.append(unit_id)
                return json.dumps(
                    {
                        "items": [
                            {
                                "unit_id": unit_id,
                                "marked_target": f"{target}⟪{annotation_id}⟫",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )

            chapter = Chapter(
                index=0,
                segments=[
                    Segment(
                        index=0,
                        source="A",
                        target="甲",
                        anchor="a",
                        meta=annotation_meta("a_note"),
                    ),
                    Segment(
                        index=1,
                        source="B",
                        target="乙",
                        anchor="b",
                        meta=annotation_meta("b_note"),
                    ),
                ],
            )
            store = RunStore(os.path.join(directory, "state", "book"))
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))

            orch._align_annotations_after_batch(0, chapter, 0, 2, store)

            self.assertEqual(requested_units, ["ch0:a", "ch0:b"])
            saved = store.load_chapter(0)
            for segment in saved.segments:
                self.assertEqual(
                    segment.meta["epub_annotations"]["placements"][0]["target_start"],
                    1,
                )

    def test_prepare_retries_after_analysis_failure(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))

            def fail_analysis(messages, tier, json_mode):
                raise RuntimeError("temporary model failure")

            with self.assertRaisesRegex(RuntimeError, "temporary model failure"):
                Orchestrator(cfg, client=FakeClient(handler=fail_analysis)).prepare(txt)

            run_dirs = [os.path.join(cfg.state_dir, name) for name in os.listdir(cfg.state_dir)]
            self.assertEqual(len(run_dirs), 1)
            self.assertFalse(os.path.isfile(os.path.join(run_dirs[0], "manifest.json")))

            store = Orchestrator(cfg, client=FakeClient(handler=routing_handler)).prepare(txt)
            self.assertTrue(store.exists())
            self.assertTrue(store.load_manifest()["initialized"])
            self.assertIsNotNone(store.load_analysis())

    def test_full_run_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            state = os.path.join(d, "state")
            cfg = _config(state)

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            store = orch.run(txt)

            # 全部章节标记 done
            m = store.load_manifest()
            self.assertEqual(len(m["chapters"]), 2)
            self.assertTrue(all(c["status"] == STATUS_DONE for c in m["chapters"]))

            # 每段都有译文（未启用内联润色 → 直接为翻译输出）
            ch0 = store.load_chapter(0)
            self.assertTrue(all(s.target for s in ch0.text_segments))

            # 术语抽取写入了「堀北」；分析器种入了「绫小路」
            from trans_novel.glossary.store import GlossaryStore

            g = GlossaryStore(store.glossary_path)
            self.assertIsNotNone(g.get_term("綾小路"))
            self.assertIsNotNone(g.get_term("堀北"))
            g.close()

            # ── 续跑：所有章已 done，不应再产生翻译调用 ──
            client2 = FakeClient(handler=routing_handler)
            orch2 = Orchestrator(cfg, client=client2)
            orch2.run(txt)  # resume 语义
            translate_calls = [
                c for c in client2.calls if "文学翻译" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(translate_calls), 0)

    def test_inline_polish_rewrites_batches_when_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.polish = True

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            # 每批译文经 strict 润色：target 为 polisher 输出（"润{i}"）而非翻译输出（"译{i}"）
            ch0 = store.load_chapter(0)
            self.assertTrue(all(s.target and s.target.startswith("润") for s in ch0.text_segments))
            polish_calls = [
                c for c in client.calls
                if "潤色编辑" in c["messages"][0]["content"]
                or "润色编辑" in c["messages"][0]["content"]
            ]
            self.assertTrue(polish_calls)
            translation_requests = [
                c["messages"][-1]["content"]
                for c in client.calls
                if "文学翻译" in c["messages"][0]["content"]
            ]
            self.assertGreaterEqual(len(translation_requests), 2)
            # 下一章上下文必须使用章末润色后的译文，而不是翻译初稿。
            self.assertIn("润0", translation_requests[1])

    def test_inline_polish_skipped_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))  # pipeline.polish 默认关

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            ch0 = store.load_chapter(0)
            self.assertTrue(all(s.target and s.target.startswith("译") for s in ch0.text_segments))
            polish_calls = [
                c for c in client.calls
                if "潤色编辑" in c["messages"][0]["content"]
                or "润色编辑" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(polish_calls), 0)

    def test_chapter_polish_pass_defers_failed_subbatch_and_continues(self):
        """章末潤色遍：子批 PolisherError 不降級為成功——記 polish_deferred、
        該子批保持 False、其餘子批繼續翻 True，異常不洩漏到章級。"""

        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 1  # 每段独立子批，便于精确触发单批失败
            store = RunStore(os.path.join(d, "state", "book"))
            chapter = Chapter(
                index=0,
                title="第一章",
                segments=[
                    Segment(index=0, source="FAIL源文甲", target="译文甲", polished=False),
                    Segment(index=1, source="源文乙", target="译文乙", polished=False),
                ],
            )

            class FakePolisher:
                def rewrite(self, mode, targets, *, sources=None, glossary_terms=None, style=""):
                    if any("FAIL" in s for s in (sources or [])):
                        raise PolisherError("polished_mismatch")
                    return [f"{t}润" for t in targets]

            orch = Orchestrator(cfg, client=FakeClient())
            orch.polisher = FakePolisher()

            orch._run_chapter_polish_pass(
                0, store, chapter, chapter.text_segments, [], ""
            )

            # 失败子批保持 False；成功子批翻 True 且译文被覆写
            self.assertFalse(chapter.segments[0].polished)
            self.assertTrue(chapter.segments[1].polished)
            self.assertEqual(chapter.segments[1].target, "译文乙润")
            # polish_deferred 事件存在且 reason 正确
            events = [
                json.loads(line)
                for line in Path(store.event_log_path).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            deferred = [e for e in events if e.get("event") == "polish_deferred"]
            self.assertEqual(len(deferred), 1)
            self.assertEqual(deferred[0]["reason"], "polished_mismatch")
            self.assertEqual(deferred[0]["start_index"], 0)
            self.assertEqual(deferred[0]["count"], 1)

    def test_translate_without_polish_marks_segments_unpolished(self):
        """解耦：pipeline.polish=False 時翻譯只產出 polished=False 的譯文。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.polish = False
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            store = orch.run(txt, only_chapter=0)

            chapter = store.load_chapter(0)
            for s in chapter.text_segments:
                self.assertTrue(s.target, "译文非空")
                self.assertFalse(s.polished, "翻譯只產出 polished=False")
            # chapters JSON 可見：to_dict 含 polished 鍵且為 false
            for seg in chapter.to_dict()["segments"]:
                self.assertIn("polished", seg)
                self.assertIs(seg["polished"], False)

    def test_translate_with_polish_flips_flag_and_persists(self):
        """pipeline.polish=True 時章末潤色遍成功 → polished=True 且增量落盤。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.polish = True
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            store = orch.run(txt, only_chapter=0)

            chapter = store.load_chapter(0)
            for s in chapter.text_segments:
                self.assertTrue(s.target, "译文非空")
                self.assertTrue(s.polished, "潤色遍成功翻 True")
            # 增量落盤：重新從磁碟載入仍為 True
            reloaded = store.load_chapter(0)
            self.assertTrue(
                all(s.polished for s in reloaded.text_segments),
                "polished=True 已落盤",
            )

    def test_legacy_chapter_without_polished_field_loads_and_skips_polish(self):
        """舊格式章檔（無 polished 欄位）載入不報錯，潤色遍視為已潤色跳過。"""
        # 遺留段（polished 缺省 = None）載入不報錯
        chapter = Chapter.from_dict(
            {
                "index": 0,
                "segments": [{"index": 0, "source": "源文", "target": "译文"}],
            }
        )
        self.assertIsNone(chapter.segments[0].polished)

        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state", "book"))
            orch = Orchestrator(cfg, client=FakeClient())
            # 潤色遍對 polished is None 的遺留段跳過：不送 LLM、不產生事件
            orch._run_chapter_polish_pass(
                0, store, chapter, chapter.text_segments, [], ""
            )
            self.assertIsNone(chapter.segments[0].polished)
            event_path = Path(store.event_log_path)
            events = [
                json.loads(line)
                for line in event_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ] if event_path.exists() else []
            self.assertEqual([e for e in events if e.get("event") == "polish_deferred"], [])

    def test_resume_after_partial(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            state = os.path.join(d, "state")
            cfg = _config(state)

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            # 只翻第 0 章
            store = orch.run(txt, only_chapter=0)
            m = store.load_manifest()
            self.assertEqual(m["chapters"][0]["status"], STATUS_DONE)
            self.assertNotEqual(m["chapters"][1]["status"], STATUS_DONE)

            # 续跑应只补翻第 1 章
            client2 = FakeClient(handler=routing_handler)
            orch2 = Orchestrator(cfg, client=client2)
            chapter_indices = [chapter["index"] for chapter in m["chapters"]]
            expected_total, expected_done = orch2._progress_counts(store, chapter_indices)
            progress_events: list[tuple[int, int, str]] = []
            store2 = orch2.run(
                txt,
                progress=lambda done, total, label: progress_events.append((done, total, label)),
            )
            m2 = store2.load_manifest()
            self.assertTrue(all(c["status"] == STATUS_DONE for c in m2["chapters"]))
            chapter_label = Orchestrator._chapter_progress_label(store.load_chapter(1).title, 1)
            first_chapter_progress = next(
                event for event in progress_events if event[2] == chapter_label
            )
            self.assertEqual(
                first_chapter_progress,
                (expected_done, expected_total, chapter_label),
            )


class TestSegmentLevelResume(unittest.TestCase):
    def _tr_handler(self, tag):
        """返回带标记的翻译 handler（译文形如 {tag}译{i}），其余走默认路由。"""

        def handler(messages, tier, json_mode):
            if "文学翻译" in messages[0]["content"]:
                n = len(re.findall(r"^\[(\d+)\]", messages[-1]["content"], re.MULTILINE))
                return json.dumps(
                    {"translations": [f"{tag}译{i}" for i in range(n)]},
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        return handler

    def test_resume_skips_done_segments_keeps_their_text(self):
        """中断后续跑：已译完的段原样保留、不重翻；只补译未完成的段。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 8  # 每段≈独立批，便于精确续跑

            # 第一次：用 R1 译完第 0 章
            c1 = FakeClient(handler=self._tr_handler("R1"))
            store = Orchestrator(cfg, client=c1).run(txt, only_chapter=0)
            ch = store.load_chapter(0)
            self.assertTrue(all(s.target and s.target.startswith("R1") for s in ch.text_segments))

            # 模拟中断：清空最后一段译文、章状态改回 pending
            ch.segments[-1].target = ""
            store.save_chapter(ch)
            store.set_chapter_status(0, STATUS_PENDING)

            # 第二次：用 R2 续跑——只应补译被清空的那 1 段
            c2 = FakeClient(handler=self._tr_handler("R2"))
            Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(c2.calls), 1)  # 仅 1 段被重翻

            ch2 = store.load_chapter(0)
            # 之前已译的段仍是 R1（未被跨位置复用、也未重翻），补译段是 R2
            first_target = ch2.text_segments[0].target
            last_target = ch2.text_segments[-1].target
            self.assertIsNotNone(first_target)
            self.assertIsNotNone(last_target)
            assert first_target is not None
            assert last_target is not None
            self.assertTrue(first_target.startswith("R1"))
            self.assertTrue(last_target.startswith("R2"))

    def test_resume_splits_mixed_batch_after_budget_change(self):
        """大批次内只缺一段时，也不能覆盖同批已有译文。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 100_000

            first_client = FakeClient(handler=self._tr_handler("R1"))
            store = Orchestrator(cfg, client=first_client).run(txt, only_chapter=0)
            chapter = store.load_chapter(0)
            chapter.text_segments[-1].target = ""
            store.save_chapter(chapter)
            store.set_chapter_status(0, STATUS_PENDING)

            # 改变预算后，新分批仍可能把已完成段与空段放在一起。
            cfg.segment.max_chars_per_batch = 50_000
            second_client = FakeClient(handler=self._tr_handler("R2"))
            Orchestrator(cfg, client=second_client).run(txt, only_chapter=0)

            self.assertEqual(_translated_para_count(second_client.calls), 1)
            resumed = store.load_chapter(0).text_segments
            self.assertTrue(
                all((segment.target or "").startswith("R1") for segment in resumed[:-1])
            )
            self.assertTrue((resumed[-1].target or "").startswith("R2"))


class TestBookUnderstanding(unittest.TestCase):
    def _translate_user(self, calls) -> str:
        """返回最后一次翻译调用送进模型的 user 文本。"""
        for c in reversed(calls):
            if "文学翻译" in c["messages"][0]["content"]:
                return c["messages"][-1]["content"]
        return ""

    def test_prepass_builds_and_injects(self):
        """预扫产出逐章梗概+全书概览，并注入翻译 prompt。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            # 逐章梗概落盘到 chapter.meta.source_digest
            self.assertTrue(store.load_chapter(0).meta.get("source_digest"))
            # 全书概览落盘到 analysis
            self.assertTrue((store.load_analysis() or {}).get("book_synopsis"))

            # 翻译 prompt 注入了全书概览 / 本章梗概块（且非「（无）」占位）
            user = self._translate_user(client.calls)
            self.assertIn("【全书概览】", user)
            self.assertIn("【本章梗概】", user)
            self.assertIn("全书概览", user)  # fake 概览正文
            self.assertIn("本章梗概", user)  # fake 逐章梗概正文

    def test_chapter_analysis_persists_and_aggregates(self):
        """逐章证据落盘 chapter.meta，汇总覆写书级 scope 并重 seed 术语库。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            # 每章 chapter_analysis 落盘（fake 逐章分析师返回 characters/style_note）
            manifest = store.load_manifest()
            for item in manifest["chapters"]:
                ca = store.load_chapter(item["index"]).meta.get("chapter_analysis")
                self.assertIsInstance(ca, dict)
                assert isinstance(ca, dict)
                self.assertTrue(store.load_chapter(item["index"]).meta.get("source_digest"))
                self.assertTrue(ca.get("style_note"))
            # 至少一章有角色证据（准入闸按源文过滤捏造实体，非每章都有）
            any_chars = any(
                (store.load_chapter(item["index"]).meta.get("chapter_analysis") or {})
                .get("characters")
                for item in manifest["chapters"]
            )
            self.assertTrue(any_chars)

            # 汇总覆写书级 scope
            analysis = store.load_analysis() or {}
            self.assertTrue(analysis.get("characters"))
            self.assertTrue(analysis.get("style_notes"))

            # 术语库重 seed 且 first_chapter 为真实最早出现章（非 0）
            glossary = GlossaryStore(store.glossary_path)
            try:
                term = glossary.get_term("綾小路")
                self.assertIsNotNone(term)
                if term is not None:
                    self.assertIsNotNone(term.first_chapter)
                    self.assertEqual(term.status, "ok")  # FINAL，非 provisional
            finally:
                glossary.close()

    def test_resume_skips_chapter_analysis(self):
        """续跑：已分析章节不再产生逐章分析调用（幂等）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            Orchestrator(cfg, client=FakeClient(handler=routing_handler)).run(txt)

            c2 = FakeClient(handler=routing_handler)
            Orchestrator(cfg, client=c2).run(txt)
            chapter_analysis_calls = [
                c
                for c in c2.calls
                if "逐章分析师" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(chapter_analysis_calls), 0)

    def test_resume_skips_failed_chapter_analysis(self):
        """失败回退的空证据落盘后，续跑不得再次消费 LLM。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))

            def failed_chapter_analysis(messages, tier, json_mode):
                if "逐章分析师" in messages[0]["content"]:
                    raise RuntimeError("temporary chapter analysis failure")
                return routing_handler(messages, tier, json_mode)

            store = Orchestrator(cfg, client=FakeClient(handler=failed_chapter_analysis)).run(txt)
            self.assertTrue(
                all(
                    "chapter_analysis" in store.load_chapter(item["index"]).meta
                    for item in store.load_manifest()["chapters"]
                )
            )

            resumed = FakeClient(handler=failed_chapter_analysis)
            Orchestrator(cfg, client=resumed).run(txt)
            self.assertEqual(
                sum("逐章分析师" in call["messages"][0]["content"] for call in resumed.calls),
                0,
            )

    def test_prepare_for_translation_builds_understanding_without_targets(self):
        """准备模式落盘分析、初始术语和全书概览，但不翻译正文。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)

            store = Orchestrator(
                cfg,
                client=client,
            ).prepare_for_translation(txt)

            manifest = store.load_manifest()
            self.assertTrue(store.load_analysis())
            self.assertTrue((store.load_analysis() or {}).get("book_synopsis"))
            glossary = GlossaryStore(store.glossary_path)
            try:
                self.assertGreater(glossary.stats()["terms"], 0)
            finally:
                glossary.close()
            for item in manifest["chapters"]:
                chapter = store.load_chapter(item["index"])
                self.assertTrue(chapter.meta.get("source_digest"))
                self.assertTrue(all(segment.target is None for segment in chapter.segments))
            translate_calls = [
                call for call in client.calls if "文学翻译" in call["messages"][0]["content"]
            ]
            self.assertEqual(translate_calls, [])

    def test_prescan_parallel(self):
        """并行预扫：多线程 digest 后各章梗概按章序落盘，翻译注入正常。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.prescan_concurrency = 3

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            m = store.load_manifest()
            for c in m["chapters"]:
                self.assertTrue(store.load_chapter(c["index"]).meta.get("source_digest"))
            self.assertTrue((store.load_analysis() or {}).get("book_synopsis"))
            user = self._translate_user(client.calls)
            self.assertIn("【本章梗概】", user)

    def test_resume_skips_prepass(self):
        """续跑：梗概/概览已落盘，不再产生预扫调用。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            Orchestrator(cfg, client=FakeClient(handler=routing_handler)).run(txt)

            c2 = FakeClient(handler=routing_handler)
            Orchestrator(cfg, client=c2).run(txt)
            prepass = [
                c
                for c in c2.calls
                if "梗概员" in c["messages"][0]["content"]
                or "概览员" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(prepass), 0)

    def test_toggle_off(self):
        """关闭 book_understanding：不预扫，prompt 用「（无）」占位。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.book_understanding = False

            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            self.assertFalse(store.load_chapter(0).meta.get("source_digest"))
            self.assertFalse((store.load_analysis() or {}).get("book_synopsis"))
            prepass = [
                c
                for c in client.calls
                if "梗概员" in c["messages"][0]["content"]
                or "概览员" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(prepass), 0)

    def test_map_excludes_real_meta_chapters(self):
        """P0#1 验收（real data）：真实 state-book 章节 ch0/ch1 为元文本（<1000 字）、
        ch2/ch3 为叙事；_map_chapter_evidence 必须跳过元文本章、分析叙事章。

        用真实章源文 + fake LLM，不触发真实 API。
        """
        state_root = os.path.normpath(
            os.path.join(os.path.dirname(__file__), "..", "state")
        )
        # 真实 state-book fixture（gitignored，本地存在才跑）；原 _上 卷已更名/重建为 _All。
        cand = None
        if os.path.isdir(state_root):
            for d in os.listdir(state_root):
                if "ハーレム" in d and os.path.isfile(
                    os.path.join(state_root, d, "chapters", "ch0.json")
                ):
                    cand = d
                    break
        if cand is None:
            self.skipTest("需要本地 state/ 中ハーレム real fixture（gitignored）")
        base = os.path.join(state_root, cand, "chapters")
        loaded: dict = {}
        for i in (0, 1, 2, 3):
            with open(os.path.join(base, f"ch{i}.json"), encoding="utf-8") as f:
                loaded[i] = Chapter.from_dict(json.load(f))
            # 从干净状态验证排除逻辑：清空既有分析、预填 source_digest 跳过 digest。
            loaded[i].meta.pop("chapter_analysis", None)
            loaded[i].meta["source_digest"] = "prefilled"
        chapters = [{"index": i} for i in range(4)]
        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            store = RunStore(state_dir)
            orch = Orchestrator(
                _config(state_dir), client=FakeClient(handler=routing_handler)
            )
            UnderstandingService(orch._runtime)._map_chapter_evidence(loaded, chapters, store)
        # 元文本章（ch0/ch1）必须被排除
        self.assertIsNone(
            loaded[0].meta.get("chapter_analysis"), "ch0 元文本章不应被分析"
        )
        self.assertIsNone(
            loaded[1].meta.get("chapter_analysis"), "ch1 元文本章不应被分析"
        )
        # 叙事章（ch2/ch3）必须被分析
        self.assertIsNotNone(
            loaded[2].meta.get("chapter_analysis"), "ch2 叙事章应被分析"
        )
        self.assertIsNotNone(
            loaded[3].meta.get("chapter_analysis"), "ch3 叙事章应被分析"
        )


class TestReduceChapterEvidence(unittest.TestCase):
    """纯 Python 逐章证据归并：去重、first_chapter、风格偏差聚合、空证据不崩。"""

    def _chapter(self, ca: dict | None) -> Chapter:
        return Chapter(
            index=0,
            title="",
            source="",
            segments=[],
            meta={"chapter_analysis": ca} if ca is not None else {},
        )

    def test_dedup_and_first_chapter(self):
        """同名角色/术语合并：first_chapter 取最早出现章，note 取较长者，gender 非空优先。"""
        chapters = [
            {"index": 0},
            {"index": 1},
            {"index": 2},
        ]
        loaded = {
            0: self._chapter(
                {
                    "characters": [
                        {"source": "綾小路", "target": "绫小路", "gender": "男", "note": "主角"}
                    ],
                    "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
                    "style_note": "节奏快",
                }
            ),
            1: self._chapter(
                {
                    "characters": [
                        {"source": "綾小路", "target": "绫小路", "note": "主角，冷静"}  # 更长 note
                    ],
                    "style_note": "节奏快",  # 重复，应去重
                }
            ),
            2: self._chapter(
                {
                    "characters": [
                        {"source": "堀北", "target": "堀北", "gender": "女"}
                    ],
                    "style_note": "视角切换",
                }
            ),
        }
        book_scope = Orchestrator._reduce_chapter_evidence(loaded, chapters)
        chars = {c["source"]: c for c in book_scope["characters"]}
        self.assertEqual(set(chars), {"綾小路", "堀北"})
        # first_chapter 取最早出现章
        self.assertEqual(chars["綾小路"]["first_chapter"], 0)
        self.assertEqual(chars["堀北"]["first_chapter"], 2)
        # note 取较长者
        self.assertEqual(chars["綾小路"]["note"], "主角，冷静")
        # gender 非空优先（chapter 1 无 gender，保留 chapter 0 的 男）
        self.assertEqual(chars["綾小路"]["gender"], "男")
        # style_notes 去重
        self.assertEqual(book_scope["style_notes"], ["节奏快", "视角切换"])
        # terms 合并
        self.assertEqual({t["source"] for t in book_scope["terms"]}, {"魔法"})

    def test_empty_evidence_no_crash(self):
        """无任何 chapter_analysis / 空章：返回空结构，不崩。"""
        chapters = [{"index": 0}, {"index": 1}]
        loaded = {
            0: self._chapter(None),  # 无 chapter_analysis
            1: self._chapter({}),  # 空 dict
        }
        book_scope = Orchestrator._reduce_chapter_evidence(loaded, chapters)
        self.assertEqual(
            book_scope, {"characters": [], "terms": [], "style_notes": []}
        )

    def test_blank_source_and_note_skipped(self):
        """source 空白 / style_note 空串的条目被跳过。"""
        chapters = [{"index": 0}]
        loaded = {
            0: self._chapter(
                {
                    "characters": [{"source": "  ", "target": "x"}],
                    "terms": [{"source": "魔法", "target": "魔法"}],
                    "style_note": "   ",
                }
            )
        }
        book_scope = Orchestrator._reduce_chapter_evidence(loaded, chapters)
        self.assertEqual(book_scope["characters"], [])
        self.assertEqual([t["source"] for t in book_scope["terms"]], ["魔法"])
        self.assertEqual(book_scope["style_notes"], [])


class TestRunSteps(unittest.TestCase):
    def test_subset_only_assemble(self):
        """run_steps 步骤子集：仅回填时不应再产生翻译调用（幂等）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            orch.run_steps(txt, {"translate"})
            # 仅回填，不应再翻译
            client2 = FakeClient(handler=routing_handler)
            res = Orchestrator(cfg, client=client2).run_steps(txt, {"assemble"})
            self.assertTrue(res["output"].endswith(".epub"))
            self.assertTrue(os.path.isfile(res["output"]))
            translate_calls = [
                c for c in client2.calls if "文学翻译" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(translate_calls), 0)


class TestReviewReporting(unittest.TestCase):
    """只读全书 Agent Review：不改正文，但保存正式结果、事件与用量。"""

    def _handler(self):
        """审校每块报 index 0 漏译，其它流水线调用沿用通用 Fake 响应。"""

        def handler(messages, tier, json_mode):
            sys = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in sys:
                return _review_json(
                    user,
                    [
                        {
                            "index": 0,
                            "type": "missing",
                            "detail": "漏了一句",
                            "suggestion": "补上",
                        }
                    ],
                )
            return routing_handler(messages, tier, json_mode)

        return handler

    def _run(self, d):
        txt = os.path.join(d, "novel.txt")
        write_sample_txt(txt)
        cfg = _config(os.path.join(d, "state"))
        orch = Orchestrator(cfg, client=FakeClient(handler=self._handler()))
        orch.run(txt)
        return orch.run_review(txt)

    @staticmethod
    def _load_internal_issues(result):
        """读取只供逻辑断言使用的完整逐轮问题记录。"""
        return json.loads(
            Path(
                result["review_dir"],
                "rounds/final/unresolved_issues.json",
            ).read_text(encoding="utf-8")
        )

    def test_run_does_not_call_reviewer_even_for_only_chapter(self):
        """翻译主流程和 only_chapter 都不再隐式触发最终审校。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)

            store = Orchestrator(cfg, client=client).run(txt, only_chapter=0)
            Orchestrator(cfg, client=client).run(txt)

            review_calls = [
                call for call in client.calls if "译文审校" in call["messages"][0]["content"]
            ]
            self.assertEqual(review_calls, [])
            self.assertTrue(
                all("review_status" not in chapter for chapter in store.load_manifest()["chapters"])
            )

    def test_review_never_modifies_body_or_translation_state(self):
        """Review 只生成建议，不修改正文、manifest、术语库或报告。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = MeteredFakeClient(handler=self._handler())
            orch = Orchestrator(cfg, client=client)
            store = orch.run(txt)
            watched = [
                store.manifest_path,
                store.chapter_path(0),
                store.glossary_path,
                store.report_path,
            ]
            before = {
                path: Path(path).read_bytes() if os.path.exists(path) else None for path in watched
            }
            usage_before = Path(store.usage_path).read_bytes()
            events_before = Path(store.event_log_path).read_bytes()

            result = orch.run_review(txt)
            store = result["store"]
            chapter = store.load_chapter(0)
            self.assertTrue(result["review_issues"])
            self.assertEqual(chapter.meta.get("review_issues", []), [])
            self.assertEqual(
                before,
                {
                    path: Path(path).read_bytes() if os.path.exists(path) else None
                    for path in watched
                },
            )
            self.assertNotEqual(Path(store.usage_path).read_bytes(), usage_before)
            self.assertNotEqual(Path(store.event_log_path).read_bytes(), events_before)
            self.assertTrue(os.path.isfile(os.path.join(result["review_dir"], "result.json")))
            with open(
                os.path.join(result["review_dir"], "usage.json"),
                encoding="utf-8",
            ) as file:
                review_usage = json.load(file)
            self.assertGreater(review_usage["totals"]["calls"], 0)
            self.assertIn("Reviewer", review_usage["by_stage"])
            self.assertNotIn("Translator", review_usage["by_stage"])
            self.assertIn("Reviewer", (store.load_usage() or {})["by_stage"])
            self.assertGreater(
                client.usage_summary()["by_stage"]["Reviewer"]["calls"],
                0,
            )

    def test_review_saves_unified_result_and_round_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            result = self._run(d)
            with open(
                os.path.join(
                    result["review_dir"],
                    "rounds/final/initial_issues.json",
                ),
                encoding="utf-8",
            ) as file:
                initial = json.load(file)
            with open(
                os.path.join(result["review_dir"], "result.json"),
                encoding="utf-8",
            ) as file:
                saved = json.load(file)
            self.assertTrue(initial)
            self.assertTrue(saved["issues"])
            self.assertEqual(saved, result["review_result"])
            self.assertEqual(
                set(saved["issues"][0]),
                {"issue_key", "chapter", "index", "type", "detail", "suggestion"},
            )
            self.assertEqual(
                set(os.listdir(result["review_dir"])),
                {
                    "events.jsonl",
                    "result.json",
                    "rounds",
                    "usage.json",
                    "chunks",
                },
            )

    def test_review_only_run_steps_returns_formal_read_only_result(self):
        """内部 review-only 步骤与独立命令一致，并保持正文只读。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=MeteredFakeClient(handler=self._handler()))
            store = orch.run(txt)
            manifest_before = Path(store.manifest_path).read_bytes()
            chapter_before = Path(store.chapter_path(0)).read_bytes()

            result = orch.run_steps(txt, {"review"})

            self.assertEqual(Path(store.manifest_path).read_bytes(), manifest_before)
            self.assertEqual(Path(store.chapter_path(0)).read_bytes(), chapter_before)
            self.assertIsNone(result["output"])
            self.assertEqual(result["outputs"], [])
            self.assertTrue(result["review_issues"])
            self.assertTrue(os.path.isfile(os.path.join(result["review_dir"], "result.json")))

    def test_independent_review_does_not_create_report_implicitly(self):
        with tempfile.TemporaryDirectory() as d:
            result = self._run(d)
            self.assertFalse(os.path.exists(result["store"].report_path))

    def test_review_index_mapping(self):
        """整章多块审校时，块内 index 正确映射回章内段号。"""

        def handler(messages, tier, json_mode):
            if "译文审校" in messages[0]["content"]:
                return _review_json(
                    messages[-1]["content"],
                    [
                        {
                            "index": 0,
                            "type": "missing",
                            "detail": "x",
                            "suggestion": "补译",
                        }
                    ],
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 8  # 审校块预算=24 → 每段自成一块
            cfg.pipeline.review_agent_loop = False
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)
            result = orch.run_review(txt)
            idxs = sorted(
                i["index"]
                for i in result["review_issues"]
                if i.get("chapter") == 0 and i.get("type") == "missing"
            )
            segment_count = len(result["store"].load_chapter(0).text_segments)
            # 每块报 index 0 → 映射后应为各块首段的章内段号（0,1,2,...互不相同）
            self.assertEqual(idxs, list(range(segment_count)))

    def test_review_progress_advances_per_chunk_and_resets_for_blind_round(self):
        """Review 按块推进段落数；下一轮盲审和 clean 确认使用独立阶段。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 8  # 每章拆成多个顶层审校块
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 2
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            orch.run(txt)
            events: list[tuple[int, int, str]] = []

            orch.run_review(
                txt,
                progress=lambda done, total, label: events.append((done, total, label)),
            )

        first = [(done, total) for done, total, label in events if label == "全书审校 R1"]
        second = [(done, total) for done, total, label in events if label == "全书盲审 R2"]
        clean = [(done, total) for done, total, label in events if label == "干净确认"]
        self.assertGreater(len(first), 2)
        self.assertGreater(len(second), 2)
        for stage in (first, second):
            self.assertEqual(stage[0][0], 0)
            self.assertEqual(stage[-1][0], stage[-1][1])
            self.assertEqual([done for done, _ in stage], sorted(done for done, _ in stage))
            self.assertTrue(any(0 < done < total for done, total in stage))
        self.assertEqual(clean, [(1, 2), (2, 2)])

    def test_review_accepts_numeric_string_index(self):
        def handler(messages, tier, json_mode):
            if "译文审校" in messages[0]["content"]:
                return _review_json(
                    messages[-1]["content"],
                    [
                        {
                            "index": "0",
                            "type": "missing",
                            "detail": "x",
                            "suggestion": "补译",
                        }
                    ],
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review_agent_loop = False

            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)
            result = orch.run_review(txt)

            issues = result["review_issues"]
            self.assertTrue(issues)
            self.assertEqual(issues[0]["index"], 0)

    def test_review_rejects_invalid_index_instead_of_returning_zero(self):
        def handler(messages, tier, json_mode):
            if "译文审校" in messages[0]["content"]:
                return _review_json(
                    messages[-1]["content"],
                    [
                        {
                            "index": "unknown",
                            "type": "missing",
                            "detail": "x",
                            "suggestion": "补译",
                        }
                    ],
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_output_retries = 0
            cfg.segment.max_chars_per_batch = 100_000

            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            with self.assertRaisesRegex(ReviewOutputError, "invalid_issue_index"):
                orch.run_review(txt)

    def test_review_always_reruns_and_creates_a_new_review_directory(self):
        """每次执行都是一轮独立全书 Review。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            orch.run(txt)

            first = orch.run_review(txt)
            first_count = sum("译文审校" in call["messages"][0]["content"] for call in client.calls)
            manifest = orch.prepare(txt).load_manifest()
            self.assertTrue(all("review_status" not in chapter for chapter in manifest["chapters"]))

            second = orch.run_review(txt)
            second_count = sum(
                "译文审校" in call["messages"][0]["content"] for call in client.calls
            )
            self.assertEqual(second_count, first_count * 2)
            self.assertNotEqual(first["review_dir"], second["review_dir"])

    def test_review_rejects_incomplete_book(self):
        """独立最终审校要求全书所有章节均已翻译完成。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            store = orch.run(txt, only_chapter=0)

            with self.assertRaisesRegex(ValueError, "所有章节先完成翻译"):
                orch.run_review(txt)

            self.assertFalse(os.path.exists(store.reviews_dir))

    def test_review_without_state_rejects_pdf_before_conversion(self):
        """PDF 尚无翻译状态时不得调用转换服务或创建空状态目录。"""
        with tempfile.TemporaryDirectory() as d:
            pdf = os.path.join(d, "book.pdf")
            with open(pdf, "wb") as file:
                file.write(b"%PDF-1.4\n")
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)

            with (
                patch("trans_novel.pipeline.orchestrator.load_document") as loader,
                self.assertRaisesRegex(ValueError, "尚无翻译进度"),
            ):
                orch.run_review(pdf)

            loader.assert_not_called()
            self.assertEqual(client.calls, [])
            self.assertFalse(os.path.exists(cfg.state_dir))

    def test_review_without_state_does_not_initialize_text_book(self):
        """普通输入尚无状态时只允许本地定位，不得触发分析或初始化。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)

            with self.assertRaisesRegex(ValueError, "尚无翻译进度"):
                Orchestrator(cfg, client=client).run_review(txt)

            self.assertEqual(client.calls, [])
            self.assertFalse(os.path.exists(cfg.state_dir))

    def test_review_filters_glossary_per_chunk(self):
        """审校只注入本 chunk 源文命中的词条，不送全量术语表。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review_agent_loop = False
            store = Orchestrator(
                cfg,
                client=FakeClient(handler=routing_handler),
            ).run(txt)

            # 库里追加一条任何章节源文都不含的术语：全量注入时代它必然出现
            # 在每个审校请求里；按 chunk 裁剪后必须消失。
            from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

            g = GlossaryStore(store.glossary_path)
            g.upsert_term(
                GlossaryTerm(source="存在しない術語", target="不存在的术语", type="术语")
            )
            g.close()

            client = MeteredFakeClient(handler=routing_handler)
            Orchestrator(cfg, client=client).run_review(txt)

            review_calls = [
                call for call in client.calls if "译文审校" in call["messages"][0]["content"]
            ]
            self.assertTrue(review_calls)
            for call in review_calls:
                user = call["messages"][-1]["content"]
                self.assertNotIn("存在しない術語", user)
            # 命中样本源文的词条（堀北）仍应出现在至少一个请求中。
            self.assertTrue(
                any("堀北" in call["messages"][-1]["content"] for call in review_calls)
            )

    def test_reviewer_failure_keeps_body_and_writes_failed_review_result(self):
        """服务故障不污染正文，但必须记录失败结果、事件和用量。"""

        def handler(messages, tier, json_mode):
            if "译文审校" in messages[0]["content"]:
                raise RuntimeError("review service unavailable")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.segment.max_chars_per_batch = 100_000
            client = MeteredFakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            store = orch.run(txt)
            usage_before = Path(store.usage_path).read_bytes()
            events_before = Path(store.event_log_path).read_bytes()

            with self.assertRaisesRegex(RuntimeError, "review service unavailable"):
                orch.run_review(txt)

            review_calls = [
                call for call in client.calls if "译文审校" in call["messages"][0]["content"]
            ]
            # 只恢复模型输出协议错误；服务故障不得因拆分逻辑被成倍重试。
            self.assertEqual(len(review_calls), 1)
            self.assertTrue(
                all("review_status" not in chapter for chapter in store.load_manifest()["chapters"])
            )
            runs = sorted(os.listdir(store.reviews_dir))
            with open(
                os.path.join(store.reviews_dir, runs[-1], "result.json"),
                encoding="utf-8",
            ) as file:
                receipt = json.load(file)
            self.assertEqual(receipt["status"], "failed")
            self.assertEqual(receipt["termination"], "error")
            self.assertEqual(receipt["error"]["error_type"], "RuntimeError")
            with open(
                os.path.join(store.reviews_dir, runs[-1], "usage.json"),
                encoding="utf-8",
            ) as file:
                review_usage = json.load(file)
            self.assertEqual(review_usage["totals"]["calls"], 1)
            self.assertEqual(review_usage["totals"]["total_tokens"], 8)
            self.assertEqual(review_usage["by_stage"]["Reviewer"]["calls"], 1)
            self.assertNotEqual(Path(store.usage_path).read_bytes(), usage_before)
            self.assertNotEqual(Path(store.event_log_path).read_bytes(), events_before)
            self.assertEqual((store.load_usage() or {})["by_stage"]["Reviewer"]["calls"], 1)
            self.assertEqual(client.usage_summary()["by_stage"]["Reviewer"]["calls"], 1)

    def test_run_steps_records_review_usage_on_success_and_failure(self):
        """组合流水线按阶段持久化 Review 之前及 Review 自身的用量。"""
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as d:
                txt = os.path.join(d, "novel.txt")
                write_sample_txt(txt)
                cfg = _config(os.path.join(d, "state"))
                cfg.pipeline.review_agent_loop = False
                base_store = Orchestrator(
                    cfg,
                    client=FakeClient(handler=routing_handler),
                ).run(txt)

                def handler(messages, tier, json_mode):
                    if "译文审校" in messages[0]["content"]:
                        if fail:
                            raise RuntimeError("review failed")
                        return _review_json(messages[-1]["content"], [])
                    return routing_handler(messages, tier, json_mode)

                client = MeteredFakeClient(handler=handler)
                orch = Orchestrator(cfg, client=client)
                client.usage.record(
                    "cheap",
                    UsageSample(
                        prompt_tokens=11,
                        completion_tokens=7,
                        total_tokens=18,
                        cache_miss_tokens=11,
                    ),
                    "PreReview",
                )

                if fail:
                    with self.assertRaisesRegex(RuntimeError, "review failed"):
                        orch.run_steps(txt, {"review", "report"})
                else:
                    result = orch.run_steps(txt, {"review", "report"})
                    self.assertIsNotNone(result["report"])

                usage = base_store.load_usage()
                self.assertIsNotNone(usage)
                assert usage is not None
                self.assertEqual(usage["by_stage"]["PreReview"]["calls"], 1)
                self.assertIn("Reviewer", usage["by_stage"])
                usage_events = [
                    json.loads(line)
                    for line in Path(base_store.event_log_path)
                    .read_text(encoding="utf-8")
                    .splitlines()
                    if json.loads(line).get("event") == "usage_summary"
                ]
                self.assertTrue(usage_events)
                self.assertIn("Reviewer", json.dumps(usage_events, ensure_ascii=False))

    def test_non_review_run_does_not_report_a_new_review_directory(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            orch.run(txt)

            reviewed = orch.run_review(txt)
            reported = orch.run_steps(txt, {"report"})

            self.assertIsNotNone(reviewed["review_dir"])
            self.assertIsNone(reported["review_dir"])
            self.assertEqual(
                reported["report"]["review"]["review_id"],
                reviewed["review_result"]["review_id"],
            )

    def test_conflict_arbitration_changes_final_review_suggestions(self):
        """终局仲裁会改写落选建议，同时保留完整逐轮记录。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review_fix_loop = False
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            orch.run(txt)
            progress_events: list[tuple[int, int, str]] = []

            def fake_review(text_segs, terms, *, chapter_index, **kwargs):
                proposed = "绫小路" if chapter_index == 0 else "绫小路君"
                return [
                    {
                        "index": 0,
                        "_chunk_id": f"ch{chapter_index}-chunk",
                        "type": "terminology",
                        "detail": "译名不统一",
                        "suggestion": f"统一为{proposed}",
                        "consistency": {
                            "kind": "term",
                            "subject_source": "綾小路",
                            "proposed_value": proposed,
                        },
                    }
                ]

            def fake_arbitrate(arbiter, conflict):
                issue_ids = [issue["issue_id"] for issue in conflict["issues"]]
                return {
                    "conflict_id": conflict["conflict_id"],
                    "consistency_key": conflict["consistency_key"],
                    "issue_ids": issue_ids,
                    "status": "suggested",
                    "recommended_value": "绫小路",
                    "reason": "沿用首次译名。",
                    "supported_issue_ids": [issue_ids[0]],
                    "rejected_issue_ids": [issue_ids[1]],
                    "evidence_refs": [],
                }

            with (
                patch.object(orch._review, "review_chapter", side_effect=fake_review),
                patch(
                    "trans_novel.pipeline.orchestrator.ReviewConflictArbiter.arbitrate",
                    new=fake_arbitrate,
                ),
            ):
                result = orch.run_review(
                    txt,
                    progress=lambda done, total, label: progress_events.append(
                        (done, total, label)
                    ),
                )

            with open(
                os.path.join(
                    result["review_dir"],
                    "rounds/final/pre_arbitration_issues.json",
                ),
                encoding="utf-8",
            ) as file:
                before = json.load(file)
            final = result["review_result"]["issues"]
            internal_final = self._load_internal_issues(result)
            with open(
                os.path.join(
                    result["review_dir"],
                    "rounds/final/arbitration_superseded_issues.json",
                ),
                encoding="utf-8",
            ) as file:
                superseded = json.load(file)

            self.assertEqual(len(before), 2)
            self.assertEqual(len(final), 2)
            self.assertEqual(len(superseded), 1)
            self.assertEqual(
                {issue["consistency"]["proposed_value"] for issue in internal_final},
                {"绫小路"},
            )
            self.assertEqual(result["review_issues"], final)
            self.assertEqual(
                [(done, total) for done, total, label in progress_events if label == "冲突仲裁 R1"],
                [(0, 1), (1, 1)],
            )

    def test_shadow_fix_is_blindly_rereviewed_with_translation_context(self):
        """临时修订进入下一轮 Reviewer，且不修改任何正式状态文件。"""
        review_users: list[str] = []
        fix_users: list[str] = []

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                review_users.append(user)
                issues = (
                    [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "语义不完整",
                            "suggestion": "补全原文信息",
                        },
                        {
                            "index": 1,
                            "type": "terminology",
                            "detail": "人物译名不统一",
                            "suggestion": "沿用术语表译名",
                        },
                    ]
                    if len(review_users) == 1
                    else []
                )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                fix_users.append(user)
                return _fix_json(user, "影子修订译文。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            client = MeteredFakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            store = orch.run(txt)
            manifest_before = Path(store.manifest_path).read_bytes()
            chapter_before = Path(store.chapter_path(0)).read_bytes()

            progress_events: list[tuple[int, int, str]] = []
            result = orch.run_review(
                txt,
                progress=lambda done, total, label: progress_events.append((done, total, label)),
            )

            summary = result["review_result"]["summary"]
            patches = json.loads(
                Path(result["review_dir"], "rounds/final/patch-history.json").read_text(
                    encoding="utf-8"
                )
            )
            not_rereported = json.loads(
                Path(
                    result["review_dir"],
                    "rounds/final/not_rereported_patches.json",
                ).read_text(encoding="utf-8")
            )
            fixer_trace_exists = Path(
                result["review_dir"],
                "rounds/001/fixers/ch0-text1.json",
            ).is_file()
            manifest_after = Path(store.manifest_path).read_bytes()
            chapter_after = Path(store.chapter_path(0)).read_bytes()

        self.assertEqual(manifest_after, manifest_before)
        self.assertEqual(chapter_after, chapter_before)
        self.assertEqual(len(fix_users), 1)
        self.assertIn("语义不完整", fix_users[0])
        self.assertIn("人物译名不统一", fix_users[0])
        self.assertIn("风格指南：克制", fix_users[0])
        self.assertIn("全书概览", fix_users[0])
        self.assertIn("本章梗概", fix_users[0])
        self.assertTrue(
            any("影子修订译文。" in user for user in review_users[2:]),
            "第二轮基础 Reviewer 必须直接读取影子译文",
        )
        self.assertEqual(result["review_issues"], [])
        self.assertEqual(result["review_result"]["termination"], "clean_confirmed")
        self.assertEqual(summary["review_round_count"], 3)
        self.assertEqual(summary["fix_round_count"], 1)
        self.assertEqual(summary["not_rereported_patch_count"], 1)
        self.assertEqual(len(patches), 1)
        self.assertEqual(len(patches[0]["issue_ids"]), 2)
        self.assertEqual(patches[0]["status"], "not_rereported")
        self.assertEqual(patches[0]["not_rereported_in_round"], 2)
        self.assertEqual(not_rereported, patches)
        self.assertFalse(Path(result["review_dir"], "verified_patches.json").exists())
        self.assertEqual(
            result["review_changes"],
            [
                {
                    "chapter": 0,
                    "index": 1,
                    "suggested_target": "影子修订译文。",
                    "issue_keys": patches[0]["issue_keys"],
                    "review_result": "not_rereported",
                }
            ],
        )
        self.assertTrue(fixer_trace_exists)
        self.assertEqual(
            [(done, total) for done, total, label in progress_events if label == "影子修订 R1"],
            [(0, 1), (1, 1)],
        )
        self.assertIn("全书盲审 R2", [label for _, _, label in progress_events])

    def test_clean_first_pass_requires_an_independent_confirmation(self):
        review_calls = 0
        fix_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls, fix_calls
            system = messages[0]["content"]
            if "译文审校" in system:
                review_calls += 1
                return _review_json(messages[-1]["content"], [])
            if "谨慎修订编辑" in system:
                fix_calls += 1
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]

        self.assertEqual(review_calls, 4)  # 两章 × 两轮全书盲审
        self.assertEqual(fix_calls, 0)
        self.assertEqual(summary["review_round_count"], 2)
        self.assertEqual(summary["clean_streak"], 2)
        self.assertEqual(result["review_result"]["termination"], "clean_confirmed")

    def test_last_allowed_fix_still_gets_two_clean_review_passes(self):
        """最后一轮 Fix 后仍须保留两次完整盲审的执行容量。"""
        review_calls = 0
        fix_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls, fix_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                issues = (
                    [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": f"第 {call // 2 + 1} 轮仍需调整",
                            "suggestion": "继续改写",
                        }
                    ]
                    if call in {0, 2}
                    else []
                )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                fix_calls += 1
                return _fix_json(user, f"影子版本 {fix_calls}。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]

        self.assertEqual(review_calls, 8)  # 两章 × 四轮全书 Review
        self.assertEqual(fix_calls, 2)
        self.assertEqual(summary["review_round_count"], 4)
        self.assertEqual(summary["fix_round_count"], 2)
        self.assertEqual(summary["clean_streak"], 2)
        self.assertEqual(result["review_result"]["termination"], "clean_confirmed")

    def test_clean_pass_before_a_fix_does_not_consume_post_fix_confirmation(self):
        """Fix 前的 clean 不能挤掉补丁后的两次独立确认。"""
        review_calls = 0
        fix_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls, fix_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                issues = (
                    [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "第二轮才发现的问题",
                            "suggestion": "修订该段",
                        }
                    ]
                    if call == 2
                    else []
                )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                fix_calls += 1
                return _fix_json(user, "迟发现问题的影子修订。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 1
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]

        self.assertEqual(review_calls, 8)  # clean → issue/fix → clean → clean
        self.assertEqual(fix_calls, 1)
        self.assertEqual(summary["review_round_count"], 4)
        self.assertEqual(summary["clean_streak"], 2)
        self.assertEqual(result["review_result"]["termination"], "clean_confirmed")

    def test_failed_fixer_issue_survives_when_other_patch_passes_review(self):
        """部分 Fixer 失败的问题不能因下一轮漏报而被当成 clean。"""
        review_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                issues = (
                    [
                        {
                            "index": 0,
                            "type": "mistranslation",
                            "detail": "第一段需修订",
                            "suggestion": "修订第一段",
                        },
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "第二段需修订",
                            "suggestion": "修订第二段",
                        },
                    ]
                    if call == 0
                    else []
                )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                if "ch0:text0:" in user:
                    return _fix_json(user, "第一段影子修订。")
                return ""
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]
            patches = json.loads(
                Path(result["review_dir"], "rounds/final/patch-history.json").read_text(
                    encoding="utf-8"
                )
            )
            failures = json.loads(
                Path(result["review_dir"], "rounds/final/fix_failures.json").read_text(
                    encoding="utf-8"
                )
            )
            internal_issues = self._load_internal_issues(result)

        self.assertEqual(result["review_result"]["termination"], "unresolved_fixes")
        self.assertEqual(summary["blocked_issue_count"], 1)
        self.assertEqual(summary["issue_count"], 1)
        self.assertEqual(len(result["review_issues"]), 1)
        self.assertEqual(result["review_issues"][0]["index"], 1)
        self.assertEqual(internal_issues[0]["fix_failure"]["reason"], "malformed_json")
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0]["status"], "not_rereported")
        self.assertEqual(len(failures), 1)

    def test_blocked_issue_survives_different_patch_on_same_segment(self):
        """同段的新补丁不能顺带清除未被其覆盖的历史 Fix 失败问题。"""
        review_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                if call == 0:
                    issues = [
                        {
                            "index": 0,
                            "type": "mistranslation",
                            "detail": "用于推动循环的第一段问题",
                            "suggestion": "先修订第一段",
                        },
                        {
                            "index": 1,
                            "type": "terminology",
                            "detail": "旧术语问题",
                            "suggestion": "沿用既有译名",
                        },
                    ]
                elif call == 2:
                    issues = [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "同段后来发现的新误译问题",
                            "suggestion": "补全该段语义",
                        }
                    ]
                else:
                    issues = []
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                if "旧术语问题" in user:
                    return ""
                if "用于推动循环的第一段问题" in user:
                    return _fix_json(user, "第一段影子修订。")
                if "同段后来发现的新误译问题" in user:
                    return _fix_json(user, "第二段针对新误译的影子修订。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.segment.max_chars_per_batch = 100_000
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]
            internal_issues = self._load_internal_issues(result)

        self.assertEqual(review_calls, 6)  # 三轮全书 Review，每轮两章
        self.assertEqual(result["review_result"]["termination"], "unresolved_fixes")
        self.assertEqual(summary["blocked_issue_count"], 1)
        self.assertEqual(len(result["review_issues"]), 1)
        issue = result["review_issues"][0]
        self.assertEqual((issue["chapter"], issue["index"]), (0, 1))
        self.assertEqual(issue["type"], "terminology")
        self.assertEqual(issue["detail"], "旧术语问题")
        internal_issue = next(
            item for item in internal_issues if item["issue_key"] == issue["issue_key"]
        )
        self.assertEqual(internal_issue["fix_failure"]["reason"], "malformed_json")

    def test_same_segment_same_type_fix_failures_remain_distinct(self):
        """同段同类型的两个独立问题不能在 blocked 状态中互相覆盖。"""
        review_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls
            system = messages[0]["content"]
            if "译文审校" in system:
                review_calls += 1
                issues = (
                    [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "人物动作漏译",
                            "suggestion": "补回人物动作",
                        },
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "时间关系误译",
                            "suggestion": "修正时间关系",
                        },
                    ]
                    if review_calls == 1
                    else []
                )
                return _review_json(messages[-1]["content"], issues)
            if "谨慎修订编辑" in system:
                return ""
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.segment.max_chars_per_batch = 100_000
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]
            internal_issues = self._load_internal_issues(result)

        self.assertEqual(result["review_result"]["termination"], "no_progress")
        self.assertEqual(summary["blocked_issue_count"], 2)
        self.assertEqual(
            {issue["detail"] for issue in result["review_issues"]},
            {"人物动作漏译", "时间关系误译"},
        )
        self.assertTrue(
            all(issue["fix_failure"]["reason"] == "malformed_json" for issue in internal_issues)
        )

    def test_rereported_blocked_issue_is_deduplicated_across_rounds(self):
        """同一逻辑问题重报时只保留最新证据，并继承先前 Fix 失败信息。"""
        review_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal review_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                issues = []
                if call == 0:
                    issues.append(
                        {
                            "index": 0,
                            "type": "mistranslation",
                            "detail": "用于进入下一轮的问题",
                            "suggestion": "先修订第一段",
                        }
                    )
                if call in {0, 2}:
                    issues.append(
                        {
                            "index": 1,
                            "type": "terminology",
                            "detail": "跨轮重复的术语问题",
                            "suggestion": "统一使用既有译名",
                        }
                    )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                if "跨轮重复的术语问题" in user:
                    return ""
                if "用于进入下一轮的问题" in user:
                    return _fix_json(user, "用于进入下一轮的影子修订。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.segment.max_chars_per_batch = 100_000
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 1
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            result = orch.run_review(txt)
            internal_issues = self._load_internal_issues(result)

        repeated = [
            issue
            for issue in internal_issues
            if (
                issue.get("chapter"),
                issue.get("index"),
                issue.get("type"),
                issue.get("detail"),
            )
            == (0, 1, "terminology", "跨轮重复的术语问题")
        ]
        self.assertEqual(result["review_result"]["termination"], "max_rounds")
        self.assertEqual(len(repeated), 1)
        self.assertEqual(repeated[0]["review_round"], 2)
        self.assertEqual(repeated[0]["fix_failure"]["reason"], "malformed_json")
        self.assertEqual(repeated[0]["fix_failure"]["review_round"], 1)

    def test_rejected_cycle_patch_does_not_clear_prior_blocked_issue(self):
        """候选 overlay 被判定为循环时，适用补丁也不能解除历史 blocked。"""
        review_calls = 0
        original_targets: dict[int, str] = {}

        def handler(messages, tier, json_mode):
            nonlocal review_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                call = review_calls
                review_calls += 1
                if call == 0:
                    issues = [
                        {
                            "index": 0,
                            "type": "terminology",
                            "detail": "循环前已阻塞的术语问题",
                            "suggestion": "使用既有译名",
                        },
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "先生成版本 B",
                            "suggestion": "改写第二段",
                        },
                    ]
                elif call == 2:
                    issues = [
                        {
                            "index": 0,
                            "type": "mistranslation",
                            "detail": "同段新发现的问题",
                            "suggestion": "保持第一段原译",
                        },
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "把第二段恢复原译",
                            "suggestion": "恢复第二段",
                        },
                    ]
                else:
                    issues = []
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                if "循环前已阻塞的术语问题" in user:
                    return ""
                if "先生成版本 B" in user:
                    return _fix_json(user, "影子版本 B。")
                if "同段新发现的问题" in user:
                    return _fix_json(user, original_targets[0])
                if "把第二段恢复原译" in user:
                    return _fix_json(user, original_targets[1])
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.segment.max_chars_per_batch = 100_000
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            store = orch.run(txt)
            chapter = store.load_chapter(0)
            original_targets = {
                0: chapter.text_segments[0].target or "",
                1: chapter.text_segments[1].target or "",
            }

            result = orch.run_review(txt)
            internal_issues = self._load_internal_issues(result)

        self.assertEqual(result["review_result"]["termination"], "cycle_detected")
        blocked = [
            issue for issue in internal_issues if issue.get("detail") == "循环前已阻塞的术语问题"
        ]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["fix_failure"]["reason"], "malformed_json")

    def test_final_summary_includes_blocked_conflicts_and_fallbacks(self):
        """最终汇总必须从全部 unresolved 重建，不能只读取最后一轮 clean 结果。"""

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "谨慎修订编辑" in system:
                return _fix_json(user, "用于进入盲审轮的影子修订。")
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = True
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_clean_confirmations = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)

            def fake_review(
                text_segs,
                terms,
                *,
                chapter_index,
                review_round,
                **kwargs,
            ):
                if review_round != 1:
                    return []
                if chapter_index == 0:
                    return [
                        {
                            "index": 0,
                            "_chunk_id": "conflict-a",
                            "type": "terminology",
                            "detail": "第一种译名",
                            "suggestion": "统一为绫小路",
                            "consistency": {
                                "kind": "term",
                                "subject_source": "綾小路",
                                "proposed_value": "绫小路",
                            },
                        },
                        {
                            "index": 1,
                            "_chunk_id": "fallback-a",
                            "type": "mistranslation",
                            "detail": "Agent 未完成核验",
                            "suggestion": "人工复核",
                            "agent_fallback": True,
                            "fallback_reason": "max_rounds",
                        },
                        {
                            "index": 2,
                            "_chunk_id": "fixable-a",
                            "type": "mistranslation",
                            "detail": "用于进入下一轮的可修问题",
                            "suggestion": "修订该段",
                        },
                    ]
                return [
                    {
                        "index": 0,
                        "_chunk_id": "conflict-b",
                        "type": "terminology",
                        "detail": "第二种译名",
                        "suggestion": "统一为绫小路君",
                        "consistency": {
                            "kind": "term",
                            "subject_source": "綾小路",
                            "proposed_value": "绫小路君",
                        },
                    }
                ]

            with patch.object(orch._review, "review_chapter", side_effect=fake_review):
                result = orch.run_review(txt)

            review_dir = Path(result["review_dir"])
            result_json = json.loads((review_dir / "result.json").read_text(encoding="utf-8"))
            summary = result_json["summary"]
            conflicts = json.loads(
                (review_dir / "rounds/final/conflicts.json").read_text(encoding="utf-8")
            )
            residual = json.loads(
                (review_dir / "rounds/final/residual_conflicts.json").read_text(encoding="utf-8")
            )
            internal_issues = self._load_internal_issues(result)

        self.assertEqual(result_json["termination"], "unresolved_fixes")
        self.assertEqual(summary["issue_count"], 3)
        self.assertEqual(summary["blocked_issue_count"], 3)
        self.assertEqual(summary["conflict_count"], 1)
        self.assertEqual(summary["unresolved_conflict_count"], 1)
        self.assertEqual(summary["fallback_agent_count"], 1)
        self.assertEqual(result_json["summary"], summary)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(len(residual), 1)
        unresolved_ids = {issue["issue_id"] for issue in internal_issues}
        conflict_ids = set(conflicts[0]["issue_ids"])
        residual_ids = set(residual[0]["issue_ids"])
        self.assertEqual(conflict_ids, residual_ids)
        self.assertTrue(conflict_ids <= unresolved_ids)

    def test_shadow_loop_detects_a_b_a_oscillation(self):
        review_calls = 0
        fix_calls = 0
        original_target = ""

        def handler(messages, tier, json_mode):
            nonlocal review_calls, fix_calls
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                current = review_calls
                review_calls += 1
                issues = (
                    [
                        {
                            "index": 1,
                            "type": "mistranslation",
                            "detail": "仍需调整",
                            "suggestion": "改写",
                        }
                    ]
                    if current % 2 == 0
                    else []
                )
                return _review_json(user, issues)
            if "谨慎修订编辑" in system:
                replacement = "影子版本 B。" if fix_calls == 0 else original_target
                fix_calls += 1
                return _fix_json(user, replacement)
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            cfg.pipeline.review_agent_loop = False
            cfg.pipeline.review_conflict_arbitration = False
            cfg.pipeline.review_fix_loop = True
            cfg.pipeline.review_fix_max_rounds = 2
            cfg.pipeline.review_concurrency = 1
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            store = orch.run(txt)
            original_target = store.load_chapter(0).text_segments[1].target or ""

            result = orch.run_review(txt)
            summary = result["review_result"]["summary"]

        self.assertEqual(review_calls, 4)  # 两章 × 两轮，未进入第三轮
        self.assertEqual(fix_calls, 2)
        self.assertEqual(summary["review_round_count"], 2)
        self.assertEqual(result["review_result"]["termination"], "cycle_detected")


class TestStyleAnalysis(unittest.TestCase):
    def _long_doc(self, d):
        from trans_novel.ingest.segmenter import load_document

        txt = os.path.join(d, "long.txt")
        chapters = []
        for i in range(3):
            # 段落勿以「第N章」开头，避免被 TXT reader 的章标题启发式误判
            body = "\n\n".join(f"章{i}の段落{j}です。" + "あ" * 60 for j in range(8))
            chapters.append(f"# 第{i}章\n\n{body}")
        with open(txt, "w", encoding="utf-8") as f:
            f.write("\n\n".join(chapters))
        return load_document(txt, "ja", "zh")

    def test_sample_text_multipoint(self):
        """labeled=True 多点采样带三个标注；labeled=False 为纯源文单段。"""
        with tempfile.TemporaryDirectory() as d:
            doc = self._long_doc(d)
            labeled = Orchestrator._sample_text(doc)
            for tag in ("【开头样章】", "【中部样章】", "【结尾样章】"):
                self.assertIn(tag, labeled)
            plain = Orchestrator._sample_text(doc, labeled=False)
            self.assertNotIn("样章】", plain)
            self.assertIn("章0の段落0です", plain)

    def test_sample_text_short_book_dedup(self):
        """单章书：三个采样点重合，只取一次、不重复。"""
        with tempfile.TemporaryDirectory() as d:
            from trans_novel.ingest.segmenter import load_document

            txt = os.path.join(d, "short.txt")
            with open(txt, "w", encoding="utf-8") as f:
                f.write("# 唯一章\n\n" + "长段落。" + "あ" * 300)
            doc = load_document(txt, "ja", "zh")
            sample = Orchestrator._sample_text(doc)
            self.assertEqual(sample.count("【开头样章】"), 1)
            self.assertNotIn("【中部样章】", sample)
            self.assertNotIn("【结尾样章】", sample)

    def test_sample_text_prefers_source_annotated(self):
        """F2：样章优先用 source_annotated（内联标注），回退原始 source。"""
        with tempfile.TemporaryDirectory() as d:
            doc = self._long_doc(d)
            # 给首章首段注入内联标注，其余保持 None
            first_seg = doc.chapters[0].text_segments[0]
            first_seg.source_annotated = '<X-NER type="PERSON">章0の段落0</X-NER>です。' + "あ" * 60
            sample = Orchestrator._sample_text(doc)
            self.assertIn('<X-NER type="PERSON">章0の段落0</X-NER>', sample)
            # 未修正段仍是原始 source（无标签）
            self.assertIn("章0の段落1です", sample)
            self.assertNotIn("<X-NER", "章0の段落1です")

    def test_sample_text_unlabeled_uses_pure_source(self):
        """P2-1：labeled=False（语言检测）必须用纯 source，禁止混入标注标签。"""
        with tempfile.TemporaryDirectory() as d:
            doc = self._long_doc(d)
            first_seg = doc.chapters[0].text_segments[0]
            # 注入内联标注，验证 labeled=False 不泄漏。
            first_seg.source_annotated = '<X-NER type="PERSON:FEMALE">章0の段落0</X-NER>です。' + "あ" * 60
            plain = Orchestrator._sample_text(doc, labeled=False)
            self.assertNotIn("<X-NER", plain)
            self.assertNotIn("<PERSON", plain)
            # 输出等于纯 source 拼接（无标签）。
            self.assertIn("章0の段落0です。", plain)
            self.assertIn("章0の段落1です", plain)

    def test_sample_text_labeled_prefers_annotated(self):
        """P2-1：labeled=True 仍优先 source_annotated（含标注标签）。"""
        with tempfile.TemporaryDirectory() as d:
            doc = self._long_doc(d)
            first_seg = doc.chapters[0].text_segments[0]
            first_seg.source_annotated = '<X-NER type="PERSON:FEMALE">章0の段落0</X-NER>です。' + "あ" * 60
            sample = Orchestrator._sample_text(doc, labeled=True)
            self.assertIn('<X-NER type="PERSON:FEMALE">章0の段落0</X-NER>', sample)

    def test_style_brief_new_fields(self):
        """style_brief 渲染新风格维度；旧 analysis（缺新字段）不报错不输出。"""
        from trans_novel.agents.analyzer import Analyzer
        from trans_novel.llm.providers.fake import FakeClient as FC

        cfg = _config("state")
        ana = Analyzer(FC(), cfg)
        brief = ana.style_brief(
            {
                "genre": "校园",
                "pacing": "短句为主",
                "register": "口语",
                "dialogue_style": "语气词丰富",
                "narration": "第一人称",
            }
        )
        self.assertIn("句式节奏：短句为主", brief)
        self.assertIn("语域：口语", brief)
        self.assertIn("对话风格：语气词丰富", brief)
        self.assertIn("叙事：第一人称", brief)
        # 旧格式：只有老字段
        old = ana.style_brief({"genre": "校园", "tone": "冷峻"})
        self.assertIn("体裁：校园", old)
        self.assertNotIn("句式节奏", old)

    def test_style_brief_content_rating(self):
        """style_brief 在 genre 块后注入内容分级；缺字段时不产生空行。"""
        from trans_novel.agents.analyzer import Analyzer
        from trans_novel.llm.providers.fake import FakeClient as FC

        cfg = _config("state")
        ana = Analyzer(FC(), cfg)
        # 含 content_rating：应紧随体裁行，位于既有风格字段之前
        brief = ana.style_brief(
            {"genre": "校园", "content_rating": "R-18（性描写）", "tone": "轻快"}
        )
        self.assertIn("內容分級：R-18（性描写）", brief)
        self.assertLess(
            brief.index("体裁：校园"), brief.index("內容分級：R-18（性描写）")
        )
        self.assertLess(
            brief.index("內容分級：R-18（性描写）"), brief.index("语气文体：轻快")
        )
        # 缺 content_rating：不出现分级行，也不产生残留的空行
        absent = ana.style_brief({"genre": "校园"})
        self.assertNotIn("內容分級", absent)
        self.assertNotIn("\n\n\n", absent)

    def test_translate_titles_injects_style_and_adjacent_digests(self):
        """标题翻译按标题所属章注入风格及 N-1/N/N+1 源文梗概。"""
        with tempfile.TemporaryDirectory() as directory:
            txt = os.path.join(directory, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(directory, "state"))
            store = Orchestrator(cfg, client=FakeClient(handler=routing_handler)).prepare(txt)
            store.save_analysis({"genre": "校园", "content_rating": "R-18"})
            for index, digest in enumerate(("第零章梗概", "第一章梗概")):
                chapter = store.load_chapter(index)
                chapter.meta["source_digest"] = digest
                store.save_chapter(chapter)

            title_users: list[str] = []

            def title_handler(messages, tier, json_mode):
                if "标题翻译" in messages[0]["content"]:
                    title_users.append(messages[-1]["content"])
                    return json.dumps({"titles": ["标题零", "标题一"]}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            glossary = GlossaryStore(store.glossary_path)
            try:
                UnderstandingService(
                    Orchestrator(cfg, client=FakeClient(handler=title_handler))._runtime
                )._translate_titles(store, glossary)
            finally:
                glossary.close()

            self.assertEqual(len(title_users), 1)
            user = title_users[0]
            self.assertIn("內容分級：R-18", user)
            self.assertIn("[0] 第0章：第零章梗概\n第1章：第一章梗概", user)
            self.assertIn("[1] 第0章：第零章梗概\n第1章：第一章梗概", user)


class TestGlossaryScope(unittest.TestCase):
    def _run_with_terms(self, d, scope):
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        txt = os.path.join(d, "novel.txt")
        write_sample_txt(txt)
        cfg = _config(os.path.join(d, "state"))
        cfg.pipeline.glossary_scope = scope

        orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
        store = orch.prepare(txt)
        g = GlossaryStore(store.glossary_path)
        # ①正文外人物 ②无关术语（source/alias 均不在正文）③alias 在正文出现
        g.upsert_term(GlossaryTerm(source="外部人物X", target="外部译名", type="人物"))
        g.upsert_term(GlossaryTerm(source="無関係用語", target="无关术语", type="术语"))
        g.upsert_term(
            GlossaryTerm(source="ホリキタ", target="堀北译名", aliases=["堀北"], type="术语")
        )
        g.close()

        client = FakeClient(handler=routing_handler)
        Orchestrator(cfg, client=client).run(txt)
        return [
            "\n".join(m["content"] for m in c["messages"])
            for c in client.calls
            if "文学翻译" in c["messages"][0]["content"]
        ]

    def test_chapter_scope_prunes(self):
        """chapter：正文外条目剔除，alias 命中的条目保留。"""
        with tempfile.TemporaryDirectory() as d:
            translate_prompts = self._run_with_terms(d, "chapter")
            self.assertTrue(translate_prompts)
            for p in translate_prompts:
                self.assertNotIn("外部人物X", p)  # 本章未出现：剔除
                self.assertNotIn("無関係用語", p)  # 本章未出现：剔除
                self.assertIn("ホリキタ", p)  # 别名「堀北」在正文：保留

    def test_full_scope_keeps_all(self):
        with tempfile.TemporaryDirectory() as d:
            translate_prompts = self._run_with_terms(d, "full")
            self.assertTrue(translate_prompts)
            for p in translate_prompts:
                self.assertIn("外部人物X", p)
                self.assertIn("無関係用語", p)
                self.assertIn("ホリキタ", p)

    def test_batch_glossary_refreshes_following_prompts(self):
        """批次翻译后实时抽取术语，后续批次 prompt 立即带上新称谓。"""

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "文学翻译" in system:
                n = len(re.findall(r"^\[(\d+)\]", user, re.MULTILINE))
                return json.dumps(
                    {"translations": ["小夏帆" for _ in range(n)]}, ensure_ascii=False
                )
            if (
                "术语" in system
                and "抽取器" in system
                and "夏帆ちゃん" in user
                and "小夏帆" in user
            ):
                return json.dumps(
                    {
                        "terms": [
                            {
                                "source": "夏帆ちゃん",
                                "target": "小夏帆",
                                "type": "称谓",
                                "aliases": ["夏帆"],
                                "note": "亲昵称呼",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            with open(txt, "w", encoding="utf-8") as f:
                f.write(
                    "# 第一章\n\n「夏帆ちゃん」と母親が言った。\n\n夏帆ちゃんは窓の外を見た。\n"
                )
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review = False
            cfg.pipeline.consistency_qa = False
            cfg.pipeline.book_understanding = False
            cfg.segment.max_chars_per_batch = 10

            client = FakeClient(handler=handler)
            Orchestrator(cfg, client=client).run(txt)

            translate_prompts = [
                "\n".join(m["content"] for m in c["messages"])
                for c in client.calls
                if "文学翻译" in c["messages"][0]["content"]
            ]
            self.assertGreaterEqual(len(translate_prompts), 3)
            self.assertIn("夏帆ちゃん → 小夏帆", translate_prompts[-1])

    def test_resume_recovers_batch_glossary_checkpoints_from_events(self):
        """旧状态续跑时复用抽取事件，不为已完成批次重复调用模型。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.review = False
            cfg.pipeline.consistency_qa = False
            cfg.pipeline.book_understanding = False
            cfg.segment.max_chars_per_batch = 8

            store = Orchestrator(cfg, client=FakeClient(handler=routing_handler)).run(
                txt, only_chapter=0
            )
            checkpoints = store.completed_batch_glossary_keys(0)
            self.assertGreater(len(checkpoints), 1)

            # 章已完成但状态被恢复为 pending：续跑应从事件日志识别已抽取批次。
            store.set_chapter_status(0, STATUS_PENDING)

            labels: list[str] = []
            glossary_labels: list[str] = []

            def handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "术语" in system and "抽取器" in system:
                    glossary_labels.append(labels[-1])
                return routing_handler(messages, tier, json_mode)

            client = FakeClient(handler=handler)
            Orchestrator(cfg, client=client).run(
                txt,
                only_chapter=0,
                progress=lambda _done, _total, label: labels.append(label),
            )

            glossary_calls = [
                call
                for call in client.calls
                if "术语" in call["messages"][0]["content"]
                and "抽取器" in call["messages"][0]["content"]
            ]
            # 已译批次全部跳过，只保留章末一次兜底抽取。
            self.assertEqual(len(glossary_calls), 1)
            self.assertTrue(glossary_labels)
            self.assertTrue(all(label != "解析文档…" for label in glossary_labels))

    def test_final_glossary_is_available_to_review_prompt(self):
        """后章才抽出的术语，也能用于从第一章开始的最终审校。"""

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "文学翻译" in system:
                n = len(re.findall(r"^\[(\d+)\]", user, re.MULTILINE))
                return json.dumps(
                    {"translations": ["小夏帆" for _ in range(n)]}, ensure_ascii=False
                )
            if "术语" in system and "抽取器" in system and "後半で" in user:
                return json.dumps(
                    {
                        "terms": [
                            {
                                "source": "夏帆ちゃん",
                                "target": "小夏帆",
                                "type": "称谓",
                                "aliases": ["夏帆"],
                                "note": "亲昵称呼",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            if "术语" in system and "抽取器" in system:
                return json.dumps({"terms": []}, ensure_ascii=False)
            if "术语一致性校准器" in system:
                self.assertIn("「夏帆ちゃん」と母親が言った。", user)
                self.assertIn('"target": "小夏帆"', user)
                return json.dumps(
                    {"terms": [{"source": "夏帆ちゃん", "target": "小夏帆"}]},
                    ensure_ascii=False,
                )
            if "译文审校" in system:
                self.assertIn("夏帆ちゃん → 小夏帆", user)
                return _review_json(user, [])
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            with open(txt, "w", encoding="utf-8") as f:
                f.write(
                    "# 第一章\n\n「夏帆ちゃん」と母親が言った。\n\n"
                    "# 第二章\n\n後半で夏帆ちゃんが再び現れた。\n"
                )
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.consistency_qa = False
            cfg.pipeline.book_understanding = False
            cfg.segment.max_chars_per_batch = 200

            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            orch.run(txt)
            orch.run_review(txt)


class TestTierRouting(unittest.TestCase):
    def test_task_tiers(self):
        """机械任务走 fast 档、判断类走 cheap、翻译走 strong；梗概带 max_tokens 上限。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            cfg.pipeline.backtranslate_sample = 1.0  # 强制触发回译

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            orch.run(txt)
            orch.run_review(txt)

            expect = {
                "章节梗概员": "fast",
                "全书概览员": "fast",
                "术语与称呼抽取器": "cheap",
                "回译译者": "fast",
                "译文审校": "cheap",
                "保真度": "cheap",
                "文学翻译": "strong",
            }
            seen = set()
            for c in client.calls:
                system = c["messages"][0]["content"]
                for marker, tier in expect.items():
                    if marker in system:
                        self.assertEqual(c["tier"], tier, f"{marker} 应走 {tier} 档")
                        seen.add(marker)
                        if marker == "章节梗概员":
                            self.assertEqual(c["max_tokens"], 600)
                        if marker == "全书概览员":
                            self.assertEqual(c["max_tokens"], 1200)
            self.assertEqual(seen, set(expect), "各类调用都应出现")


class TestLangNormalize(unittest.TestCase):
    def test_normalize_lang(self):
        self.assertEqual(_normalize_lang("Japanese"), "ja")
        self.assertEqual(_normalize_lang("日语"), "ja")
        self.assertEqual(_normalize_lang("RU"), "ru")
        self.assertEqual(_normalize_lang("russian"), "ru")
        self.assertEqual(_normalize_lang("fr"), "fr")
        self.assertEqual(_normalize_lang("unknown"), "")
        self.assertEqual(_normalize_lang(""), "")


class TestProgressLabels(unittest.TestCase):
    def test_progress_label_prefers_real_title(self):
        self.assertEqual(Orchestrator._chapter_progress_label("引言", 0), "引言")
        self.assertEqual(Orchestrator._chapter_progress_label("第一章", 1), "第一章")
        self.assertEqual(Orchestrator._chapter_progress_label("", 1), "章节 2")

    def test_consistency_label_prefers_real_title(self):
        from trans_novel.agents.consistency import ConsistencyChecker

        self.assertEqual(ConsistencyChecker._chapter_label("第一章", 1), "第一章")
        self.assertEqual(ConsistencyChecker._chapter_label("", 1), "章节 2")

    def test_progress_covers_preparation_and_output_stages(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            events: list[tuple[int, int, str]] = []
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))

            orch.run_steps(
                txt,
                {"translate", "qa", "report", "assemble"},
                progress=lambda done, total, label: events.append((done, total, label)),
            )

            labels = [label for _, _, label in events]
            expected = [
                "解析文档…",
                "分析全书风格…",
                "预扫章节证据",
                "生成全书概览…",
                "翻译章节标题…",
                "翻译完成",
                "一致性 QA…",
                "生成报告…",
                "回填译文…",
            ]
            positions = [labels.index(label) for label in expected]
            self.assertEqual(positions, sorted(positions), labels)
            self.assertIn((0, 0, "生成全书概览…"), events)


class TestLoadLexicalEvidenceCsv(unittest.TestCase):
    """TDD：_load_lexical_evidence 改吃 ner_candidates.csv（机制 B 直取）。

    主上裁示：csv 直接当 reviewed 实体源；manual dict 保留给 apply-nlp/HanLP。
    """

    def _build(self, d, *, csv_rows=None, ner_scope="all"):
        from trans_novel.ingest.models import Chapter, Segment
        from trans_novel.nlp.runner import analyzer_id_for
        from trans_novel.pipeline.runstore import RunStore, source_chapter_digest

        cfg = _config(os.path.join(d, "state"))
        cfg.pipeline.ner_scope = ner_scope
        orch = Orchestrator(cfg)
        store = RunStore(os.path.join(d, "state", "book"), create=True)
        chapter = Chapter(
            index=0,
            title="c1",
            segments=[
                Segment(index=0, source="羽根田さんが来た。"),
                Segment(index=1, source="秀一くんがいた。"),
            ],
        )
        store.save_chapter(chapter)
        source_digest = source_chapter_digest(chapter)
        aid = analyzer_id_for(cfg.source_lang, cfg.nlp, dict_identity="")
        sidecar = {
            "source_digest": source_digest,
            "analyzer_id": aid,
            "lexical_evidence": {
                "entities": [
                    {"surface": "羽根田", "label": "PERSON", "occurrence_count": 2},
                ],
                "nouns": [
                    {"surface": "おっぱい", "occurrence_count": 3},
                ],
            },
        }
        store.save_nlp_chapter(0, sidecar)
        if csv_rows is not None:
            import csv as _csv

            path = os.path.join(store.run_dir, "ner_candidates.csv")
            with open(path, "w", encoding="utf-8", newline="") as f:
                w = _csv.DictWriter(
                    f,
                    fieldnames=["chapter", "segment", "occurrence", "surface", "label", "reviewed", "extra"],
                )
                w.writeheader()
                for r in csv_rows:
                    w.writerow(r)
        return orch, store, chapter

    def test_csv_drives_entities_all_scope(self):
        with tempfile.TemporaryDirectory() as d:
            orch, store, chapter = self._build(
                d,
                csv_rows=[
                    {"chapter": 0, "segment": 0, "occurrence": 1, "surface": "羽根田", "label": "PERSON:FEMALE", "reviewed": True, "extra": ""},
                    {"chapter": 0, "segment": 1, "occurrence": 1, "surface": "秀一", "label": "PERSON", "reviewed": False, "extra": ""},
                ],
            )
            out = orch._load_lexical_evidence(store, 0, chapter_obj=chapter)
            self.assertIsNotNone(out)
            rev = {e["surface"] for e in out["entities_reviewed"]}
            self.assertEqual(rev, {"羽根田"})
            norev = {e["surface"] for e in out["entities_noreview"]}
            self.assertEqual(norev, {"秀一"})
            # nouns 仍从 lexical_evidence 流；reviewed 判定 = surface ∈ csv reviewed 集合
            # （おっぱい 不在 csv reviewed 集合 → nouns_noreview）
            self.assertEqual({n["surface"] for n in out["nouns_reviewed"]}, set())
            self.assertEqual({n["surface"] for n in out["nouns_noreview"]}, {"おっぱい"})

    def test_missing_csv_entities_empty_nouns_flow(self):
        with tempfile.TemporaryDirectory() as d:
            orch, store, chapter = self._build(d, csv_rows=None)
            out = orch._load_lexical_evidence(store, 0, chapter_obj=chapter)
            self.assertEqual(out["entities_reviewed"], [])
            self.assertEqual(out["entities_noreview"], [])
            # 退化不杀名词：名詞仍流（csv 空 → 全 noreview 通道）
            self.assertEqual({n["surface"] for n in out["nouns_reviewed"]}, set())
            self.assertEqual({n["surface"] for n in out["nouns_noreview"]}, {"おっぱい"})

    def test_chapter_scope_filters_current_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            orch, store, chapter = self._build(
                d,
                ner_scope="chapter",
                csv_rows=[
                    {"chapter": 0, "segment": 0, "occurrence": 1, "surface": "羽根田", "label": "PERSON:FEMALE", "reviewed": True, "extra": ""},
                    {"chapter": 1, "segment": 0, "occurrence": 1, "surface": "美佳", "label": "PERSON", "reviewed": True, "extra": ""},
                ],
            )
            out = orch._load_lexical_evidence(store, 0, chapter_obj=chapter)
            self.assertEqual({e["surface"] for e in out["entities_reviewed"]}, {"羽根田"})
            self.assertNotIn("美佳", {e["surface"] for e in out["entities_reviewed"]})

    def test_chapter_scope_stale_surface_skipped_with_warning(self):
        with tempfile.TemporaryDirectory() as d:
            orch, store, chapter = self._build(
                d,
                ner_scope="chapter",
                csv_rows=[
                    # 不存在词：不在章节源文 → 跳过 + warning
                    {"chapter": 0, "segment": 0, "occurrence": 1, "surface": "不存在词XYZ", "label": "PERSON", "reviewed": True, "extra": ""},
                    {"chapter": 0, "segment": 0, "occurrence": 1, "surface": "羽根田", "label": "PERSON:FEMALE", "reviewed": True, "extra": ""},
                ],
            )
            with self.assertLogs(level="WARNING") as cm:
                out = orch._load_lexical_evidence(store, 0, chapter_obj=chapter)
            self.assertEqual({e["surface"] for e in out["entities_reviewed"]}, {"羽根田"})
            self.assertTrue(any("不存在词XYZ" in m for m in cm.output))


if __name__ == "__main__":
    unittest.main()

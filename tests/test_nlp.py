"""NLP 標註與 extractor 注入測試（離線，不依賴 hanlp/torch）。

覆盖：RunStore nlp 存檔、HanLPRunner 聚合/語言防呆（模型用快取替身）、
prepare --nlp 接線、extractor 注入與空值 byte 相同退化、
續跑補標註、冪等跳過、sidecar 校驗失效重跑。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from trans_novel.config import Config, NlpConfig
from trans_novel.glossary.extractor import (
    GlossaryExtractor,
    render_nlp_annotations,
)
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp.errors import UnsupportedLanguageError
from trans_novel.nlp.runner import (
    _EOS_MODELS,
    _KNOWN_EOS_MODELS,
    _KNOWN_MODELS,
    _MODELS,
    HanLPRunner,
    analyzer_id_for,
)
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import (
    RunStore,
    source_chapter_digest,
)


def _cfg(state_dir: str, source: str = "zh") -> Config:
    return Config.from_dict(
        {
            "language": {"source": source, "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "pipeline": {"book_understanding": False},
            "paths": {"state_dir": state_dir},
        }
    )


def _fake_pipe(result: Any):
    """返回一個直接回傳固定 raw 結果的偽模型管線（dict 或 list 皆可）。"""

    def pipe(source: str):
        return result

    return pipe


class TestRunStoreNlp(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            store.save_nlp_chapter(
                0,
                {"chapter": 0, "aggregate": {"nouns": [{"term": "肉棒", "count": 3}]}},
            )
            data = store.load_nlp_chapter(0)
            self.assertIsNotNone(data)
            assert data is not None
            self.assertEqual(data["chapter"], 0)
            self.assertEqual(data["aggregate"]["nouns"][0]["term"], "肉棒")
            self.assertTrue(os.path.isfile(store.nlp_path(0)))
            self.assertIsNone(store.load_nlp_chapter(99))

    def test_nlp_chapter_is_valid(self):
        """sidecar 校驗（T05）：source_digest/analyzer_id 兩項；舊欄位仍有效。"""
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            # T05 新契約：舊格式檔（含 schema_version/source_lang）仍判有效（Rerun 不影響）
            store.save_nlp_chapter(
                0,
                {
                    "chapter": 0,
                    "schema_version": 1,
                    "source_lang": "zh",
                    "source_digest": "abc123",
                    "analyzer_id": "stub-zh",
                    "lexical_evidence": {"nouns": []},
                },
            )
            # 舊格式（含 schema_version）→ 有效
            self.assertTrue(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id="stub-zh")
            )
            # schema_version 不符 → 不再檢查，仍有效（T05 移除校驗）
            data = store.load_nlp_chapter(0)
            assert data is not None
            data["schema_version"] = 999
            store.save_nlp_chapter(0, data)
            self.assertTrue(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id="stub-zh")
            )
            # 新格式（無 schema_version/source_lang）→ 有效
            store.save_nlp_chapter(
                0,
                {
                    "chapter": 0,
                    "source_digest": "abc123",
                    "analyzer_id": "stub-zh",
                    "lexical_evidence": {"nouns": []},
                },
            )
            self.assertTrue(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id="stub-zh")
            )
            # digest 不符 → 無效
            self.assertFalse(
                store.nlp_chapter_is_valid(0, source_digest="wrong", analyzer_id="stub-zh")
            )
            # analyzer_id 不符 → 無效
            self.assertFalse(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id="other")
            )
            # 檔案缺失 → 無效
            self.assertFalse(
                store.nlp_chapter_is_valid(99, source_digest="abc123", analyzer_id="stub-zh")
            )
            # analyzer_id 為 None（不支援語言）→ 無效
            self.assertFalse(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id=None)
            )


class TestHanLPRunner(unittest.TestCase):
    def test_unsupported_language_raises(self):
        with self.assertRaises(UnsupportedLanguageError):
            HanLPRunner("ru")
        with self.assertRaises(UnsupportedLanguageError):
            HanLPRunner("")

    def test_parse_segment_zh_normalizes_keys(self):
        raw = {
            "tok/fine": ["她", "摸", "肉棒"],
            "tok/coarse": ["她", "摸", "肉棒"],
            "pos/ctb": ["PN", "VV", "NN"],
            "ner/msra": [["小熙", "PERSON", 0, 2]],
        }
        with patch.dict(
            "trans_novel.nlp.runner._PIPE_CACHE",
            {"CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH": _fake_pipe(raw)},
        ):
            runner = HanLPRunner("zh")
            parsed = runner.parse_segment("她摸肉棒")
            self.assertEqual(parsed["tok"], ["她", "摸", "肉棒"])
            self.assertEqual(parsed["pos"], ["PN", "VV", "NN"])
            self.assertEqual(parsed["ner"], [["小熙", "PERSON", 0, 2]])

    def test_parse_segment_ja_normalizes_keys(self):
        raw = {
            "tok/fine": ["おっぱい", "を"],
            "pos/npcmj": ["N", "P"],
            "ner": [],
        }
        with patch.dict(
            "trans_novel.nlp.runner._PIPE_CACHE",
            {"NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA": _fake_pipe(raw)},
        ):
            runner = HanLPRunner("ja")
            parsed = runner.parse_segment("おっぱいを")
            self.assertEqual(parsed["tok"], ["おっぱい", "を"])
            self.assertEqual(parsed["pos"], ["N", "P"])
            self.assertEqual(parsed["ner"], [])

    def test_bcp47_language_code_uses_matching_model(self):
        raw = {"tok/fine": ["肉棒"], "pos/ctb": ["NN"], "ner/msra": []}
        with patch.dict(
            "trans_novel.nlp.runner._PIPE_CACHE",
            {"CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH": _fake_pipe(raw)},
        ):
            runner = HanLPRunner("zh-Hans")
            self.assertEqual(runner.source_lang, "zh")
            self.assertEqual(runner.parse_segment("肉棒")["tok"], ["肉棒"])

    def test_parse_segment_empty_skips_model(self):
        with patch.dict(
            "trans_novel.nlp.runner._PIPE_CACHE",
            {"CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH": None},
        ):
            runner = HanLPRunner("zh")
            parsed = runner.parse_segment("   ")
            self.assertEqual(parsed, {"tok": [], "pos": [], "ner": []})

    def test_aggregate_chapter_filters_and_counts(self):
        segments = [
            {
                "tok": ["おっぱい", "を", "クリトリス", "を", "チ"],
                "pos": ["N", "P", "N", "P", "N"],
                "ner": [["ＯＬ", "PERSON", 0, 1]],
            },
            {
                "tok": ["おっぱい", "だ"],
                "pos": ["N", "AXD"],
                "ner": [],
            },
        ]
        runner = HanLPRunner("ja")
        aggregate = runner.aggregate_chapter(segments)
        nouns = {item["surface"]: item["occurrence_count"] for item in aggregate["nouns"]}
        self.assertEqual(nouns.get("おっぱい"), 2)
        self.assertEqual(nouns.get("クリトリス"), 1)
        # 單字 token 被過濾
        self.assertNotIn("チ", nouns)
        entities = aggregate["entities"]
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["surface"], "ＯＬ")
        self.assertEqual(entities[0]["label"], "PERSON")


class TestPrepareNlp(unittest.TestCase):
    def test_prepare_nlp_writes_chapter_files(self):
        from tests.sample_data import write_sample_txt

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, chapters, store, progress=None):
                total = len(chapters)
                segment_count = 0
                for index, chapter in enumerate(chapters):
                    if progress:
                        progress(index, total, f"NLP 標註：{chapter.title}…")
                    digest = source_chapter_digest(chapter)
                    if store.nlp_chapter_is_valid(
                        chapter.index, analyzer_id=self.analyzer_id, chapter_obj=chapter
                    ):
                        continue
                    parsed = []
                    for segment in chapter.text_segments:
                        parsed.append({"index": segment.index, "tok": [], "pos": [], "ner": []})
                    segment_count += len(parsed)
                    store.save_nlp_chapter(
                        chapter.index,
                        {
                            "chapter": chapter.index,
                            "analyzer_id": self.analyzer_id,
                            "source_digest": digest,
                            "lexical_evidence": {"nouns": [], "entities": []},
                            "segments": parsed,
                        },
                    )
                return {"chapters": total, "segments": segment_count}

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            client = FakeClient(handler=lambda m, t, j: "{}")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                store = Orchestrator(cfg, client=client).prepare(txt, nlp=True)
            self.assertTrue(os.path.isdir(store.nlp_dir))
            nlp_files = sorted(os.listdir(store.nlp_dir))
            self.assertTrue(nlp_files)
            data = store.load_nlp_chapter(0)
            self.assertIsNotNone(data)
            assert data is not None
            # T05：sidecar 不再寫 source_lang / schema_version（零讀者）
            self.assertNotIn("source_lang", data)
            self.assertNotIn("schema_version", data)
            self.assertIn("source_digest", data)
            self.assertIn("analyzer_id", data)
            events = open(store.event_log_path, encoding="utf-8").read()
            self.assertIn("nlp_parse_completed", events)

    def test_prepare_nlp_resume_when_missing(self):
        """已 prepared 書（無 nlp/）跑 prepare --nlp → 產出 nlp 檔案。"""
        from tests.sample_data import write_sample_txt

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, chapters, store, progress=None):
                total = len(chapters)
                segment_count = 0
                for index, chapter in enumerate(chapters):
                    if progress:
                        progress(index, total, f"NLP 標註：{chapter.title}…")
                    digest = source_chapter_digest(chapter)
                    if store.nlp_chapter_is_valid(
                        chapter.index, analyzer_id=self.analyzer_id, chapter_obj=chapter
                    ):
                        continue
                    parsed = []
                    for segment in chapter.text_segments:
                        parsed.append({"index": segment.index, "tok": [], "pos": [], "ner": []})
                    segment_count += len(parsed)
                    store.save_nlp_chapter(
                        chapter.index,
                        {
                            "chapter": chapter.index,
                            "analyzer_id": self.analyzer_id,
                            "source_digest": digest,
                            "lexical_evidence": {"nouns": [], "entities": []},
                            "segments": parsed,
                        },
                    )
                return {"chapters": total, "segments": segment_count}

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            client = FakeClient(handler=lambda m, t, j: "{}")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                # 1. 先 prepare（無 --nlp），建立書籍但不產生 nlp
                store = Orchestrator(cfg, client=client).prepare(txt)
                self.assertFalse(os.path.exists(store.nlp_dir))
                # 2. 再 prepare --nlp，應補跑缺失章節
                store2 = Orchestrator(cfg, client=client).prepare(txt, nlp=True)
                self.assertTrue(os.path.isdir(store2.nlp_dir))
                nlp_files = sorted(os.listdir(store2.nlp_dir))
                self.assertTrue(nlp_files)
                events = open(store2.event_log_path, encoding="utf-8").read()
                self.assertIn("nlp_parse_completed", events)

    def test_prepare_nlp_resume_idempotent(self):
        """nlp 檔已齊全時重跑 → 不重複解析。"""
        from tests.sample_data import write_sample_txt

        reannotate_count = {"chapters": 0}

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, chapters, store, progress=None):
                total = len(chapters)
                segment_count = 0
                for index, chapter in enumerate(chapters):
                    if progress:
                        progress(index, total, f"NLP 標註：{chapter.title}…")
                    digest = source_chapter_digest(chapter)
                    if store.nlp_chapter_is_valid(
                        chapter.index, analyzer_id=self.analyzer_id, chapter_obj=chapter
                    ):
                        continue
                    reannotate_count["chapters"] += 1
                    parsed = []
                    for segment in chapter.text_segments:
                        parsed.append({"index": segment.index, "tok": [], "pos": [], "ner": []})
                    segment_count += len(parsed)
                    store.save_nlp_chapter(
                        chapter.index,
                        {
                            "chapter": chapter.index,
                            "analyzer_id": self.analyzer_id,
                            "source_digest": digest,
                            "lexical_evidence": {"nouns": [], "entities": []},
                            "segments": parsed,
                        },
                    )
                return {"chapters": total, "segments": segment_count}

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            client = FakeClient(handler=lambda m, t, j: "{}")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                # 1. 首次 prepare --nlp
                store = Orchestrator(cfg, client=client).prepare(txt, nlp=True)
                self.assertTrue(os.path.isdir(store.nlp_dir))
                first_reannotate = reannotate_count["chapters"]
                self.assertGreater(first_reannotate, 0)
                # 2. 重跑 prepare --nlp，應跳過已有章節（不重新解析）
                Orchestrator(cfg, client=client).prepare(txt, nlp=True)
                self.assertEqual(reannotate_count["chapters"], first_reannotate)

    def test_prepare_nlp_resume_stale_digest_reannotate(self):
        """source_digest 不符（源文改變）→ 視為過期，重新標註。"""
        from tests.sample_data import write_sample_txt

        reannotate_count = {"chapters": 0}

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, chapters, store, progress=None):
                total = len(chapters)
                segment_count = 0
                for index, chapter in enumerate(chapters):
                    if progress:
                        progress(index, total, f"NLP 標註：{chapter.title}…")
                    digest = source_chapter_digest(chapter)
                    if store.nlp_chapter_is_valid(
                        chapter.index, analyzer_id=self.analyzer_id, chapter_obj=chapter
                    ):
                        continue
                    reannotate_count["chapters"] += 1
                    parsed = []
                    for segment in chapter.text_segments:
                        parsed.append({"index": segment.index, "tok": [], "pos": [], "ner": []})
                    segment_count += len(parsed)
                    store.save_nlp_chapter(
                        chapter.index,
                        {
                            "chapter": chapter.index,
                            "analyzer_id": self.analyzer_id,
                            "source_digest": digest,
                            "lexical_evidence": {"nouns": [], "entities": []},
                            "segments": parsed,
                        },
                    )
                return {"chapters": total, "segments": segment_count}

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            client = FakeClient(handler=lambda m, t, j: "{}")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                # 1. 首次 prepare --nlp
                store = Orchestrator(cfg, client=client).prepare(txt, nlp=True)
                self.assertTrue(os.path.isdir(store.nlp_dir))
                first_count = reannotate_count["chapters"]
                # 2. 手動污染一個 nlp 檔案（改錯 source_digest）
                nlp_data = store.load_nlp_chapter(0)
                assert nlp_data is not None
                nlp_data["source_digest"] = "stale-digest"
                store.save_nlp_chapter(0, nlp_data)
                # 3. 重跑 prepare --nlp，應重新標註 chapter 0
                Orchestrator(cfg, client=client).prepare(txt, nlp=True)
                self.assertEqual(reannotate_count["chapters"], first_count + 1)

    def test_prepare_without_nlp_writes_no_files(self):
        from tests.sample_data import write_sample_txt

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            store = Orchestrator(cfg, client=FakeClient()).prepare(txt)
            self.assertFalse(os.path.exists(store.nlp_dir))

    def test_prepare_resume_without_nlp_writes_no_files(self):
        """已 prepared 書重跑 prepare（無 --nlp）不得產生 sidecar。"""
        from tests.sample_data import write_sample_txt

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            store = Orchestrator(cfg, client=FakeClient()).prepare(txt)
            self.assertFalse(os.path.exists(store.nlp_dir))
            resumed = Orchestrator(cfg, client=FakeClient()).prepare(txt)
            self.assertFalse(os.path.exists(resumed.nlp_dir))

    def test_prepare_nlp_unsupported_language_skips(self):
        from tests.sample_data import write_sample_txt

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                raise UnsupportedLanguageError(source_lang)

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ru")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                store = Orchestrator(cfg, client=FakeClient()).prepare(txt, nlp=True)
            # 不失敗、不寫 nlp 檔案，事件記錄跳過
            self.assertFalse(os.path.exists(store.nlp_dir))
            events = open(store.event_log_path, encoding="utf-8").read()
            self.assertIn("nlp_parse_completed", events)
            self.assertIn("skipped_lang", events)


class TestExtractorNlpInjection(unittest.TestCase):
    def test_render_nlp_annotations_empty_for_missing(self):
        self.assertEqual(render_nlp_annotations(None), "")
        self.assertEqual(render_nlp_annotations({}), "")
        self.assertEqual(render_nlp_annotations({"nouns": [], "entities": []}), "")

    def test_render_nlp_annotations_builds_section(self):
        section = render_nlp_annotations(
            {
                "nouns": [
                    {"surface": "肉棒", "occurrence_count": 3},
                    {"surface": "乳峰", "occurrence_count": 2},
                ],
                "entities": [{"surface": "小熙", "label": "PERSON", "occurrence_count": 5}],
            }
        )
        self.assertIn("【源文 NLP 標註", section)
        self.assertIn("肉棒(3)", section)
        self.assertIn("小熙/PERSON(5)", section)

    def test_extract_without_annotations_matches_empty_byte(self):
        cfg = _cfg("", source="ja")

        def handler(messages, tier, json_mode):
            return json.dumps({"terms": []}, ensure_ascii=False)

        def prompt_with(nlp_annotations):
            seen: list[str] = []

            def h(messages, tier, json_mode):
                seen.append(messages[-1]["content"])
                return json.dumps({"terms": []}, ensure_ascii=False)

            GlossaryExtractor(FakeClient(handler=h), cfg).extract(
                "原文", "译文", [], nlp_annotations=nlp_annotations
            )
            return seen[0]

        none_prompt = prompt_with(None)
        empty_prompt = prompt_with("")
        self.assertEqual(none_prompt, empty_prompt)
        self.assertNotIn("源文 NLP 標註", none_prompt)
        self.assertNotIn("$nlp_annotations", none_prompt)

    def test_extract_with_annotations_injects_section(self):
        cfg = _cfg("", source="ja")
        seen: list[str] = []

        def handler(messages, tier, json_mode):
            seen.append(messages[-1]["content"])
            return json.dumps({"terms": []}, ensure_ascii=False)

        section = render_nlp_annotations(
            {"nouns": [{"surface": "クリトリス", "occurrence_count": 4}], "entities": []}
        )
        GlossaryExtractor(FakeClient(handler=handler), cfg).extract(
            "原文", "译文", [], nlp_annotations=section
        )
        self.assertIn("源文 NLP 標註", seen[0])
        self.assertIn("クリトリス(4)", seen[0])

    def test_render_only_reviewed_groups(self):
        """A2：extractor 只吃 *_reviewed（noreview 不注入 prompt）。"""
        section = render_nlp_annotations(
            {
                "entities_reviewed": [
                    {"surface": "羽根田", "label": "PERSON", "occurrence_count": 4}
                ],
                "entities_noreview": [
                    {"surface": "秀一", "label": "PERSON", "occurrence_count": 3}
                ],
                "nouns_reviewed": [{"surface": "羽根田", "occurrence_count": 4}],
                "nouns_noreview": [{"surface": "おっぱい", "occurrence_count": 2}],
            }
        )
        self.assertIn("羽根田/PERSON(4)", section)
        self.assertIn("羽根田(4)", section)
        self.assertNotIn("秀一", section)
        self.assertNotIn("おっぱい", section)

    def test_render_four_group_empty_returns_empty(self):
        section = render_nlp_annotations(
            {
                "entities_reviewed": [],
                "entities_noreview": [],
                "nouns_reviewed": [],
                "nouns_noreview": [],
            }
        )
        self.assertEqual(section, "")

    def test_render_old_two_group_backward_compat(self):
        """舊兩組形狀（entities/nouns）向後相容照舊渲染。"""
        section = render_nlp_annotations(
            {
                "nouns": [{"surface": "肉棒", "occurrence_count": 3}],
                "entities": [{"surface": "小熙", "label": "PERSON", "occurrence_count": 5}],
            }
        )
        self.assertIn("肉棒(3)", section)
        self.assertIn("小熙/PERSON(5)", section)


class TestNlpConfigRunner(unittest.TestCase):
    """nlp_config 驅動的 HanLPRunner 行為測試。"""

    def test_token_mtl_no_skips_model_and_sidecar(self):
        """token_mtl: no → 不載模型、不產 sidecar，run_document 回空統計。"""
        cfg = NlpConfig(token_mtl="no")
        runner = HanLPRunner("zh", nlp_config=cfg)

        self.assertIsNone(runner.model_name)
        self.assertIsNone(runner.analyzer_id)
        self.assertFalse(runner.eos_enabled)

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            stats = runner.run_document(None, store)
            self.assertEqual(stats, {"chapters": 0, "segments": 0})
            self.assertFalse(os.path.exists(store.nlp_dir))

    def test_token_mtl_no_does_not_raise_unsupported_language(self):
        """token_mtl: no 時不拋 UnsupportedLanguageError（無需載模型）。"""
        cfg = NlpConfig(token_mtl="no")
        runner = HanLPRunner("ru", nlp_config=cfg)
        self.assertIsNone(runner.model_name)

    def test_token_mtl_no_parse_segment_returns_empty(self):
        cfg = NlpConfig(token_mtl="no")
        runner = HanLPRunner("zh", nlp_config=cfg)
        self.assertEqual(
            runner.parse_segment("任意文本"),
            {"tok": [], "pos": [], "ner": []},
        )

    def test_models_override_reflected_in_analyzer_id(self):
        """models 覆寫為白名單內變體 → analyzer_id 反映實際模型名。"""
        override = "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH"
        cfg = NlpConfig(models={"zh": override})
        runner = HanLPRunner("zh", nlp_config=cfg)

        self.assertEqual(runner.model_name, override)
        self.assertEqual(runner.analyzer_id, override)

    def test_models_override_is_loaded_and_cached_by_model_name(self):
        """模型覆寫必須傳給 HanLP，且不能與預設模型共用快取。"""
        override = "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH"
        cfg = NlpConfig(models={"zh": override})
        loaded: list[str] = []

        class FakeHanLP:
            @staticmethod
            def load(model_name, **kwargs):
                loaded.append(model_name)
                return _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})

        with (
            patch.dict("sys.modules", {"hanlp": FakeHanLP}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {}, clear=True),
        ):
            HanLPRunner("zh", nlp_config=cfg).parse_segment("文本")
            HanLPRunner("zh").parse_segment("文本")

        self.assertEqual(
            loaded,
            [override, "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH"],
        )

    def test_unknown_model_override_raises(self):
        """未知模型名 → 明確錯誤（非靜默 fallback）。"""
        cfg = NlpConfig(models={"zh": "UNKNOWN_MODEL"})
        with self.assertRaises(ValueError) as ctx:
            HanLPRunner("zh", nlp_config=cfg)
        self.assertIn("UNKNOWN_MODEL", str(ctx.exception))
        self.assertIn("可用模型", str(ctx.exception))

    def test_orchestrator_propagates_unknown_model_override(self):
        """未知模型配置不可被 prepare --nlp 靜默降級。"""
        cfg = _cfg("")
        cfg.nlp = NlpConfig(models={"zh": "UNKNOWN_MODEL"})
        store = RunStore("unused")

        with self.assertRaisesRegex(ValueError, "UNKNOWN_MODEL"):
            Orchestrator(cfg, client=FakeClient())._run_nlp_annotate(store, [], "zh", None)


class TestApplyNlpAnnotate(unittest.TestCase):
    """A2 ``apply_nlp_annotate`` 完整 workflow（orchestrator 層）。

    覆蓋三分支（workflow 收斂重構，行為不變）：manual dict 無 ner 條目 →
    不重標；surface 未命中 → 不重標；surface 命中 → **只重標命中章**
    （未命中章不進 runner）。判定邏輯由 orchestrator 承擔（grep orig
    text），CLI 只依回傳 dict 分支列印。
    """

    @staticmethod
    def _make_store(d: str, sources_by_chapter: list[list[str]]) -> RunStore:
        """建立含多章（僅 source）與 manifest 的 RunStore。"""
        from trans_novel.ingest.models import Chapter, Segment

        store = RunStore(os.path.join(d, "state", "book"))
        chapters = [
            Chapter(
                index=ci,
                title=f"第{ci}章",
                segments=[Segment(index=si, source=src) for si, src in enumerate(sources)],
            )
            for ci, sources in enumerate(sources_by_chapter)
        ]
        for chapter in chapters:
            store.save_chapter(chapter)
        store.save_manifest(
            {
                "title": "测试",
                "fmt": "txt",
                "source_lang": "ja",
                "target_lang": "zh",
                "chapters": [
                    {"index": ci, "title": f"第{ci}章", "status": "done"}
                    for ci in range(len(chapters))
                ],
            }
        )
        return store

    @staticmethod
    def _write_manual(d: str, ner_entries: list[dict]) -> None:
        """寫入 manual dict ner 條目（nlp_dict.manual.json，三通道形狀）。"""
        from trans_novel.pipeline.runstore import write_json_atomic

        store = RunStore(os.path.join(d, "state", "book"))
        write_json_atomic(
            os.path.join(store.run_dir, "nlp_dict.manual.json"),
            {"ner": ner_entries, "tok": [], "pos": []},
        )

    def test_apply_no_ner_entries_returns_empty(self):
        """manual dict 無 ner 條目 → affected/surfaces 空、runner 不呼叫。"""
        reannotated: list[int] = []

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                pass

            def run_document(self, chapters, store, progress=None):
                reannotated.extend(ch.index for ch in chapters)
                return {"chapters": len(chapters), "segments": 0}

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d, [["彼女は微笑んだ。"]])
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                orch = Orchestrator(cfg, client=FakeClient())
                result = orch.apply_nlp_annotate(store)
            self.assertEqual(result["affected"], [])
            self.assertEqual(result["surfaces"], set())
            self.assertEqual(reannotated, [])

    def test_apply_no_surface_hit_returns_empty(self):
        """manual dict 有 ner 條目但 surface 未命中任何章 source → 不重標。"""
        reannotated: list[int] = []

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                pass

            def run_document(self, chapters, store, progress=None):
                reannotated.extend(ch.index for ch in chapters)
                return {"chapters": len(chapters), "segments": 0}

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d, [["彼女は微笑んだ。"]])
            self._write_manual(
                d,
                [
                    {
                        "tokens": ["羽根", "田"],
                        "tags": ["B-PERSON", "E-PERSON"],
                        "surface": "羽根田",
                        "label": "PERSON",
                        "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 1}],
                    }
                ],
            )
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                orch = Orchestrator(cfg, client=FakeClient())
                result = orch.apply_nlp_annotate(store)
            self.assertEqual(result["affected"], [])
            self.assertEqual(result["surfaces"], {"羽根田"})
            self.assertEqual(reannotated, [])

    def test_apply_surface_hit_reannotates_only_affected(self):
        """surface 命中章 → 只重標命中章（未命中章不進 runner）。"""
        reannotated: list[int] = []

        class StubRunner:
            def __init__(
                self,
                source_lang,
                nlp_config=None,
                dict_identity=None,
                dict_tags=None,
                tok_dict=None,
                pos_dict_tags=None,
                ner_blacklist=None,
            ):
                pass

            def run_document(self, chapters, store, progress=None):
                reannotated.extend(ch.index for ch in chapters)
                return {"chapters": len(chapters), "segments": 0}

        with tempfile.TemporaryDirectory() as d:
            # ch0 含ペニス（命中）、ch1 不含（未命中）
            store = self._make_store(d, [["ペニスが痛い。"], ["彼女は微笑んだ。"]])
            self._write_manual(
                d,
                [
                    {
                        "tokens": ["ペニス"],
                        "tags": ["S-BODY"],
                        "surface": "ペニス",
                        "label": "BODY",
                        "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 1}],
                    }
                ],
            )
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            with patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner):
                orch = Orchestrator(cfg, client=FakeClient())
                result = orch.apply_nlp_annotate(store)
            self.assertEqual(result["affected"], [0])
            self.assertEqual(result["surfaces"], {"ペニス"})
            self.assertEqual(reannotated, [0])

    def test_token_eos_yes_enables_eos(self):
        """token_eos: yes → eos_enabled True，EOS 模型名可讀。"""
        cfg = NlpConfig(token_eos="yes")
        runner = HanLPRunner("zh", nlp_config=cfg)

        self.assertTrue(runner.eos_enabled)
        self.assertEqual(runner.eos_model_name, "UD_CTB_EOS_MUL")

    def test_token_eos_auto_ja_uses_regex(self):
        """token_eos: auto + ja → repo regex 模式（eos_enabled False、無 EOS 模型名）。"""
        cfg = NlpConfig(token_eos="auto")
        runner = HanLPRunner("ja", nlp_config=cfg)
        self.assertFalse(runner.eos_enabled)
        self.assertIsNone(runner.eos_model_name)

    def test_token_eos_auto_zh_uses_eos_model(self):
        """token_eos: auto + zh → HanLP EOS 模型模式（eos_enabled True）。"""
        cfg = NlpConfig(token_eos="auto")
        runner = HanLPRunner("zh", nlp_config=cfg)
        self.assertTrue(runner.eos_enabled)
        self.assertEqual(runner.eos_model_name, "UD_CTB_EOS_MUL")

    def test_token_eos_yes_ja_uses_multilingual_eos_model(self):
        """ja 無專屬 EOS 模型，使用多語模型 UD_CTB_EOS_MUL（與 zh 共用）。"""
        cfg = NlpConfig(token_eos="yes")
        runner = HanLPRunner("ja", nlp_config=cfg)
        self.assertTrue(runner.eos_enabled)
        self.assertEqual(runner.eos_model_name, "UD_CTB_EOS_MUL")

    def test_analyzer_id_for_no_config_is_backward_compatible(self):
        """無 nlp_config → 現狀（語言預設模型）。"""
        self.assertEqual(
            analyzer_id_for("zh"),
            "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH",
        )
        self.assertEqual(
            analyzer_id_for("ja"),
            "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
        )
        self.assertIsNone(analyzer_id_for("ru"))

    def test_analyzer_id_for_token_mtl_no_returns_none(self):
        cfg = NlpConfig(token_mtl="no")
        self.assertIsNone(analyzer_id_for("zh", cfg))

    def test_analyzer_id_for_override(self):
        override = "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH"
        cfg = NlpConfig(models={"zh": override})
        # 2026-08-17 三態分流：auto + zh → EOS 模型模式 → analyzer_id 附 eos 段
        self.assertEqual(analyzer_id_for("zh", cfg), f"{override}|eos:UD_CTB_EOS_MUL")

    def test_analyzer_id_for_unknown_override_raises(self):
        cfg = NlpConfig(models={"zh": "BAD_MODEL"})
        with self.assertRaises(ValueError):
            analyzer_id_for("zh", cfg)

    def test_default_model_in_whitelist(self):
        """預設模型必須在白名單內（sidecar 校驗鏈不破）。"""
        for lang, model in _MODELS.items():
            self.assertIn(model, _KNOWN_MODELS)
        for model in _EOS_MODELS.values():
            self.assertIn(model, _KNOWN_EOS_MODELS)


class TestEosSentenceProjection(unittest.TestCase):
    """EOS 句界投影 V1 契約測試（mock 替身，不跑真模型）。

    覆蓋：analyzer_id 複合（byte 相同/變更失效）、sidecar 寫入 sentences、
    載入/預測失敗降級不中斷、保真守則、舊 sidecar 相容。
    """

    ZHU_MTL = "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH"
    JA_MTL = "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA"
    EOS = "UD_CTB_EOS_MUL"

    @staticmethod
    def _fake_hanlp_module(pipes: dict[str, Any]):
        """返回替身 hanlp 模組：load(model) → pipes[model]；缺模型拋錯。"""

        class FakeHanLP:
            loaded: list[str] = []

            @staticmethod
            def load(model_name, **kwargs):
                FakeHanLP.loaded.append(model_name)
                if model_name not in pipes:
                    raise RuntimeError(f"no fake model: {model_name}")
                return pipes[model_name]

        return FakeHanLP

    @staticmethod
    def _chapter_doc(sources: list[str]):
        segments = [SimpleNamespace(index=i, source=src) for i, src in enumerate(sources)]
        chapter = SimpleNamespace(
            index=0, title="第一章", segments=segments, text_segments=segments
        )
        return SimpleNamespace(chapters=[chapter])

    def _run_and_load(self, runner, store, sources):
        runner.run_document(self._chapter_doc(sources).chapters, store)
        data = store.load_nlp_chapter(0)
        self.assertIsNotNone(data)
        assert data is not None
        return data

    def test_analyzer_id_for_eos_enabled_composite(self):
        cfg = NlpConfig(token_eos="yes")
        self.assertEqual(analyzer_id_for("zh", cfg), f"{self.ZHU_MTL}|eos:{self.EOS}")
        self.assertEqual(analyzer_id_for("ja", cfg), f"{self.JA_MTL}|eos:{self.EOS}")

    def test_analyzer_id_for_eos_auto_ja_byte_same(self):
        """token_eos: auto + ja → analyzer_id 無 eos 段（byte 相容，digest 不變）。"""
        cfg = NlpConfig(token_eos="auto")
        self.assertEqual(analyzer_id_for("ja", cfg), self.JA_MTL)
        # 無 nlp_config → 現況 byte 相同
        self.assertEqual(analyzer_id_for("ja"), self.JA_MTL)

    def test_analyzer_id_for_eos_auto_zh_has_eos_segment(self):
        """token_eos: auto + zh → analyzer_id 附 eos 段（EOS 模型模式）。"""
        cfg = NlpConfig(token_eos="auto")
        self.assertEqual(analyzer_id_for("zh", cfg), f"{self.ZHU_MTL}|eos:{self.EOS}")

    def test_analyzer_id_composite_after_eos_load(self):
        """載入前 analyzer_id 與現況 byte 相同；EOS 載入成功後變複合。"""
        cfg = NlpConfig(token_eos="yes")
        runner = HanLPRunner("zh", nlp_config=cfg)
        # 未載入 → 僅 MTL（byte 相同，既有 sidecar 不因此失效）
        self.assertEqual(runner.analyzer_id, self.ZHU_MTL)
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(["句"])})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {}, clear=True),
        ):
            runner._ensure_eos_pipe()
        self.assertEqual(runner.analyzer_id, f"{self.ZHU_MTL}|eos:{self.EOS}")
        self.assertEqual(fake_hanlp.loaded, [self.EOS])

    def test_nlp_chapter_is_valid_invalidates_after_eos_change(self):
        """EOS 開關變更 → analyzer_id 複合 → 舊 sidecar 判無效（自動重標註）。"""
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            store.save_nlp_chapter(
                0,
                {
                    "chapter": 0,
                    "source_digest": "abc",
                    "analyzer_id": self.ZHU_MTL,
                    "segments": [{"index": 0, "tok": [], "pos": [], "ner": []}],
                },
            )
            # EOS 啟用 → 複合 id → 舊 plain id 判無效
            self.assertFalse(
                store.nlp_chapter_is_valid(
                    0, source_digest="abc", analyzer_id=f"{self.ZHU_MTL}|eos:{self.EOS}"
                )
            )
            # EOS 停用（plain id）→ 舊 sidecar（無 sentences）仍有效
            self.assertTrue(
                store.nlp_chapter_is_valid(0, source_digest="abc", analyzer_id=self.ZHU_MTL)
            )

    def test_run_document_writes_sentences_when_eos_enabled(self):
        source = "第 1 句。第 2 句。"
        eos_result = ["第 1 句。", "第 2 句。"]
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(eos_result)})
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/ctb": ["NN", "CD"], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, [source])
        self.assertEqual(data["analyzer_id"], f"{self.ZHU_MTL}|eos:{self.EOS}")
        self.assertEqual(data["segments"][0]["sentences"], eos_result)
        self.assertEqual(fake_hanlp.loaded, [self.EOS])

    def test_run_document_auto_ja_regex_produces_sentences(self):
        """token_eos: auto + ja → regex 模式：非空段產 sentences（join == source）、
        analyzer_id 無 eos 段（byte 相容，digest 不變）。"""
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/npcmj": ["NN", "CD"], "ner": []})
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.JA_MTL: mtl_pipe}, clear=True):
            runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, ["第 1 句。第 2 句。"])
        self.assertEqual(data["analyzer_id"], self.JA_MTL)
        self.assertEqual(data["segments"][0]["sentences"], ["第 1 句。", "第 2 句。"])
        self.assertEqual("".join(data["segments"][0]["sentences"]), "第 1 句。第 2 句。")

    def test_run_document_sentence_projection_fidelity_guard(self):
        """拼接 != source → 不寫該段 sentences（防無效句界）。"""
        source = "第 1 句。第 2 句。"
        bad_result = ["第 1 句", "第 2 句。"]  # join 缺「。」→ 與 source 不符
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(bad_result)})
        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, [source])
        self.assertNotIn("sentences", data["segments"][0])

    def test_run_document_rejects_non_string_eos_sentence(self):
        """EOS 輸出含非字串值 → 不寫不完整的句界投影。"""
        source = "第 1 句。"
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe([source, 1])})
        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, [source])
        self.assertNotIn("sentences", data["segments"][0])

    def test_run_document_preserves_u3000_layout_hint(self):
        """排版線索保護（主上 2026-08-13，重排願景）：\u3000（U+3000 全形空格）
        = 小段落分隔（≈ <br/>）——predict 前佔位保護、還原後 join(sentences) ==
        source 逐字元成立且 \u3000 保留（324 段恢復的單元驗證）。"""
        source = "甲！\u3000乙！"
        # EOS 對 protected input（\u3000→\x01）斷句：\u3000 歸屬下句句首（實測行為）
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(["甲！", "\x01乙！"])})
        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, [source])
        self.assertEqual(data["segments"][0]["sentences"], ["甲！", "\u3000乙！"])
        # 保真守則逐字元成立（排版線索保留，非忽略）
        self.assertEqual("".join(data["segments"][0]["sentences"]), source)

    def test_run_document_ellipsis_is_valid_sentence_unit(self):
        """省略號（…）拆為獨立句 = 正確輸出（主上 2026-08-13）：句界標點 + 語氣
        單位，非雜訊、非錯誤——保真通過即寫入，防未來 AI 誤當 bug 修掉。"""
        source = "「……って言われてなあ」"
        eos_result = ["「…", "…", "って言われてなあ」"]
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(eos_result)})
        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, [source])
        self.assertEqual(data["segments"][0]["sentences"], eos_result)

    def test_regex_projection_preserves_u3000(self):
        """regex 模式：\u3000 落在句首保留（regex 不吞空白），join == source。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
        source = "甲！\u3000乙！"
        result = runner._sentence_projection(source)
        self.assertEqual(result["sentences"], ["甲！", "\u3000乙！"])
        self.assertEqual("".join(result["sentences"]), source)

    def test_regex_projection_ellipsis_is_sentence_boundary(self):
        """regex 模式：… 是句界標點（L4 語氣單位），拆為獨立句、join == source。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
        source = "「……って言われてなあ」"
        result = runner._sentence_projection(source)
        self.assertEqual("".join(result["sentences"]), source)
        self.assertEqual(result["sentences"], ["「…", "…", "って言われてなあ」"])

    def test_regex_projection_no_punctuation_single_sentence(self):
        """regex 模式：無標點長句 → 單句（與 EOS 模型行為一致）。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
        source = "これは非常に長い句読点のない文です"
        result = runner._sentence_projection(source)
        self.assertEqual(result["sentences"], [source])

    def test_regex_projection_trailing_punctuation_filters_empty(self):
        """regex 模式：句末標點 → re.split 尾空串過濾，join == source。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
        source = "第 1 句。"
        result = runner._sentence_projection(source)
        self.assertEqual(result["sentences"], ["第 1 句。"])
        self.assertEqual("".join(result["sentences"]), source)

    def test_regex_projection_empty_segment_returns_empty(self):
        """regex 模式：空段/空白段 → {}（不產，同現況）。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
        self.assertEqual(runner._sentence_projection(""), {})
        self.assertEqual(runner._sentence_projection("   "), {})

    def test_run_document_regex_mode_backfills_missing_sentences(self):
        """D4（regex 模式限定）：sidecar 有效但缺 sentences → 不跳過，重標補。"""
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/npcmj": ["NN", "CD"], "ner": []})
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.JA_MTL: mtl_pipe}, clear=True):
            runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                doc = self._chapter_doc(["第 1 句。第 2 句。"])
                chapter = doc.chapters[0]
                # 有效 sidecar（analyzer_id/digest 匹配）但缺 sentences（舊版產物）
                store.save_nlp_chapter(
                    0,
                    {
                        "chapter": 0,
                        "analyzer_id": runner.analyzer_id,
                        "source_digest": source_chapter_digest(chapter),
                        "segments": [{"index": 0, "tok": [], "pos": [], "ner": []}],
                    },
                )
                runner.run_document(doc.chapters, store)
                data = store.load_nlp_chapter(0)
                assert data is not None
                # 重標補 sentences（tok 也重新解析）
                self.assertEqual(data["segments"][0]["sentences"], ["第 1 句。", "第 2 句。"])
                self.assertEqual(data["segments"][0]["tok"], ["第", "1"])

    def test_run_document_regex_mode_skips_when_sentences_present(self):
        """D4：regex 模式 sidecar 有效且含 sentences → 跳過（不重標）。"""
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/npcmj": ["NN", "CD"], "ner": []})
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.JA_MTL: mtl_pipe}, clear=True):
            runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                doc = self._chapter_doc(["第 1 句。第 2 句。"])
                chapter = doc.chapters[0]
                store.save_nlp_chapter(
                    0,
                    {
                        "chapter": 0,
                        "analyzer_id": runner.analyzer_id,
                        "source_digest": source_chapter_digest(chapter),
                        "segments": [
                            {
                                "index": 0,
                                "tok": ["OLD"],
                                "pos": ["N"],
                                "ner": [],
                                "sentences": ["第 1 句。", "第 2 句。"],
                            }
                        ],
                    },
                )
                runner.run_document(doc.chapters, store)
                data = store.load_nlp_chapter(0)
                assert data is not None
                # 跳過 → 未重標（tok 仍為 OLD，非 mtl_pipe 產物）
                self.assertEqual(data["segments"][0]["tok"], ["OLD"])

    def test_run_document_regex_mode_ignores_empty_segment_without_sentences(self):
        """D4：空段依契約可缺 sentences，不得造成每次重跑都重標。"""
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/npcmj": ["NN", "CD"], "ner": []})
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.JA_MTL: mtl_pipe}, clear=True):
            runner = HanLPRunner("ja", nlp_config=NlpConfig(token_eos="auto"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                doc = self._chapter_doc(["第 1 句。", "   "])
                chapter = doc.chapters[0]
                store.save_nlp_chapter(
                    0,
                    {
                        "chapter": 0,
                        "analyzer_id": runner.analyzer_id,
                        "source_digest": source_chapter_digest(chapter),
                        "segments": [
                            {
                                "index": 0,
                                "tok": ["OLD"],
                                "pos": ["N"],
                                "ner": [],
                                "sentences": ["第 1 句。"],
                            },
                            {"index": 1, "tok": [], "pos": [], "ner": []},
                        ],
                    },
                )
                runner.run_document(doc.chapters, store)
                data = store.load_nlp_chapter(0)
                assert data is not None
                self.assertEqual(data["segments"][0]["tok"], ["OLD"])

    def test_run_document_eos_mode_does_not_backfill(self):
        """D4 不適用 EOS 模型模式：sidecar 有效（含 eos 段）但缺 sentences → 跳過
        （降級語意保留：predict 失敗產物不強制重標）。"""
        eos_result = ["第 1 句。", "第 2 句。"]
        fake_hanlp = self._fake_hanlp_module({self.EOS: _fake_pipe(eos_result)})
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/ctb": ["NN", "CD"], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                doc = self._chapter_doc(["第 1 句。第 2 句。"])
                chapter = doc.chapters[0]
                # 先載入 EOS → analyzer_id 含 eos 段
                runner._ensure_eos_pipe()
                # 有效 sidecar（含 eos 段）但缺 sentences（模擬 predict 失敗降級產物）
                store.save_nlp_chapter(
                    0,
                    {
                        "chapter": 0,
                        "analyzer_id": runner.analyzer_id,
                        "source_digest": source_chapter_digest(chapter),
                        "segments": [{"index": 0, "tok": [], "pos": [], "ner": []}],
                    },
                )
                runner.run_document(doc.chapters, store)
                data = store.load_nlp_chapter(0)
                assert data is not None
                # 跳過 → 未重標（sentences 仍缺省）
                self.assertNotIn("sentences", data["segments"][0])

    def test_run_document_eos_predict_failure_degrades(self):
        """predict raise → 不中斷管線、不寫 sentences；sidecar 仍寫入（複合 id）。"""

        class RaisingPipe:
            def __call__(self, source):
                raise RuntimeError("eos boom")

        fake_hanlp = self._fake_hanlp_module({self.EOS: RaisingPipe()})
        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": fake_hanlp}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, ["第 1 句。第 2 句。"])
        self.assertEqual(data["analyzer_id"], f"{self.ZHU_MTL}|eos:{self.EOS}")
        self.assertNotIn("sentences", data["segments"][0])

    def test_run_document_eos_load_failure_degrades(self):
        """EOS 模型載入失敗 → warning + 不中斷；analyzer_id 不含 eos 段。"""

        class FailingHanLP:
            @staticmethod
            def load(model_name, **kwargs):
                raise OSError("network down")

        mtl_pipe = _fake_pipe({"tok/fine": [], "pos/ctb": [], "ner/msra": []})
        with (
            patch.dict("sys.modules", {"hanlp": FailingHanLP}),
            patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.ZHU_MTL: mtl_pipe}, clear=True),
        ):
            runner = HanLPRunner("zh", nlp_config=NlpConfig(token_eos="yes"))
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                data = self._run_and_load(runner, store, ["第 1 句。第 2 句。"])
        self.assertEqual(data["analyzer_id"], self.ZHU_MTL)
        self.assertNotIn("sentences", data["segments"][0])


class TestSidecarContractT05(unittest.TestCase):
    """T05 sidecar 契約簡化：schema_version/source_lang 移除 + index 同構。"""

    JA_MTL = "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA"

    @staticmethod
    def _doc_with_empty_segment():
        """章內含空段（source 空白）的 Document——測試同構與空段條目。"""
        from trans_novel.ingest.models import Chapter, Document, Segment

        return Document(
            title="測試",
            source_lang="ja",
            target_lang="zh",
            fmt="text",
            chapters=[
                Chapter(
                    index=0,
                    title="第一章",
                    segments=[
                        Segment(index=0, source="第 1 段。"),
                        Segment(index=1, source="   "),  # 空段（text_segments 過濾掉）
                        Segment(index=2, source="第 3 段。"),
                    ],
                )
            ],
        )

    def _run_with_fake_mtl(self, doc):
        mtl_pipe = _fake_pipe({"tok/fine": ["第", "1"], "pos/npcmj": ["NN", "CD"], "ner": []})
        runner = HanLPRunner("ja")
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {self.JA_MTL: mtl_pipe}, clear=True):
            with tempfile.TemporaryDirectory() as d:
                store = RunStore(os.path.join(d, "state", "book"))
                runner.run_document(doc.chapters, store)
                data = store.load_nlp_chapter(0)
                self.assertIsNotNone(data)
                assert data is not None
                return store, data

    def test_sidecar_without_schema_version_and_source_lang(self):
        """T05：sidecar 不再寫 schema_version / source_lang；digest/analyzer 保留。"""
        doc = self._doc_with_empty_segment()
        store, data = self._run_with_fake_mtl(doc)
        self.assertNotIn("schema_version", data)
        self.assertNotIn("source_lang", data)
        self.assertEqual(data["analyzer_id"], self.JA_MTL)
        # digest 語意不變（source_chapter_digest 仍依 text_segments 過濾後序）
        self.assertEqual(data["source_digest"], source_chapter_digest(doc.chapters[0]))

    def test_sidecar_segments_isomorphic_with_chapter(self):
        """T05 index 同構：sidecar segments 與 chapter.segments 同長同序同 index。"""
        doc = self._doc_with_empty_segment()
        _, data = self._run_with_fake_mtl(doc)
        chapter_segments = doc.chapters[0].segments
        sidecar_segments = data["segments"]
        self.assertEqual(len(sidecar_segments), len(chapter_segments))
        self.assertEqual(
            [seg["index"] for seg in sidecar_segments],
            [seg.index for seg in chapter_segments],
        )

    def test_empty_segment_entry_produced(self):
        """空段也產條目（tok/pos/ner 空、sentences 缺省），不跳過（維持同構）。"""
        doc = self._doc_with_empty_segment()
        _, data = self._run_with_fake_mtl(doc)
        seg_by_index = {seg["index"]: seg for seg in data["segments"]}
        empty = seg_by_index[1]
        self.assertEqual(empty["tok"], [])
        self.assertEqual(empty["pos"], [])
        self.assertEqual(empty["ner"], [])
        self.assertNotIn("sentences", empty)
        # 非空段正常標註
        self.assertTrue(seg_by_index[0]["tok"])
        self.assertTrue(seg_by_index[2]["tok"])


if __name__ == "__main__":
    unittest.main()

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
    NLP_SCHEMA_VERSION,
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


def _fake_pipe(result: dict):
    """返回一個直接回傳固定 raw dict 的偽模型管線。"""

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
        """sidecar 校驗：schema_version/digest/analyzer_id 全匹配才有效。"""
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            store.save_nlp_chapter(
                0,
                {
                    "chapter": 0,
                    "schema_version": NLP_SCHEMA_VERSION,
                    "source_digest": "abc123",
                    "analyzer_id": "stub-zh",
                    "lexical_evidence": {"nouns": []},
                },
            )
            # 全匹配 → 有效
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
            # schema_version 不符 → 無效
            data = store.load_nlp_chapter(0)
            assert data is not None
            data["schema_version"] = 999
            store.save_nlp_chapter(0, data)
            self.assertFalse(
                store.nlp_chapter_is_valid(0, source_digest="abc123", analyzer_id="stub-zh")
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
            def __init__(self, source_lang, nlp_config=None):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, doc, store, progress=None):
                chapters = doc.chapters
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
                            "source_lang": self.source_lang,
                            "analyzer_id": self.analyzer_id,
                            "schema_version": NLP_SCHEMA_VERSION,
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
            self.assertEqual(data["source_lang"], "ja")
            self.assertEqual(data["schema_version"], NLP_SCHEMA_VERSION)
            self.assertIn("source_digest", data)
            self.assertIn("analyzer_id", data)
            events = open(store.event_log_path, encoding="utf-8").read()
            self.assertIn("nlp_parse_completed", events)

    def test_prepare_nlp_resume_when_missing(self):
        """已 prepared 書（無 nlp/）跑 prepare --nlp → 產出 nlp 檔案。"""
        from tests.sample_data import write_sample_txt

        class StubRunner:
            def __init__(self, source_lang, nlp_config=None):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, doc, store, progress=None):
                chapters = doc.chapters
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
                            "source_lang": self.source_lang,
                            "analyzer_id": self.analyzer_id,
                            "schema_version": NLP_SCHEMA_VERSION,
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
            def __init__(self, source_lang, nlp_config=None):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, doc, store, progress=None):
                chapters = doc.chapters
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
                            "source_lang": self.source_lang,
                            "analyzer_id": self.analyzer_id,
                            "schema_version": NLP_SCHEMA_VERSION,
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
            def __init__(self, source_lang, nlp_config=None):
                self.source_lang = source_lang

            @property
            def analyzer_id(self):
                return f"stub-{self.source_lang}"

            def run_document(self, doc, store, progress=None):
                chapters = doc.chapters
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
                            "source_lang": self.source_lang,
                            "analyzer_id": self.analyzer_id,
                            "schema_version": NLP_SCHEMA_VERSION,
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
            def __init__(self, source_lang, nlp_config=None):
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
            def load(model_name):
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
            Orchestrator(cfg, client=FakeClient())._run_nlp_annotate(
                SimpleNamespace(source_lang="zh"), store, None
            )

    def test_token_eos_yes_enables_eos(self):
        """token_eos: yes → eos_enabled True，EOS 模型名可讀。"""
        cfg = NlpConfig(token_eos="yes")
        runner = HanLPRunner("zh", nlp_config=cfg)

        self.assertTrue(runner.eos_enabled)
        self.assertEqual(runner.eos_model_name, "UD_CTB_EOS_MUL")

    def test_token_eos_auto_disables_eos(self):
        cfg = NlpConfig(token_eos="auto")
        runner = HanLPRunner("zh", nlp_config=cfg)
        self.assertFalse(runner.eos_enabled)
        self.assertIsNone(runner.eos_model_name)

    def test_token_eos_yes_ja_no_eos_model(self):
        """ja 無預設 EOS 模型 → eos_model_name 為 None。"""
        cfg = NlpConfig(token_eos="yes")
        runner = HanLPRunner("ja", nlp_config=cfg)
        self.assertTrue(runner.eos_enabled)
        self.assertIsNone(runner.eos_model_name)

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
        self.assertEqual(analyzer_id_for("zh", cfg), override)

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


if __name__ == "__main__":
    unittest.main()

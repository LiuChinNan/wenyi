"""NLP 標註與 extractor 注入測試（離線，不依賴 hanlp/torch）。

覆盖：RunStore nlp 存檔、HanLPRunner 聚合/語言防呆（模型用快取替身）、
prepare --nlp 接線、extractor 注入與空值 byte 相同退化。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from trans_novel.config import Config
from trans_novel.glossary.extractor import (
    GlossaryExtractor,
    render_nlp_annotations,
)
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp.errors import UnsupportedLanguageError
from trans_novel.nlp.runner import HanLPRunner
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore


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
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {"zh": _fake_pipe(raw)}):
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
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {"ja": _fake_pipe(raw)}):
            runner = HanLPRunner("ja")
            parsed = runner.parse_segment("おっぱいを")
            self.assertEqual(parsed["tok"], ["おっぱい", "を"])
            self.assertEqual(parsed["pos"], ["N", "P"])
            self.assertEqual(parsed["ner"], [])

    def test_bcp47_language_code_uses_matching_model(self):
        raw = {"tok/fine": ["肉棒"], "pos/ctb": ["NN"], "ner/msra": []}
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {"zh": _fake_pipe(raw)}):
            runner = HanLPRunner("zh-Hans")
            self.assertEqual(runner.source_lang, "zh")
            self.assertEqual(runner.parse_segment("肉棒")["tok"], ["肉棒"])

    def test_parse_segment_empty_skips_model(self):
        with patch.dict("trans_novel.nlp.runner._PIPE_CACHE", {"zh": None}):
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
            def __init__(self, source_lang):
                self.source_lang = source_lang

            def run_document(self, doc, store, progress=None):
                for chapter in doc.chapters:
                    store.save_nlp_chapter(
                        chapter.index,
                        {
                            "chapter": chapter.index,
                            "source_lang": self.source_lang,
                            "lexical_evidence": {"nouns": [], "entities": []},
                            "segments": [],
                        },
                    )
                return {"chapters": len(doc.chapters), "segments": 0}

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
            events = open(store.event_log_path, encoding="utf-8").read()
            self.assertIn("nlp_parse_completed", events)

    def test_prepare_without_nlp_writes_no_files(self):
        from tests.sample_data import write_sample_txt

        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), source="ja")
            store = Orchestrator(cfg, client=FakeClient()).prepare(txt)
            self.assertFalse(os.path.exists(store.nlp_dir))

    def test_prepare_nlp_unsupported_language_skips(self):
        from tests.sample_data import write_sample_txt

        class StubRunner:
            def __init__(self, source_lang):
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
                "nouns": [{"surface": "肉棒", "occurrence_count": 3}, {"surface": "乳峰", "occurrence_count": 2}],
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


if __name__ == "__main__":
    unittest.main()

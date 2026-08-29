"""render_source_annotations 的單元測試（T09）。"""

from __future__ import annotations

import unittest

from trans_novel.nlp.annotations import render_source_annotations


class TestRenderSourceAnnotations(unittest.TestCase):
    def test_empty_input_returns_empty(self):
        self.assertEqual(render_source_annotations([]), "")

    def test_single_segment_no_ner(self):
        segs = [{"index": 0, "tok": ["私", "は"], "pos": ["N", "P"], "ner": []}]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0: 私/N は/P")

    def test_multiple_segments(self):
        segs = [
            {"index": 0, "tok": ["私", "は"], "pos": ["N", "P"], "ner": []},
            {"index": 1, "tok": ["猫"], "pos": ["N"], "ner": [["猫", "PERSON", 0, 1]]},
        ]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0: 私/N は/P\n1: 猫/N [猫/PERSON]")

    def test_no_ner_omits_bracket(self):
        segs = [
            {"index": 0, "tok": ["今日"], "pos": ["NT"], "ner": []},
        ]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0: 今日/NT")

    def test_empty_tok_pos(self):
        segs = [{"index": 0, "tok": [], "pos": [], "ner": []}]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0:")

    def test_missing_keys_defaults_to_empty(self):
        segs = [{"index": 0}]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0:")

    def test_ner_with_multiple_spans(self):
        segs = [
            {
                "index": 0,
                "tok": ["田中"],
                "pos": ["NR"],
                "ner": [["田中", "PERSON", 0, 2], ["東京", "LOCATION", 2, 4]],
            }
        ]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0: 田中/NR [田中/PERSON, 東京/LOCATION]")

    def test_ner_span_without_surface_skipped(self):
        segs = [
            {
                "index": 0,
                "tok": ["田中"],
                "pos": ["NR"],
                "ner": [["田中", "PERSON", 0, 2], [None, "LOCATION", 2, 4]],
            }
        ]
        result = render_source_annotations(segs)
        self.assertEqual(result, "0: 田中/NR [田中/PERSON]")


if __name__ == "__main__":
    unittest.main()

"""TDD：ner_candidates.csv 升 NER reviewed SSOT（机制 B 直取）。

主上裁示：csv 直接当实体源（不经 lexical_evidence 候选池）。
测试覆盖 ledger 层 csv reader / 聚合 / scope，以及 split/aggregate 签名改。
"""

import os
import tempfile
import unittest

from trans_novel.nlp import ledger


def _csv_text(header=True, rows=()):
    lines = []
    if header:
        lines.append("chapter,segment,occurrence,surface,label,reviewed,extra")
    lines.extend(rows)
    return "\n".join(lines) + "\n"


class TestReadNerCandidatesCsv(unittest.TestCase):
    def test_missing_file_returns_empty(self):
        out = ledger.read_ner_candidates_csv("/nonexistent/path/ner_candidates.csv")
        self.assertEqual(out, [])

    def test_parses_seven_columns(self):
        text = _csv_text(rows=[
            "4,199,1,羽根田,PERSON:FEMALE,true,全名為羽根田あやめ",
            "4,335,1,羽根田,PERSON:FEMALE,true,",
        ])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ner_candidates.csv")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            rows = ledger.read_ner_candidates_csv(p)
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual(r["chapter"], 4)
        self.assertEqual(r["segment"], 199)
        self.assertEqual(r["occurrence"], 1)
        self.assertEqual(r["surface"], "羽根田")
        self.assertEqual(r["label"], "PERSON:FEMALE")
        self.assertTrue(r["reviewed"])
        self.assertEqual(r["extra"], "全名為羽根田あやめ")

    def test_reviewed_bool_variants(self):
        text = _csv_text(rows=[
            "1,1,1,甲,ORG,true,",
            "1,2,1,乙,ORG,false,",
            "1,3,1,丙,ORG,1,",
            "1,4,1,丁,ORG,0,",
        ])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ner_candidates.csv")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            rows = ledger.read_ner_candidates_csv(p)
        flags = {r["surface"]: r["reviewed"] for r in rows}
        self.assertEqual(flags, {"甲": True, "乙": False, "丙": True, "丁": False})

    def test_malformed_rows_skipped(self):
        # 缺 surface 行 + 空行 + 非 int chapter（均跳过）；合法行保留
        text = _csv_text(rows=[
            "4,199,1,,PERSON,true,",  # 缺 surface → 跳过
            "x,1,1,己,ORG,true,",       # chapter 非 int → 跳过
            "1,4,1,戊,ORG,true,",       # 合法 → 保留
        ])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ner_candidates.csv")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            rows = ledger.read_ner_candidates_csv(p)
        self.assertEqual([r["surface"] for r in rows], ["戊"])


class TestReviewedSurfacesFromCsv(unittest.TestCase):
    def _rows(self):
        return [
            {"chapter": 4, "segment": 199, "occurrence": 1, "surface": "羽根田", "label": "PERSON", "reviewed": True, "extra": ""},
            {"chapter": 4, "segment": 335, "occurrence": 1, "surface": "秀一", "label": "PERSON", "reviewed": False, "extra": ""},
            {"chapter": 5, "segment": 1, "occurrence": 1, "surface": "美佳", "label": "PERSON", "reviewed": True, "extra": ""},
        ]

    def test_all_scope(self):
        s = ledger.reviewed_surfaces_from_csv(self._rows(), scope="all")
        self.assertEqual(s, {"羽根田", "美佳"})

    def test_chapter_scope_filters_by_chapter(self):
        s = ledger.reviewed_surfaces_from_csv(self._rows(), scope="chapter", chapter=4)
        self.assertEqual(s, {"羽根田"})

    def test_chapter_scope_no_chapter_arg(self):
        # 无 chapter 时 chapter scope 退化为全量（调用方保证传 chapter）
        s = ledger.reviewed_surfaces_from_csv(self._rows(), scope="chapter")
        self.assertEqual(s, {"羽根田", "美佳"})


class TestNerEntitiesFromCsv(unittest.TestCase):
    def _rows(self):
        return [
            {"chapter": 4, "segment": 199, "occurrence": 1, "surface": "羽根田", "label": "PERSON:FEMALE", "reviewed": True, "extra": ""},
            {"chapter": 4, "segment": 335, "occurrence": 1, "surface": "羽根田", "label": "PERSON:FEMALE", "reviewed": True, "extra": ""},
            {"chapter": 4, "segment": 1, "occurrence": 1, "surface": "秀一", "label": "PERSON", "reviewed": False, "extra": ""},
            {"chapter": 5, "segment": 1, "occurrence": 1, "surface": "美佳", "label": "PERSON", "reviewed": True, "extra": ""},
        ]

    def test_all_scope_aggregates(self):
        out = ledger.ner_entities_from_csv(self._rows(), scope="all")
        rev = {e["surface"]: e for e in out["entities_reviewed"]}
        self.assertEqual(set(rev), {"羽根田", "美佳"})
        self.assertEqual(rev["羽根田"]["occurrence_count"], 2)
        self.assertEqual(rev["羽根田"]["label"], "PERSON:FEMALE")
        # noreview
        norev = {e["surface"]: e for e in out["entities_noreview"]}
        self.assertEqual(set(norev), {"秀一"})

    def test_chapter_scope_only_current_chapter(self):
        out = ledger.ner_entities_from_csv(self._rows(), scope="chapter", chapter=4)
        rev = {e["surface"]: e for e in out["entities_reviewed"]}
        self.assertEqual(set(rev), {"羽根田"})
        self.assertEqual(rev["羽根田"]["occurrence_count"], 2)
        # 美佳在 ch5，被 chapter scope 过滤掉
        self.assertNotIn("美佳", rev)

    def test_label_first_seen_wins(self):
        rows = [
            {"chapter": 1, "segment": 1, "occurrence": 1, "surface": "甲", "label": "PERSON", "reviewed": True, "extra": ""},
            {"chapter": 1, "segment": 2, "occurrence": 1, "surface": "甲", "label": "ORG", "reviewed": True, "extra": ""},
        ]
        out = ledger.ner_entities_from_csv(rows, scope="all")
        rev = {e["surface"]: e for e in out["entities_reviewed"]}
        self.assertEqual(rev["甲"]["label"], "PERSON")


if __name__ == "__main__":
    unittest.main()

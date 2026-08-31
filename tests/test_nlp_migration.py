"""T06 Legacy NER migration 測試（契約 5.1，2026-08-13 主上裁示）。

覆蓋（implement 交付物）：
- N-gram 重建：2 prefix + target；prefix < 2 → target + 2 suffix；
  兩者皆不足 → fail-fast（不產 target-only，防同詞異義全書誤覆寫）；
  多 token target 的 B/I/E 邊界
- target 配對不猜：只比連續相鄰 token（``"".join`` 還原源文，實錘
  test_nlp_real.py flat_tok 同款）；非連續拼接不命中
- sidecar segment 以 ``index`` 值配對（T05 同構，禁用數組位置）
- fail-fast 四種缺出處路徑：sidecar 缺 / segment 缺 / target 對不上 /
  entry 無 occurrences → ``invalid_corrections:
  legacy_entries_requires_manual_migration``
- migration 清單：只處理 kind=ner（pos 條目屬人工結構 B 搬遷）、去重、
  跨章 occurrences
- 候選落檔 + merge（``upsert_ner_dict_tag`` 語意）+ 端到端
  ``_resolve_ner_dict_state`` 消費（dict identity 非空、注入端零改動）
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp import ledger, migration
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore

_FAILFAST_CODE = "invalid_corrections:legacy_entries_requires_manual_migration"


def _entry(**overrides) -> dict:
    """舊 v12 NER entry 形狀（fixture 同 tests/test_corrections.py:234-249）。"""
    base = {
        "kind": "ner",
        "target": "秀一くん",
        "to": "PERSON",
        "from": None,
        "occurrences": [{"chapter": 0, "text_index": 0, "segment_index": 0, "token": 2}],
        "scope": "local",
        "confidence": 0.88,
        "comment": "人名",
        "source": "review-nlp",
        "updated_at": "2026-08-12T10:00:00+08:00",
    }
    base.update(overrides)
    return base


def _segment(index: int, tok: list[str], pos=None, ner=None) -> dict:
    return {"index": index, "tok": tok, "pos": pos or [], "ner": ner or []}


def _sidecar(chapter: int = 0, segments=None) -> dict:
    return {
        "chapter": chapter,
        "analyzer_id": "mtl|dict:abc",
        "source_digest": "d" * 64,
        "segments": segments or [],
        "lexical_evidence": {"nouns": [], "entities": []},
    }


def _store(tmp: str) -> RunStore:
    """建一個 temp 目錄上的 RunStore（chapters/ 自動建立）。"""
    return RunStore(os.path.join(tmp, "state"), create=True)


def _cfg(state_dir: str) -> Config:
    """測試用最小配置（ja→zh、fake provider；同 test_nlp_digest._cfg）。"""
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "segment": {"max_chars_per_batch": 100_000},
            "pipeline": {
                "book_understanding": False,
                "rolling_context_segments": 2,
                "review": False,
                "polish": False,
                "backtranslate_sample": 0.0,
                "consistency_qa": False,
            },
            "paths": {"state_dir": state_dir},
        }
    )


class TestTargetSpanLen(unittest.TestCase):
    """target 在 sidecar token 序列的連續跨度（不猜：只比連續相鄰 token）。"""

    TOKENS = ["前1", "前2", "秀一くん", "後1", "後2"]

    def test_single_token_target(self):
        self.assertEqual(migration.target_span_len(self.TOKENS, 2, "秀一くん"), 1)

    def test_multi_token_target(self):
        tokens = ["前1", "前2", "東京", "大学", "後1"]
        self.assertEqual(migration.target_span_len(tokens, 2, "東京大学"), 2)

    def test_target_not_found_returns_zero(self):
        self.assertEqual(migration.target_span_len(self.TOKENS, 2, "不存在"), 0)

    def test_does_not_guess_across_gap(self):
        """非連續拼接即使字元等價也不命中（空想不參與決策）。"""
        tokens = ["a", "x", "b"]
        self.assertEqual(migration.target_span_len(tokens, 0, "ab"), 0)

    def test_token_out_of_range_returns_zero(self):
        self.assertEqual(migration.target_span_len(self.TOKENS, 99, "秀一くん"), 0)
        self.assertEqual(migration.target_span_len(self.TOKENS, -1, "秀一くん"), 0)


class TestBuildNgram(unittest.TestCase):
    """N-gram 重建：2 prefix + target；prefix < 2 → target + 2 suffix。"""

    TOKENS = ["前1", "前2", "秀一くん", "後1", "後2"]

    def test_two_prefix_form(self):
        ngram = migration.build_ngram(self.TOKENS, 2, 1, "PERSON")
        self.assertEqual(ngram["tokens"], ["前1", "前2", "秀一くん"])
        self.assertEqual(ngram["tags"], ["O", "O", "S-PERSON"])

    def test_prefix_insufficient_uses_suffix(self):
        """段首（token=0，無 prefix）→ target + 2 suffix。"""
        tokens = ["秀一くん", "後1", "後2", "後3", "後4"]
        ngram = migration.build_ngram(tokens, 0, 1, "PERSON")
        self.assertEqual(ngram["tokens"], ["秀一くん", "後1", "後2"])
        self.assertEqual(ngram["tags"], ["S-PERSON", "O", "O"])

    def test_prefix_one_uses_suffix(self):
        """token=1 只有 1 個 prefix（不足 2）→ 仍走 suffix 形式。"""
        tokens = ["前1", "秀一くん", "後1", "後2", "後3"]
        ngram = migration.build_ngram(tokens, 1, 1, "PERSON")
        self.assertEqual(ngram["tokens"], ["秀一くん", "後1", "後2"])
        self.assertEqual(ngram["tags"], ["S-PERSON", "O", "O"])

    def test_insufficient_context_fails_fast(self):
        """缺兩側 context 不產 target-only key，避免同詞異義全域覆寫。"""
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.build_ngram(["秀一くん"], 0, 1, "PERSON")

    def test_multi_token_bmeso_boundaries(self):
        """多 token target 的 B/I/E 邊界：2 → B/E；3 → B/I/E；4 → B/I/I/E。"""
        tokens = ["前1", "前2", "東京", "大学", "後1"]
        ngram = migration.build_ngram(tokens, 2, 2, "ORGANIZATION")
        self.assertEqual(ngram["tokens"], ["前1", "前2", "東京", "大学"])
        self.assertEqual(ngram["tags"], ["O", "O", "B-ORGANIZATION", "E-ORGANIZATION"])
        ngram3 = migration.build_ngram(["a", "b", "x", "y", "z", "c"], 2, 3, "PERSON")
        self.assertEqual(ngram3["tags"], ["O", "O", "B-PERSON", "I-PERSON", "E-PERSON"])
        ngram4 = migration.build_ngram(["a", "b", "x", "y", "z", "w", "c"], 2, 4, "PERSON")
        self.assertEqual(
            ngram4["tags"],
            ["O", "O", "B-PERSON", "I-PERSON", "I-PERSON", "E-PERSON"],
        )


class TestOccurrenceToCandidate(unittest.TestCase):
    """單一 occurrence → 候選（含 review provenance）；缺出處 fail-fast。"""

    def _sc(self):
        return _sidecar(
            segments=[
                _segment(0, ["前1", "前2", "秀一くん", "後1", "後2"]),
                _segment(1, [], [], []),  # 空段（T05 同構：佔位置不佔 text_index）
            ]
        )

    def test_candidate_with_provenance(self):
        sidecar = self._sc()
        candidate = migration.occurrence_to_candidate(_entry(), _entry()["occurrences"][0], sidecar)
        self.assertEqual(candidate["tokens"], ["前1", "前2", "秀一くん"])
        self.assertEqual(candidate["tags"], ["O", "O", "S-PERSON"])
        self.assertEqual(candidate["target"], "秀一くん")
        self.assertEqual(candidate["to"], "PERSON")
        self.assertEqual(
            candidate["occurrence"],
            {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 2},
        )

    def test_segment_lookup_by_index_value(self):
        """T05 同構：以 index 值配對，禁用數組位置（空段前後順序無關）。"""
        sidecar = _sidecar(
            segments=[
                _segment(5, ["a"]),
                _segment(0, ["前1", "前2", "秀一くん", "後1", "後2"]),
            ]
        )
        candidate = migration.occurrence_to_candidate(_entry(), _entry()["occurrences"][0], sidecar)
        self.assertEqual(candidate["tokens"], ["前1", "前2", "秀一くん"])

    def test_segment_missing_fails_fast(self):
        sidecar = self._sc()
        occ = {"chapter": 0, "text_index": 0, "segment_index": 9, "token": 2}
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.occurrence_to_candidate(_entry(), occ, sidecar)

    def test_target_mismatch_fails_fast(self):
        sidecar = self._sc()
        occ = {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 0}
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.occurrence_to_candidate(_entry(target="不存在"), occ, sidecar)

    def test_missing_to_label_fails_fast(self):
        sidecar = self._sc()
        occ = _entry()["occurrences"][0]
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.occurrence_to_candidate(_entry(to=None), occ, sidecar)

    def test_invalid_occurrence_fails_fast(self):
        sidecar = self._sc()
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.occurrence_to_candidate(
                _entry(), {"chapter": "x", "text_index": 0, "segment_index": 0, "token": 2}, sidecar
            )


class TestEntryToCandidates(unittest.TestCase):
    """單一 entry 逐 occurrence 產候選（去重）。"""

    def test_multiple_occurrences_produce_candidates(self):
        entry = _entry(
            occurrences=[
                {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 2},
                {"chapter": 0, "text_index": 1, "segment_index": 1, "token": 2},
            ]
        )
        sidecar = _sidecar(
            segments=[
                _segment(0, ["前1", "前2", "秀一くん", "後1", "後2"]),
                _segment(1, ["他1", "他2", "秀一くん", "他4", "他5"]),
            ]
        )
        candidates = migration.entry_to_candidates(entry, sidecar)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["tokens"], ["前1", "前2", "秀一くん"])
        self.assertEqual(candidates[1]["tokens"], ["他1", "他2", "秀一くん"])

    def test_duplicate_occurrences_dedup_keep_first(self):
        entry = _entry(
            occurrences=[
                {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 2},
                {"chapter": 0, "text_index": 1, "segment_index": 1, "token": 2},
            ]
        )
        sidecar = _sidecar(
            segments=[
                _segment(0, ["前1", "前2", "秀一くん", "後1", "後2"]),
                _segment(1, ["前1", "前2", "秀一くん", "後1", "後2"]),
            ]
        )
        candidates = migration.entry_to_candidates(entry, sidecar)
        self.assertEqual(len(candidates), 1)

    def test_entry_without_occurrences_fails_fast(self):
        sidecar = _sidecar(segments=[_segment(0, ["a"])])
        with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
            migration.entry_to_candidates(_entry(occurrences=[]), sidecar)


class TestReadMigrationList(unittest.TestCase):
    """遷移清單讀取與形狀校驗。"""

    def _write(self, d: str, data) -> str:
        path = os.path.join(d, "nlp", ledger.LEGACY_NER_MIGRATION_FILE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def test_reads_entries(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write(d, {"entries": [_entry()]})
            self.assertEqual(len(migration.read_migration_list(path)), 1)

    def test_missing_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(migration.read_migration_list(os.path.join(d, "absent.json")), [])

    def test_not_object_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write(d, ["not", "dict"])
            with self.assertRaisesRegex(ValueError, "invalid_legacy_ner_migration"):
                migration.read_migration_list(path)

    def test_entries_not_list_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write(d, {"entries": {"a": 1}})
            with self.assertRaisesRegex(ValueError, "invalid_legacy_ner_migration"):
                migration.read_migration_list(path)


class TestBuildCandidates(unittest.TestCase):
    """driver：讀清單 → 逐 NER entry 重建（sidecar 缺 / 跨章 / 去重 / pos 過濾）。"""

    def _write_list(self, store: RunStore, entries: list[dict]) -> str:
        path = os.path.join(store.nlp_dir, ledger.LEGACY_NER_MIGRATION_FILE)
        os.makedirs(store.nlp_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"entries": entries}, f, ensure_ascii=False)
        return path

    def test_builds_candidates_from_list(self):
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            store.save_nlp_chapter(
                0,
                _sidecar(segments=[_segment(0, ["前1", "前2", "秀一くん", "後1", "後2"])]),
            )
            self._write_list(store, [_entry()])
            candidates = migration.build_candidates(store)
            self.assertEqual(len(candidates), 1)
            self.assertEqual(candidates[0]["tokens"], ["前1", "前2", "秀一くん"])
            self.assertEqual(candidates[0]["tags"], ["O", "O", "S-PERSON"])

    def test_skips_pos_entries(self):
        """清單含 pos entry → 跳過（屬人工結構 B 搬遷），只產 NER 候選。"""
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            store.save_nlp_chapter(
                0,
                _sidecar(segments=[_segment(0, ["前1", "前2", "秀一くん", "後1", "後2"])]),
            )
            self._write_list(store, [_entry(kind="pos"), _entry()])
            candidates = migration.build_candidates(store)
            self.assertEqual(len(candidates), 1)
            self.assertEqual(candidates[0]["to"], "PERSON")

    def test_occurrences_across_chapters(self):
        """entry 的 occurrences 跨章 → 依 occurrence.chapter 載入各自 sidecar。"""
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            store.save_nlp_chapter(
                0,
                _sidecar(chapter=0, segments=[_segment(0, ["前1", "前2", "秀一くん", "後1"])]),
            )
            store.save_nlp_chapter(
                1,
                _sidecar(chapter=1, segments=[_segment(0, ["他1", "他2", "秀一くん", "他4"])]),
            )
            entry = _entry(
                occurrences=[
                    {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 2},
                    {"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2},
                ]
            )
            self._write_list(store, [entry])
            candidates = migration.build_candidates(store)
            self.assertEqual(len(candidates), 2)
            self.assertEqual(candidates[0]["tokens"], ["前1", "前2", "秀一くん"])
            self.assertEqual(candidates[1]["tokens"], ["他1", "他2", "秀一くん"])
            self.assertEqual(candidates[0]["occurrence"]["chapter"], 0)
            self.assertEqual(candidates[1]["occurrence"]["chapter"], 1)

    def test_sidecar_missing_fails_fast(self):
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            self._write_list(store, [_entry()])
            with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
                migration.build_candidates(store)

    def test_segment_missing_fails_fast(self):
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            store.save_nlp_chapter(0, _sidecar(segments=[_segment(1, ["a"])]))
            self._write_list(store, [_entry()])
            with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
                migration.build_candidates(store)

    def test_global_dedup_across_entries(self):
        """不同 entry 產出相同 (tokens, tags) → 全清單去重保留首見。"""
        with tempfile.TemporaryDirectory() as d:
            store = _store(d)
            store.save_nlp_chapter(
                0,
                _sidecar(segments=[_segment(0, ["前1", "前2", "秀一くん", "後1", "後2"])]),
            )
            self._write_list(
                store,
                [
                    _entry(),
                    _entry(target="秀一くん", to="PERSON"),
                    # 不同 target（token 1）→ 不同候選（驗證去重不過度）
                    _entry(
                        target="前2",
                        to="PERSON",
                        occurrences=[
                            {"chapter": 0, "text_index": 0, "segment_index": 0, "token": 1}
                        ],
                    ),
                ],
            )
            candidates = migration.build_candidates(store)
            tokens = [tuple(c["tokens"]) for c in candidates]
            self.assertEqual(len(tokens), len(set(tokens)))


class TestWriteCandidates(unittest.TestCase):
    """候選落檔（人工 review 入口，``{"entries": [...]}`` 原子寫）。"""

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, migration.CANDIDATES_FILE)
            candidates = [
                {
                    "tokens": ["前1", "前2", "秀一くん"],
                    "tags": ["O", "O", "S-PERSON"],
                    "target": "秀一くん",
                    "to": "PERSON",
                    "occurrence": {
                        "chapter": 0,
                        "text_index": 0,
                        "segment_index": 0,
                        "token": 2,
                    },
                }
            ]
            migration.write_candidates(path, candidates)
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["entries"], candidates)


class TestMergeCandidates(unittest.TestCase):
    """人工 review 通過後 merge 進 corrections（upsert_ner_dict_tag 語意）。"""

    def test_merge_writes_and_increments_revision(self):
        corrections = ledger.empty_corrections()
        candidates = [
            {"tokens": ["前1", "前2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]},
            {"tokens": ["他1", "他2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]},
        ]
        statuses = migration.merge_candidates(corrections, candidates)
        self.assertEqual(statuses, ["written", "written"])
        self.assertEqual(corrections["revision"], 2)
        self.assertEqual(len(corrections["ner_dict_tags"]), 2)

    def test_merge_unchanged_and_conflict(self):
        corrections = ledger.empty_corrections()
        corrections["ner_dict_tags"].append(
            {"tokens": ["前1", "前2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]}
        )
        corrections["ner_dict_tags"].append(
            {"tokens": ["他1", "他2", "秀一くん"], "tags": ["O", "O", "S-LOCATION"]}
        )
        candidates = [
            {"tokens": ["前1", "前2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]},
            {"tokens": ["他1", "他2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]},
            {"tokens": ["新1", "新2", "新3"], "tags": ["O", "O", "S-PERSON"]},
        ]
        statuses = migration.merge_candidates(corrections, candidates)
        # unchanged / conflict（保留既有 S-LOCATION）/ written
        self.assertEqual(statuses, ["unchanged", "conflict", "written"])
        self.assertEqual(corrections["revision"], 1)
        tags_by_key = {
            tuple(item["tokens"]): tuple(item["tags"]) for item in corrections["ner_dict_tags"]
        }
        self.assertEqual(tags_by_key[("他1", "他2", "秀一くん")], ("O", "O", "S-LOCATION"))

    def test_merge_invalid_candidate_rejected(self):
        corrections = ledger.empty_corrections()
        with self.assertRaisesRegex(ValueError, "invalid_ner_dict_tags"):
            migration.merge_candidates(corrections, [{"tokens": [], "tags": []}])


class TestEndToEnd(unittest.TestCase):
    """migration → merge → write_corrections → ``_resolve_ner_dict_state`` 消費。"""

    def test_resolve_ner_dict_state_sees_migrated_tags(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            store = orch.prepare(txt)

            store.save_nlp_chapter(
                0,
                _sidecar(
                    chapter=0,
                    segments=[
                        _segment(0, ["前1", "前2", "秀一くん", "後1", "後2"]),
                    ],
                ),
            )
            # 模擬 T05：舊 v12 corrections 帶 entries → load fail-fast + 落清單
            legacy_path = store.nlp_corrections_path
            with open(legacy_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"schema_version": 1, "revision": 7, "refined": {}, "entries": [_entry()]},
                    f,
                    ensure_ascii=False,
                )
            with self.assertRaisesRegex(ValueError, _FAILFAST_CODE):
                ledger.load_corrections(legacy_path)

            # T06：讀清單 + sidecar 重建候選 → 人工 review → merge → 落盤
            candidates = migration.build_candidates(store)
            self.assertEqual(len(candidates), 1)
            corrections = ledger.empty_corrections()
            statuses = migration.merge_candidates(corrections, candidates)
            self.assertEqual(statuses, ["written"])
            ledger.write_corrections(legacy_path, corrections)

            # 注入端零改動：_resolve_ner_dict_state 直接見到遷移後 dict_tags
            dict_tags, _tok, _pos, dict_identity, _ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(dict_tags[("前1", "前2", "秀一くん")], ("O", "O", "S-PERSON"))
            self.assertTrue(dict_identity, "dict identity 非空（失效鏈起點可計算）")


if __name__ == "__main__":
    unittest.main()

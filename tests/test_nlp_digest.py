"""T04 REDESIGN：nlp_digest per-stance 翻譯輸入戳記測試（離線，不依賴 hanlp）。

覆蓋（implement.md Step 5）：
- digest 計算：+N 窗口語意（只 +N 不 -N，主上改議）、analyzer_id 併入、
  確定性、N=0 / 預設 6 邊界、無效輸入回 None
- skip 判定：target 非空 AND digest 匹配 → 保留；不符 → 重譯窗口
- overlay 後標注變（POS corrections）→ digest 變 → 只重譯窗口
- analyzer_id 含 dict 段變 → 全章失效重譯（A 案失效鏈端到端）
- 無 sidecar → 沿用 target 續跑既有行為（退化路徑）
- runner analyzer_id 複合身分含 dict 段
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.config import Config, NlpConfig
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp import ledger
from trans_novel.nlp.digest import RENDER_VERSION, nlp_digest_for, nlp_digest_for_v2
from trans_novel.nlp.runner import HanLPRunner, analyzer_id_for
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import STATUS_PENDING, RunStore, source_chapter_digest


def _cfg(state_dir: str, n: int = 2) -> Config:
    """測試用配置：ja→zh、fake provider、可指定 rolling_context_segments。"""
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
                "rolling_context_segments": n,
                "review": False,
                "polish": False,
                "backtranslate_sample": 0.0,
                "consistency_qa": False,
            },
            "paths": {"state_dir": state_dir},
        }
    )


def _rows(n: int, tag: str = "t") -> list[dict]:
    """構造 n 段 overlay 後標注序列（tok/pos/ner）。"""
    return [{"tok": [f"{tag}{i}"], "pos": ["N"], "ner": []} for i in range(n)]


def _tr_handler(tag: str):
    """帶標記的翻譯 handler（譯文形如 ``{tag}譯{i}``），其餘走默認路由。"""

    def handler(messages, tier, json_mode):
        if "文学翻译" in messages[0]["content"]:
            n = len(re.findall(r"^\[(\d+)\]", messages[-1]["content"], re.MULTILINE))
            return json.dumps(
                {"translations": [f"{tag}译{i}" for i in range(n)]},
                ensure_ascii=False,
            )
        return routing_handler(messages, tier, json_mode)

    return handler


def _translated_para_count(calls) -> int:
    """統計送進翻譯模型的源段總數（按編號行計）。"""
    n = 0
    for c in calls:
        if "文学翻译" in c["messages"][0]["content"]:
            n += len(re.findall(r"^\[(\d+)\]", c["messages"][-1]["content"], re.MULTILINE))
    return n


def _write_sidecar(
    store: RunStore, chapter, cfg: Config, *, analyzer_id: str | None = None
) -> None:
    """寫一章 sidecar（source_digest/analyzer_id 與 config 匹配，可被消費）。"""
    aid = analyzer_id or analyzer_id_for("ja", cfg.nlp)
    segments = []
    for seg in chapter.segments:
        if seg.source.strip():
            segments.append(
                {
                    "index": seg.index,
                    "tok": [f"tok{seg.index}"],
                    "pos": ["N"],
                    "ner": [],
                }
            )
        else:
            segments.append({"index": seg.index, "tok": [], "pos": [], "ner": []})
    store.save_nlp_chapter(
        chapter.index,
        {
            "chapter": chapter.index,
            "analyzer_id": aid,
            "source_digest": source_chapter_digest(chapter),
            "segments": segments,
            "lexical_evidence": {"nouns": [], "entities": []},
        },
    )


class TestNlpDigestFunction(unittest.TestCase):
    """digest 純函數語意（implement.md Step 5 前四項）。"""

    def test_window_only_plus_n(self):
        """只 +N：改第 4 段標注 → digest[4..4+N] 變、digest[3] 不變。"""
        aid = "aid"
        rows = _rows(12)
        before = [nlp_digest_for(aid, rows, i, 2) for i in range(12)]
        changed = [dict(row, pos=["V"]) if i == 4 else row for i, row in enumerate(rows)]
        after = [nlp_digest_for(aid, changed, i, 2) for i in range(12)]
        # 窗口 [i-2..i]：i=4,5,6 的窗口含第 4 段
        self.assertNotEqual(after[4], before[4])
        self.assertNotEqual(after[5], before[5])
        self.assertNotEqual(after[6], before[6])
        # 前面（i=3 窗口 [1,2,3]）與後面（i=7 窗口 [5,6,7]）不受影響
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[7], before[7])
        self.assertEqual(after[0], before[0])

    def test_window_plus_n_default_six(self):
        """N=6（config 預設）：改第 4 段 → digest[4..10] 變、digest[3]/[11] 不變。"""
        aid = "aid"
        rows = _rows(12)
        before = [nlp_digest_for(aid, rows, i, 6) for i in range(12)]
        changed = [
            dict(row, ner=[["X", "PERSON", 0, 1]]) if i == 4 else row for i, row in enumerate(rows)
        ]
        after = [nlp_digest_for(aid, changed, i, 6) for i in range(12)]
        for i in range(4, 11):
            self.assertNotEqual(after[i], before[i], f"digest[{i}] 應變")
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[11], before[11])

    def test_analyzer_id_included(self):
        """analyzer_id 併入 digest：同一標注不同 analyzer_id → 不同 digest。"""
        rows = _rows(4)
        d1 = nlp_digest_for("mtl|eos:X", rows, 1, 2)
        d2 = nlp_digest_for("mtl|eos:X|dict:abc", rows, 1, 2)
        self.assertIsNotNone(d1)
        self.assertIsNotNone(d2)
        assert d1 is not None and d2 is not None
        self.assertNotEqual(d1, d2)

    def test_deterministic(self):
        """同輸入 → 同 digest（重算可比對）。"""
        rows = _rows(4)
        a = nlp_digest_for("aid", rows, 2, 2)
        b = nlp_digest_for("aid", rows, 2, 2)
        self.assertEqual(a, b)

    def test_n_zero_boundary(self):
        """N=0：digest[i] 只看自己；改第 4 段 → 僅 digest[4] 變。"""
        aid = "aid"
        rows = _rows(12)
        before = [nlp_digest_for(aid, rows, i, 0) for i in range(12)]
        changed = [dict(row, pos=["V"]) if i == 4 else row for i, row in enumerate(rows)]
        after = [nlp_digest_for(aid, changed, i, 0) for i in range(12)]
        self.assertNotEqual(after[4], before[4])
        for i in (3, 5, 6):
            self.assertEqual(after[i], before[i], f"digest[{i}] N=0 不應變")

    def test_none_guards(self):
        """analyzer_id 無效 / 空標注序列 → None（無戳記語意）。"""
        self.assertIsNone(nlp_digest_for(None, _rows(4), 0, 2))
        self.assertIsNone(nlp_digest_for("", _rows(4), 0, 2))
        self.assertIsNone(nlp_digest_for("aid", [], 0, 2))

    def test_first_stance_window_clamped(self):
        """i=0 窗口下限截斷（不越界）。"""
        rows = _rows(4)
        self.assertIsNotNone(nlp_digest_for("aid", rows, 0, 6))


class TestAnalyzerIdDictIdentity(unittest.TestCase):
    """runner analyzer_id 複合身分含 dict 段（T04 R3，A 案）。"""

    def test_analyzer_id_for_dict_only(self):
        """dict 啟用（EOS 停用）→ ``"<mtl>|dict:<identity>"``。"""
        cfg = NlpConfig()
        self.assertEqual(
            analyzer_id_for("ja", cfg, dict_identity="abc123"),
            "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA|dict:abc123",
        )

    def test_analyzer_id_for_empty_dict_backward_compatible(self):
        """空 dict（無修正）→ 與現況 byte 相同（既有 sidecar 不失效）。"""
        cfg = NlpConfig()
        self.assertEqual(
            analyzer_id_for("ja", cfg),
            analyzer_id_for("ja", cfg, dict_identity=None),
        )
        self.assertEqual(
            analyzer_id_for("ja", cfg, dict_identity=""),
            analyzer_id_for("ja", cfg),
        )

    def test_runner_analyzer_id_includes_dict(self):
        """HanLPRunner 複合身分含 dict 段。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), dict_identity="abc123")
        self.assertEqual(
            runner.analyzer_id,
            "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA|dict:abc123",
        )
        # 無 dict → 與現況 byte 相同
        plain = HanLPRunner("ja", nlp_config=NlpConfig())
        assert runner.analyzer_id is not None
        assert plain.analyzer_id is not None
        self.assertEqual(plain.analyzer_id, runner.analyzer_id.split("|dict:")[0])

    def test_runner_pipe_cache_key_includes_dict(self):
        """T06 契約 3 第 4 項：cache key 含 dict 段；空 dict → byte 相同。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), dict_identity="abc123")
        self.assertEqual(
            runner._pipe_cache_key(),
            "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA|dict:abc123",
        )
        plain = HanLPRunner("ja", nlp_config=NlpConfig())
        self.assertEqual(
            plain._pipe_cache_key(),
            "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
        )

    def test_analyzer_id_for_per_phase_zh(self):
        """架構 C（2026-08-15）：zh per-phase trio → ``phase:<tok>|<pos>|<ner>``。

        2026-08-17：移除段內切句 → analyzer_id 不再附 eos 段。
        """
        cfg = Config.from_dict(
            {
                "nlp": {
                    "models": {
                        "zh": {
                            "tok": "COARSE_ELECTRA_SMALL_ZH",
                            "pos": "CTB9_POS_ELECTRA_SMALL",
                            "ner": "MSRA_NER_ELECTRA_SMALL_ZH",
                        }
                    }
                }
            }
        )
        self.assertEqual(
            analyzer_id_for("zh", cfg.nlp),
            "phase:COARSE_ELECTRA_SMALL_ZH|CTB9_POS_ELECTRA_SMALL|MSRA_NER_ELECTRA_SMALL_ZH",
        )

    def test_analyzer_id_for_per_phase_null_fallback_mtl(self):
        """全 null per-phase dict → MTL 整包 fallback（analyzer_id 與 legacy 相同）。"""
        cfg = Config.from_dict({"nlp": {"models": {"ja": {"tok": None, "pos": None, "ner": None}}}})
        self.assertEqual(
            analyzer_id_for("ja", cfg.nlp),
            analyzer_id_for("ja", NlpConfig()),
        )

    def test_analyzer_id_for_per_phase_partial_null(self):
        """部分 phase 缺省（None）→ ``-`` 表示（該 phase 走 MTL fallback）。

        2026-08-17：移除段內切句 → analyzer_id 不再附 eos 段。
        """
        cfg = Config.from_dict(
            {"nlp": {"models": {"zh": {"tok": "COARSE_ELECTRA_SMALL_ZH", "pos": None, "ner": None}}}}
        )
        self.assertEqual(
            analyzer_id_for("zh", cfg.nlp),
            "phase:COARSE_ELECTRA_SMALL_ZH|-|-",
        )

    def test_phase_model_unknown_rejected(self):
        """per-phase 模型名不在白名單 → ValueError（fail-fast，不留無效 sidecar 身份）。"""
        from trans_novel.nlp.runner import _validate_phase_model_name

        with self.assertRaisesRegex(ValueError, "未知 HanLP tok 單任務模型名"):
            _validate_phase_model_name("BOGUS_MODEL", "tok")
        with self.assertRaisesRegex(ValueError, "未知 HanLP ner 單任務模型名"):
            _validate_phase_model_name("BOGUS_MODEL", "ner")
        with self.assertRaisesRegex(ValueError, "未知 phase"):
            _validate_phase_model_name("X", "srl")

    def test_runner_injects_dict_tags_to_ner_task(self):
        """T06 契約 3 第 3 項：dict_tags 注入 MTL ner task（ja 裸 ner / zh ner/...）；
        空 dict_tags 不注入；無 ner task → fail-fast ValueError（Oracle P0）。"""

        class _FakeNerTask:
            def __init__(self):
                self.dict_tags = None

        class _FakePipe:
            def __init__(self, tasks):
                self.tasks = tasks

        dict_tags = {("前詞", "秀一くん"): ("O", "S-PERSON")}
        # ja MTL：裸 "ner" task 名（runner.py 讀 raw.get("ner")）
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), dict_tags=dict_tags)
        ja_ner = _FakeNerTask()
        pipe = _FakePipe({"tok/fine": object(), "ner": ja_ner})
        runner._inject_dict_tags(pipe)
        self.assertEqual(ja_ner.dict_tags, dict_tags)
        # zh MTL："ner/msra" task 名
        zh_ner = _FakeNerTask()
        pipe_zh = _FakePipe({"tok/fine": object(), "ner/msra": zh_ner})
        runner._inject_dict_tags(pipe_zh)
        self.assertEqual(zh_ner.dict_tags, dict_tags)
        # 空 dict_tags → 不注入（與現況 byte 相同）
        plain = HanLPRunner("ja", nlp_config=NlpConfig())
        ja_ner2 = _FakeNerTask()
        plain._inject_dict_tags(_FakePipe({"ner": ja_ner2}))
        self.assertIsNone(ja_ner2.dict_tags)

    def test_runner_injects_dict_tags_fails_fast_without_ner_task(self):
        """Oracle P0：無 ner task 的 pipe → 注入必須 fail-fast（不可靜默跳過——
        analyzer_id 已含 dict 段，跳過 = sidecar 重跑但 NER 修正無效）。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), dict_tags={("秀一くん",): ("S-PERSON",)})
        with self.assertRaisesRegex(ValueError, "invalid_ner_dict_tags:no_task:no_ner_task"):
            runner._inject_dict_tags(_FakePipeNoTasks())

    def test_runner_injects_ner_blacklist(self):
        """S3：dict_blacklist 注入 MTL ner task（ja 裸 ner / zh ner/...）。"""

        class _FakeNerTask:
            def __init__(self):
                self.dict_blacklist = None

        class _FakePipe:
            def __init__(self, tasks):
                self.tasks = tasks

        blacklist = {"金华", "ＯＬ"}
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), ner_blacklist=blacklist)
        # ja MTL：裸 "ner" task 名
        ja_ner = _FakeNerTask()
        pipe = _FakePipe({"tok/fine": object(), "ner": ja_ner})
        runner._inject_ner_blacklist(pipe)
        self.assertEqual(ja_ner.dict_blacklist, blacklist)
        # zh MTL："ner/msra" task 名
        zh_ner = _FakeNerTask()
        pipe_zh = _FakePipe({"tok/fine": object(), "ner/msra": zh_ner})
        runner._inject_ner_blacklist(pipe_zh)
        self.assertEqual(zh_ner.dict_blacklist, blacklist)

    def test_runner_ner_blacklist_empty_no_inject(self):
        """空 blacklist → 不注入（與現況 byte 相同）。"""

        class _FakeNerTask:
            def __init__(self):
                self.dict_blacklist = None

        class _FakePipe:
            def __init__(self, tasks):
                self.tasks = tasks

        runner = HanLPRunner("ja", nlp_config=NlpConfig())
        ja_ner = _FakeNerTask()
        runner._inject_ner_blacklist(_FakePipe({"ner": ja_ner}))
        self.assertIsNone(ja_ner.dict_blacklist)

    def test_runner_injects_ner_blacklist_single_task_pipe(self):
        """per-phase 單任務 ner pipe（無 .tasks，pipe 本身即 ner 組件）→ 直接注入。"""

        class _FakeNerPipe:
            def __init__(self):
                self.dict_blacklist = None

        blacklist = {"金华"}
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), ner_blacklist=blacklist)
        pipe = _FakeNerPipe()
        runner._inject_ner_blacklist(pipe)
        self.assertEqual(pipe.dict_blacklist, blacklist)

    def test_runner_ner_blacklist_fails_fast_without_ner_task(self):
        """無 ner task 的 MTL pipe → fail-fast ValueError（不可靜默跳過）。"""
        runner = HanLPRunner("ja", nlp_config=NlpConfig(), ner_blacklist={"金华"})
        with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:no_task:no_ner_task"):
            runner._inject_ner_blacklist(_FakePipeNoTasks())

    def test_runner_ner_blacklist_fails_fast_ja_no_attribute(self):
        """ja MTL ner task 無 dict_blacklist 屬性 → fail-fast（hasattr 檢查，勿假設 ja 一定有）。"""

        class _FakeNoBlacklistTask:
            pass

        class _FakePipe:
            def __init__(self, tasks):
                self.tasks = tasks

        runner = HanLPRunner("ja", nlp_config=NlpConfig(), ner_blacklist={"金华"})
        pipe = _FakePipe({"ner": _FakeNoBlacklistTask()})
        with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:task_inject_failed:ner"):
            runner._inject_ner_blacklist(pipe)

    def test_runner_blacklist_derives_dict_identity(self):
        """直接建構（無 dict_identity）+ blacklist → 自動併入 ``blk:{sha256}`` 段。

        cache key 與 analyzer_id 都含 blk → 防跨書 / 跨 blacklist 的
        ``_PIPE_CACHE`` 污染（有 blacklist 與無 blacklist 的 runner
        不得共用同一 pipe）。
        """
        from trans_novel.nlp.ledger import ner_blacklist_identity

        runner = HanLPRunner("ja", nlp_config=NlpConfig(), ner_blacklist={"金华"})
        blk = f"blk:{ner_blacklist_identity({'金华'})}"
        self.assertEqual(runner._dict_identity, blk)
        self.assertEqual(
            runner._pipe_cache_key(),
            f"NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA|dict:{blk}",
        )
        assert runner.analyzer_id is not None
        self.assertIn(f"|dict:{blk}", runner.analyzer_id)
        # 無 blacklist 的 plain runner → 不同 cache key（不共用 pipe）
        plain = HanLPRunner("ja", nlp_config=NlpConfig())
        self.assertNotEqual(runner._pipe_cache_key(), plain._pipe_cache_key())
        # 已提供 dict_identity（orchestrator 路徑）→ 不重複併入
        supplied = HanLPRunner(
            "ja",
            nlp_config=NlpConfig(),
            dict_identity="abc123",
            ner_blacklist={"金华"},
        )
        self.assertEqual(supplied._dict_identity, "abc123")


class _FakePipeNoTasks:
    """無 ner task 的 pipe（模擬 MTL 缺 NER 組件）。"""

    tasks = {"tok/fine": object()}


class TestResolveNerDictState(unittest.TestCase):
    """T06 唯一注入 API：resolve_ner_dict_state（manual 覆寫 / 確定性 / 空 dict）。"""

    def _orch_store(self, d: str):
        txt = os.path.join(d, "novel.txt")
        write_sample_txt(txt)
        cfg = _cfg(os.path.join(d, "state"))
        orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
        store = orch.prepare(txt)
        return orch, store, cfg

    def test_empty_dict_state(self):
        """無 dict 修正 → 空三通道 + 空 identity（不附 dict 段、byte 相同）。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            dict_tags, tok_dict, pos_dict_tags, dict_identity, _ = orch._preparation.resolve_ner_dict_state(
                store
            )
            self.assertEqual(dict_tags, {})
            self.assertEqual(tok_dict, {})
            self.assertEqual(pos_dict_tags, {})
            self.assertEqual(dict_identity, "")

    def test_manual_overrides_generated(self):
        """manual-over-generated：相同 token tuple 衝突 → 人工白名單勝。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            corrections = ledger.empty_corrections()
            corrections["ner_dict_tags"].append(
                {"tokens": ["前詞", "秀一くん"], "tags": ["O", "S-PERSON"]}
            )
            ledger.write_corrections(store.nlp_corrections_path, corrections)
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "ner": [{"tokens": ["前詞", "秀一くん"], "tags": ["O", "S-LOCATION"]}],
                        "tok": [],
                        "pos": [],
                    },
                    f,
                    ensure_ascii=False,
                )
            dict_tags, *_ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(dict_tags[("前詞", "秀一くん")], ("O", "S-LOCATION"))

    def test_identity_deterministic_and_merges_both_sources(self):
        """identity 確定性：同內容同 identity；generated + manual 都併入。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            corrections = ledger.empty_corrections()
            corrections["ner_dict_tags"].append({"tokens": ["tokA"], "tags": ["S-PERSON"]})
            ledger.write_corrections(store.nlp_corrections_path, corrections)
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"ner": [{"tokens": ["tokB"], "tags": ["S-LOCATION"]}], "tok": [], "pos": []},
                    f,
                    ensure_ascii=False,
                )
            dt1, _, _, id1, _ = orch._preparation.resolve_ner_dict_state(store)
            dt2, _, _, id2, _ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(id1, id2)
            self.assertIn(("tokA",), dt1)
            self.assertIn(("tokB",), dt1)

    def test_identity_ignores_manual_entry_order(self):
        """identity 依 canonical sort 計算；人工重排 JSON 陣列不應觸發重標註。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            os.makedirs(store.nlp_dir, exist_ok=True)
            entries = [
                {"tokens": ["乙"], "tags": ["S-PERSON"]},
                {"tokens": ["甲"], "tags": ["S-LOCATION"]},
            ]
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump({"ner": entries, "tok": [], "pos": []}, f, ensure_ascii=False)
            first = orch._preparation.resolve_ner_dict_state(store)[3]
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump({"ner": list(reversed(entries)), "tok": [], "pos": []}, f, ensure_ascii=False)
            self.assertEqual(first, orch._preparation.resolve_ner_dict_state(store)[3])

    def test_tok_and_pos_channels_resolved(self):
        """架構 C 三通道：tok（錯切→切分）+ pos（token→tag）都經 resolve 輸出。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            os.makedirs(store.nlp_dir, exist_ok=True)
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "ner": [],
                        "tok": [{"tokens": ["羽根", "田", "ゼミ"], "split": ["羽根田", "ゼミ"]}],
                        "pos": [{"tokens": ["羽根田"], "tags": ["NPR"]}],
                    },
                    f,
                    ensure_ascii=False,
                )
            _, tok_dict, pos_dict, identity, _ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(tok_dict[("羽根", "田", "ゼミ")], ["羽根田", "ゼミ"])
            self.assertEqual(pos_dict[("羽根田",)], ("NPR",))
            self.assertTrue(identity, "tok/pos 通道亦併入 dict identity（失效鏈起點）")

    def test_legacy_manual_ner_file_ignored(self):
        """Q9（2026-08-15 主上裁示）：舊 ner_dict_tags.manual.json 直接刪、
        不併讀——舊檔存在也不影響注入（僅 nlp_dict.manual.json 生效）。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            os.makedirs(store.nlp_dir, exist_ok=True)
            # 新檔：一條 manual ner
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"ner": [{"tokens": ["新", "條目"], "tags": ["O", "S-PERSON"]}], "tok": [], "pos": []},
                    f,
                    ensure_ascii=False,
                )
            # 舊檔殘留（未清理）→ 忽略，不併讀
            legacy_path = os.path.join(store.nlp_dir, "ner_dict_tags.manual.json")
            with open(legacy_path, "w", encoding="utf-8") as f:
                json.dump(
                    [{"tokens": ["舊", "條目"], "tags": ["O", "S-LOCATION"]}],
                    f,
                    ensure_ascii=False,
                )
            dict_tags, _, _, _, _ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(dict_tags[("新", "條目")], ("O", "S-PERSON"))
            self.assertNotIn(("舊", "條目"), dict_tags)

    def test_blacklist_empty_identity_unchanged(self):
        """無 blacklist CSV → dict_identity 不變（byte 相同）、第 5 元素為空 set。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            dt, _, _, identity, blacklist = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(dt, {})
            self.assertEqual(identity, "")
            self.assertEqual(blacklist, set())

    def test_blacklist_merges_into_identity(self):
        """dict 修正 + blacklist 非空 → dict_identity 附加 ``|blk:{sha256}`` 段、回傳 set。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            os.makedirs(store.nlp_dir, exist_ok=True)
            manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
            with open(manual_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"ner": [{"tokens": ["tokA"], "tags": ["S-PERSON"]}], "tok": [], "pos": []},
                    f,
                    ensure_ascii=False,
                )
            csv_path = os.path.join(store.run_dir, ledger.NER_BLACKLIST_FILE)
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\n金华,地名\nＯＬ,俚語\n")
            dt, _, _, identity, blacklist = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(blacklist, {"金华", "ＯＬ"})
            self.assertTrue(dt, "dict 修正存在 → dict 段非空")
            self.assertIn(f"|blk:{ledger.ner_blacklist_identity({'金华', 'ＯＬ'})}", identity)

    def test_blacklist_only_identity_without_leading_pipe(self):
        """無 dict 修正 + blacklist 非空 → identity 為 ``blk:{sha256}``（無前導 pipe）。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            csv_path = os.path.join(store.run_dir, ledger.NER_BLACKLIST_FILE)
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\n金华,地名\n")
            _, _, _, identity, _ = orch._preparation.resolve_ner_dict_state(store)
            self.assertEqual(identity, f"blk:{ledger.ner_blacklist_identity({'金华'})}")

    def test_blacklist_change_changes_identity(self):
        """blacklist 內容變 → identity 變（sidecar 失效重標註，冪等）。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            csv_path = os.path.join(store.run_dir, ledger.NER_BLACKLIST_FILE)
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\n金华,地名\n")
            first = orch._preparation.resolve_ner_dict_state(store)[3]
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\n浙江,地名\n")
            second = orch._preparation.resolve_ner_dict_state(store)[3]
            self.assertNotEqual(first, second)

    def test_blacklist_deterministic_identity(self):
        """同 blacklist 內容（順序不同）→ 同 identity（canonical sort）。"""
        with tempfile.TemporaryDirectory() as d:
            orch, store, _ = self._orch_store(d)
            csv_path = os.path.join(store.run_dir, ledger.NER_BLACKLIST_FILE)
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\n金华,a\nＯＬ,b\n")
            first = orch._preparation.resolve_ner_dict_state(store)[3]
            with open(csv_path, "w", encoding="utf-8", newline="") as f:
                f.write("surface,note\nＯＬ,b\n金华,a\n")
            second = orch._preparation.resolve_ner_dict_state(store)[3]
            self.assertEqual(first, second)


class TestNlpDigestOrchestrator(unittest.TestCase):
    """orchestrator 整合：skip 判定 / 重譯窗口 / 退化路徑。"""

    def _prepare_with_sidecar(self, d: str, *, n: int = 2, analyzer_id: str | None = None):
        txt = os.path.join(d, "novel.txt")
        write_sample_txt(txt)
        state = os.path.join(d, "state")
        cfg = _cfg(state, n=n)
        store = Orchestrator(cfg, client=FakeClient(handler=routing_handler)).prepare(txt)
        chapter = store.load_chapter(0)
        _write_sidecar(store, chapter, cfg, analyzer_id=analyzer_id)
        return txt, cfg, store

    def test_first_translate_writes_digest_and_second_run_skips(self):
        """首次翻譯寫入 meta.nlp_digest；無變更續跑 → 全部保留（零重譯）。"""
        with tempfile.TemporaryDirectory() as d:
            txt, cfg, store = self._prepare_with_sidecar(d)
            c1 = FakeClient(handler=_tr_handler("R1"))
            store = Orchestrator(cfg, client=c1).run(txt, only_chapter=0)
            ch = store.load_chapter(0)
            stances = ch.text_segments
            self.assertTrue(stances)
            self.assertTrue(all(s.meta.get("nlp_digest") for s in stances))
            first_count = _translated_para_count(c1.calls)
            self.assertEqual(first_count, len(stances))

            # 無變更 → 全保留，零 LLM 翻譯呼叫
            c2 = FakeClient(handler=_tr_handler("R2"))
            store2 = Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(c2.calls), 0)
            ch2 = store2.load_chapter(0)
            for s in ch2.text_segments:
                assert s.target is not None
                self.assertTrue(s.target.startswith("R1"))

    def test_annotation_add_retranslates_window_only(self):
        """v2（R2）：加標（第 1 段 source_annotated 從無標變有標）→ 只重譯失效窗口
        k..k+N = 1..3（N=2），其餘保留；[k-1]=0 保留（前綴緩存命中）。"""
        with tempfile.TemporaryDirectory() as d:
            n = 2
            txt, cfg, store = self._prepare_with_sidecar(d, n=n)
            store = Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1"))).run(
                txt, only_chapter=0
            )
            ch = store.load_chapter(0)
            stances = ch.text_segments
            total = len(stances)
            self.assertGreaterEqual(total, 3)

            # 加標：第 1 段（k=1）source_annotated 從 None 變 <X-NER> 標注
            target_seg = stances[1]
            target_seg.source_annotated = f'<X-NER type="PERSON">{target_seg.source}</X-NER>'
            store.save_chapter(ch)
            store.set_chapter_status(0, STATUS_PENDING)

            c2 = FakeClient(handler=_tr_handler("R2"))
            store2 = Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            # 只重譯 k..k+N = 1..3（N=2）
            self.assertEqual(_translated_para_count(c2.calls), n + 1)
            ch2 = store2.load_chapter(0)
            stances2 = ch2.text_segments
            assert stances2[0].target is not None
            self.assertTrue(stances2[0].target.startswith("R1"))  # 窗口外保留
            for pos in range(1, n + 2):
                assert stances2[pos].target is not None
                self.assertTrue(stances2[pos].target.startswith("R2"), f"stance {pos} 應重譯")
            for pos in range(n + 2, total):
                assert stances2[pos].target is not None
                self.assertTrue(stances2[pos].target.startswith("R1"), f"stance {pos} 應保留")
            # 重譯窗口的戳記已更新為 v2 值
            self.assertIsNotNone(stances2[1].meta.get("nlp_digest"))

    def test_annotation_remove_retranslates_window(self):
        """v2（R2）：刪標（第 1 段 source_annotated 從有標清空為 None）→ 只重譯
        失效窗口 k..k+N = 1..3（N=2），其餘保留。對應「刪標（apply 清空）觸發重譯」。
        """
        with tempfile.TemporaryDirectory() as d:
            n = 2
            txt, cfg, store = self._prepare_with_sidecar(d, n=n)
            store = Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1"))).run(
                txt, only_chapter=0
            )
            ch = store.load_chapter(0)
            stances = ch.text_segments
            total = len(stances)
            self.assertGreaterEqual(total, 3)

            # 先給第 1 段（k=1）加標，再刪標（清空）→ 觸發窗口重譯
            target_seg = stances[1]
            target_seg.source_annotated = f'<X-NER type="PERSON">{target_seg.source}</X-NER>'
            store.save_chapter(ch)
            store.set_chapter_status(0, STATUS_PENDING)
            # 重跑（R2a）：加標 → 窗口 1..3 重譯
            c2 = FakeClient(handler=_tr_handler("R2a"))
            store2 = Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(c2.calls), n + 1)

            # 刪標：第 1 段 source_annotated 清空為 None → 窗口 1..3 再重譯
            ch2 = store2.load_chapter(0)
            stances2 = ch2.text_segments
            stances2[1].source_annotated = None
            store2.save_chapter(ch2)
            store2.set_chapter_status(0, STATUS_PENDING)
            c3 = FakeClient(handler=_tr_handler("R2b"))
            store3 = Orchestrator(cfg, client=c3).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(c3.calls), n + 1)
            ch3 = store3.load_chapter(0)
            stances3 = ch3.text_segments
            assert stances3[0].target is not None
            self.assertTrue(stances3[0].target.startswith("R1"))  # 窗口外保留
            for pos in range(1, n + 2):
                assert stances3[pos].target is not None
                self.assertTrue(stances3[pos].target.startswith("R2b"), f"stance {pos} 應重譯")

    def test_legacy_ner_correction_does_not_overlay_sidecar(self):
        """NER corrections 不得走舊 overlay 通道；需由 dict_tags 重跑 sidecar。"""
        with tempfile.TemporaryDirectory() as d:
            txt, cfg, store = self._prepare_with_sidecar(d)
            Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1"))).run(txt, only_chapter=0)
            chapter = store.load_chapter(0)
            segment = chapter.text_segments[1]
            corrections = ledger.empty_corrections()
            corrections["ner_dict_tags"].append(
                {
                    "tokens": [f"tok{segment.index}"],
                    "tags": ["S-PERSON"],
                }
            )
            ledger.write_corrections(store.nlp_corrections_path, corrections)

            client = FakeClient(handler=_tr_handler("R2"))
            Orchestrator(cfg, client=client).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(client.calls), 0)

    def test_no_sidecar_keeps_target_resume(self):
        """v2：digest 基於 source+annotated，不再依賴 sidecar → 無 sidecar 也有 digest。
        清最後段譯文 → 只補譯 1 段。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _cfg(os.path.join(d, "state"), n=2)
            store = Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1"))).run(
                txt, only_chapter=0
            )
            ch = store.load_chapter(0)
            stances = ch.text_segments
            self.assertTrue(all(s.target for s in stances))
            # v2：digest 現在總有（不再依賴 sidecar）
            self.assertTrue(all("nlp_digest" in s.meta for s in stances))

            # 模擬中斷：清空最後一段譯文
            ch.text_segments[-1].target = ""
            store.save_chapter(ch)
            store.set_chapter_status(0, STATUS_PENDING)

            c2 = FakeClient(handler=_tr_handler("R2"))
            Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            self.assertEqual(_translated_para_count(c2.calls), 1)  # 僅缺譯 1 段

    def _read_events(self, store) -> list[dict]:
        """读取事件日志（JSONL），供断言 batch_skipped/batch_translated。"""
        events: list[dict] = []
        path = store.event_log_path
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return events

    def test_single_chapter_annotation_change_events(self):
        """验收 1：单章改一 NER → 仅 [k..k+N] 失效重译、[k-1] 保留，
        前缀批次 batch_skipped、重译窗口 batch_translated（事件为证）。"""
        with tempfile.TemporaryDirectory() as d:
            n = 2
            txt, cfg, store = self._prepare_with_sidecar(d, n=n)
            Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1"))).run(txt, only_chapter=0)
            ch = store.load_chapter(0)
            stances = ch.text_segments
            stances[1].source_annotated = f'<X-NER type="PERSON">{stances[1].source}</X-NER>'
            store.save_chapter(ch)
            store.set_chapter_status(0, STATUS_PENDING)
            c2 = FakeClient(handler=_tr_handler("R2"))
            store2 = Orchestrator(cfg, client=c2).run(txt, only_chapter=0)
            events = self._read_events(store2)
            skipped = [e for e in events if e.get("event") == "batch_skipped"]
            translated = [e for e in events if e.get("event") == "batch_translated"]
            # 前缀批（text 位置 0）被跳过（[k-1] 保留）
            self.assertTrue(
                any(0 in [s["index"] for s in e.get("segments", [])] for e in skipped),
                "应有 batch_skipped 覆盖前缀段",
            )
            # 重译窗口（text 位置 1..3）被重译
            self.assertTrue(
                any(1 in [s["index"] for s in e.get("segments", [])] for e in translated),
                "应有 batch_translated 覆盖重译窗口",
            )

    def test_corrupt_corrections_no_longer_blocks_v2(self):
        """v2：digest 不讀 corrections.json → 損壞 corrections 不再阻擋翻譯
        （舊 tok/pos/ner fail-fast 屬 LEGACY；corrections 僅由 nlp fix/list CLI 讀取）。"""
        with tempfile.TemporaryDirectory() as d:
            txt, cfg, store = self._prepare_with_sidecar(d)
            with open(store.nlp_corrections_path, "w", encoding="utf-8") as f:
                f.write("{not-json")
            orch = Orchestrator(cfg, client=FakeClient(handler=_tr_handler("R1")))
            store2 = orch.run(txt, only_chapter=0)  # v2 不讀 corrections → 不拋錯
            ch = store2.load_chapter(0)
            self.assertTrue(all(s.target for s in ch.text_segments))


class TestNlpDigestForV2(unittest.TestCase):
    """v2 戳記（source + source_annotated 基，R2）：只 +N 語意、確定性、空標退化。"""

    def test_add_annotation_only_plus_n(self):
        """加標：第 4 段 annotated 從 "" 變有標 → digest[4..4+N] 變、digest[3] 不變。"""
        n = 2
        segs = [(f"s{i}", "") for i in range(12)]
        before = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        segs[4] = ("s4", '<X-NER type="PERSON">s4</X-NER>')
        after = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        for i in range(4, 7):  # 4..4+N=6
            self.assertNotEqual(after[i], before[i], f"digest[{i}] 應變")
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[7], before[7])

    def test_remove_annotation_changes(self):
        """刪標（apply 清空）：第 4 段有標 → "" → digest[4..4+N] 變。"""
        n = 2
        segs = [(f"s{i}", f'<X-NER type="PERSON">s{i}</X-NER>') for i in range(12)]
        before = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        segs[4] = ("s4", "")
        after = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        for i in range(4, 7):
            self.assertNotEqual(after[i], before[i])
        self.assertEqual(after[3], before[3])

    def test_source_change_changes(self):
        """改 source（未重跑 apply）→ digest[4..4+N] 變（stale 必爆）。"""
        n = 2
        segs = [(f"s{i}", f'<X-NER type="PERSON">s{i}</X-NER>') for i in range(12)]
        before = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        segs[4] = ("s4_changed", '<X-NER type="PERSON">s4_changed</X-NER>')
        after = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        for i in range(4, 7):
            self.assertNotEqual(after[i], before[i])
        self.assertEqual(after[3], before[3])

    def test_other_chapter_window_unchanged(self):
        """他章改（本章窗口未變）→ 本章 digest 不變（無過度失效）。"""
        n = 2
        segs = [(f"s{i}", f'<X-NER type="PERSON">s{i}</X-NER>') for i in range(12)]
        before = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        segs[10] = ("s10_changed", '<X-NER type="PERSON">s10_changed</X-NER>')
        after = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        for i in range(0, 10):  # 0..9 窗口不含 10
            self.assertEqual(after[i], before[i], f"digest[{i}] 應不變")
        for i in range(10, 12):  # 10..11 窗口含 10
            self.assertNotEqual(after[i], before[i])

    def test_empty_annotated_degrades(self):
        """空 annotated（""）退化：無標段 digest 確定可重算比對。"""
        n = 2
        segs = [(f"s{i}", "") for i in range(12)]
        d = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        d2 = [nlp_digest_for_v2(segs, i, n, RENDER_VERSION) for i in range(12)]
        self.assertEqual(d, d2)

    def test_deterministic(self):
        """同輸入 → 同 digest（重算可比對）。"""
        segs = [(f"s{i}", f'<X-NER type="PERSON">s{i}</X-NER>') for i in range(12)]
        a = [nlp_digest_for_v2(segs, i, 2, RENDER_VERSION) for i in range(12)]
        b = [nlp_digest_for_v2(segs, i, 2, RENDER_VERSION) for i in range(12)]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()

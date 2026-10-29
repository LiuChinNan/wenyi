"""Analyzer EmptyContentError 對半重投契約（2026-08-29，事故驅動）。

背景：cheap tier temp 0.3/0.5 各燒 12/15、9/15 章（thinking 燒盡預算不吐答案，
events 特徵 len=0 reasoning>0 fr=stop），原實作靜默回退 {} 造成整章證據歸零。
現行契約：首拋 EmptyContentError → 對半窗口（8000→4000）重投一次；
二次仍敗回退 {}（llm_ask_fallback 遙測留痕）；其他異常不重投直接回退。

2026-08-31 擴充（analyzer-state-recovery）：分析結果狀態機 + 指紋 + 有界恢復
（單一 retry owner，每 recovery epoch ≤2 HTTP 請求）+ understand 路徑冪等。
"""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any

from trans_novel.agents.analyzer import Analyzer
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.errors import EmptyContentError
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import (
    UnderstandingRunOptions,
    UnderstandingService,
    _classify_chapter_analysis,
    action_fingerprint,
)


class _StubClient:
    """最小 client 桩：complete_json 可編程（依呼叫次數拋錯/回值），收遙測事件。"""

    def __init__(self, script: list[Any]) -> None:
        self.script = script  # 每次呼叫依序彈出：Exception 拋出、其他原樣回傳
        self.calls: list[list[dict[str, str]]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []

    def _emit_event(self, event: str, **data: Any) -> None:
        self.events.append((event, data))

    def complete_json(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
        self.calls.append(messages)
        item = self.script.pop(0) if self.script else None
        if isinstance(item, Exception):
            raise item
        return item


def _analyzer(client: _StubClient) -> Analyzer:
    config = SimpleNamespace(source_lang="ja", target_lang="zh_TW")
    return Analyzer(client, config)


def _source() -> str:
    # 5000+ 字元 + 尾端標記：全窗（8000）含標記、半窗（4000）截掉標記
    return "テスト" + "あ" * 5000 + "ENDMARK"


def test_empty_content_retries_with_halved_window() -> None:
    """首拋 EmptyContentError → 對半窗口重投 → 成功則正規化輸出。"""
    ok = {
        "terms": [
            {"source": "テスト", "target": "測試", "reading": "", "type": "TERM", "type_secondary": "", "note": "x"}
        ],
        "characters": [],
    }
    client = _StubClient([EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=999, completion_tokens=1), ok])
    agent = _analyzer(client)
    result = agent.analyze_chapter(_source(), book_brief="b")
    scope = result["scope"]
    assert len(client.calls) == 2
    first_user = client.calls[0][1]["content"]
    second_user = client.calls[1][1]["content"]
    assert "ENDMARK" in first_user  # 首次全窗
    assert "ENDMARK" not in second_user  # 重投半窗截掉尾端
    assert any(e == "analyzer_empty_retry" for e, _ in client.events)
    assert scope["terms"][0]["source"] == "テスト"


def test_empty_content_second_failure_returns_empty() -> None:
    """二次仍燒盡 → default={} 回退，且 llm_ask_fallback 遙測留痕。"""
    client = _StubClient(
        [
            EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=1, completion_tokens=1),
            EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=2, completion_tokens=1),
        ]
    )
    agent = _analyzer(client)
    result = agent.analyze_chapter(_source(), book_brief="b")
    scope = result["scope"]
    assert scope["terms"] == [] and scope["characters"] == []
    assert len(client.calls) == 2
    assert any(e == "llm_ask_fallback" for e, _ in client.events)


def test_other_error_no_retry() -> None:
    """非 EmptyContentError 不重投：直接回退 {}，遙測留痕。"""
    client = _StubClient([ValueError("network boom")])
    agent = _analyzer(client)
    result = agent.analyze_chapter(_source(), book_brief="b")
    assert result == {"digest": "", "scope": {}}
    assert len(client.calls) == 1
    assert any(e == "llm_ask_fallback" for e, _ in client.events)
    assert not any(e == "analyzer_empty_retry" for e, _ in client.events)


# ── 狀態機 + analyze_chapter_once（2026-08-31 analyzer-state-recovery）──────────────


def test_classify_valid() -> None:
    """風格鍵有實值 → valid（角色/術語可空）。"""
    outcome = {
        "scope": {
            "characters": [],
            "terms": [],
            "style_note": "",
            "tone": "冷硬",
            "narration": "",
            "pacing": "",
            "register": "",
            "dialogue_style": "",
            "rhetoric": "",
        },
        "failure_kind": None,
        "physical_request_count": 1,
    }
    assert _classify_chapter_analysis(outcome) == "valid"


def test_classify_suspect_empty() -> None:
    """可解析 + 准入後全空 → suspect_empty。"""
    outcome = {
        "scope": {
            "characters": [],
            "terms": [],
            "style_note": "",
            "tone": "",
            "narration": "",
            "pacing": "",
            "register": "",
            "dialogue_style": "",
            "rhetoric": "",
        },
        "failure_kind": None,
        "physical_request_count": 1,
    }
    assert _classify_chapter_analysis(outcome) == "suspect_empty"


def test_classify_failed() -> None:
    """failure_kind 非空 → failed。"""
    outcome = {
        "scope": {},
        "failure_kind": "empty_content",
        "physical_request_count": 1,
    }
    assert _classify_chapter_analysis(outcome) == "failed"


def test_analyze_chapter_once_success() -> None:
    """analyze_chapter_once 成功回傳 outcome（scope + failure_kind=None + request_count=1）。"""
    ok = {
        "terms": [
            {"source": "テスト", "target": "測試", "reading": "", "type": "TERM", "type_secondary": "", "note": "x"}
        ],
        "characters": [],
    }
    client = _StubClient([ok])
    agent = _analyzer(client)
    outcome = agent.analyze_chapter_once(_source(), window=8000, book_brief="b")
    assert outcome["failure_kind"] is None
    assert outcome["physical_request_count"] == 1
    assert outcome["scope"]["terms"][0]["source"] == "テスト"


def test_analyze_chapter_once_empty_content() -> None:
    """analyze_chapter_once 遇 EmptyContentError → failure_kind='empty_content'。"""
    client = _StubClient([EmptyContentError(stage="Analyzer", tier="cheap", reasoning_len=999, completion_tokens=1)])
    agent = _analyzer(client)
    outcome = agent.analyze_chapter_once(_source(), window=8000, book_brief="b")
    assert outcome["failure_kind"] == "empty_content"
    assert outcome["physical_request_count"] == 1
    assert outcome["scope"] == {}


def test_analyze_chapter_once_network_error() -> None:
    """analyze_chapter_once 遇網路錯誤 → failure_kind='network'。"""
    client = _StubClient([ValueError("network boom")])
    agent = _analyzer(client)
    outcome = agent.analyze_chapter_once(_source(), window=8000, book_brief="b")
    assert outcome["failure_kind"] == "network"
    assert outcome["physical_request_count"] == 1


def test_analyze_chapter_once_all_claims_rejected() -> None:
    """P0-4：LLM 回傳的 claims 全被准入閘拒收（source 未命中章源文）→
    failure_kind='all_claims_rejected' → 狀態機映射 failed。"""
    # source "不存在" 不在 _source() 章源文中 → 准入閘拒收
    rejected = {
        "characters": [
            {"source": "不存在", "target": "不存", "reading": "", "gender": "", "note": "x"},
        ],
        "terms": [
            {"source": "也不存在", "target": "也不存", "reading": "", "type": "TERM", "type_secondary": "", "note": "x"},
        ],
    }
    client = _StubClient([rejected])
    agent = _analyzer(client)
    outcome = agent.analyze_chapter_once(_source(), window=8000, book_brief="b")
    assert outcome["failure_kind"] == "all_claims_rejected"
    assert outcome["submitted_claim_count"] == 2  # 1 character + 1 term
    assert outcome["accepted_claim_count"] == 0
    assert _classify_chapter_analysis(outcome) == "failed"


def test_analyze_chapter_once_submitted_accepted_counts() -> None:
    """P0-4：部分 claims 通過准入閘 → 記 submitted/accepted 計數，failure_kind=None。"""
    ok = {
        "characters": [
            {"source": "テスト", "target": "測試", "reading": "", "gender": "", "note": "x"},
            {"source": "不存在", "target": "不存", "reading": "", "gender": "", "note": "x"},
        ],
        "terms": [],
    }
    client = _StubClient([ok])
    agent = _analyzer(client)
    outcome = agent.analyze_chapter_once(_source(), window=8000, book_brief="b")
    assert outcome["failure_kind"] is None
    assert outcome["submitted_claim_count"] == 2  # 2 條提交
    assert outcome["accepted_claim_count"] == 1  # 僅 "テスト" 命中章源文
    assert _classify_chapter_analysis(outcome) == "valid" or _classify_chapter_analysis(outcome) == "suspect_empty"


def test_action_fingerprint_deterministic() -> None:
    """action_fingerprint（MD5，32-char）對同一輸入確定。"""
    src = "テスト" + "あ" * 5000 + "ENDMARK"
    messages = [
        {"role": "system", "content": "analyzer_chapter_system"},
        {"role": "user", "content": "analyzer_chapter_user"},
    ]
    fp1 = action_fingerprint(src, messages)
    fp2 = action_fingerprint(src, messages)
    assert fp1 == fp2
    assert len(fp1) == 32  # md5 hex


def test_action_fingerprint_changes_on_input_or_prompt() -> None:
    """輸入文字或 prompt messages 任一字元變更 → 指紋變（重跑觸發）。"""
    messages = [
        {"role": "system", "content": "analyzer_chapter_system"},
        {"role": "user", "content": "analyzer_chapter_user"},
    ]
    base_fp = action_fingerprint("テスト", messages)
    # 輸入文字變（8000 vs 4000 retry 窗口）
    assert action_fingerprint("テスト" + "あ" * 5000, messages) != base_fp
    # prompt 任一字元變（known_context / book_brief 動態上下文）
    other_messages = [
        {"role": "system", "content": "analyzer_chapter_system"},
        {"role": "user", "content": "analyzer_chapter_user 含 known_context"},
    ]
    assert action_fingerprint("テスト", other_messages) != base_fp
    # 8000 全窗 vs 4000 半窗（retry 指紋記實際窗口）
    full = action_fingerprint("テスト" + "あ" * 5000 + "ENDMARK", messages)
    half = action_fingerprint(("テスト" + "あ" * 5000 + "ENDMARK")[:4000], messages)
    assert full != half


def test_understanding_run_options_defaults() -> None:
    """UnderstandingRunOptions 默認值：chapter_indices=None, retry_empty_confirmed=False。"""
    opts = UnderstandingRunOptions()
    assert opts.chapter_indices is None
    assert opts.retry_empty_confirmed is False


# ── _map_chapter_evidence 狀態機整合（單一 retry owner + 指紋 + 冪等）────────────────


def _svc_config(state_dir: str):
    from trans_novel.config import Config

    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "segment": {"max_chars_per_batch": 1800},
            "pipeline": {"review": True, "backtranslate_sample": 0.0, "consistency_qa": True},
            "paths": {"state_dir": state_dir},
        }
    )


def _empty_analysis_handler(messages, tier, json_mode):
    """「非空合法 JSON 但全空」回應（exact-two-request fixture 的核心）。"""
    system = messages[0]["content"]
    if "语言识别器" in system:
        return json.dumps({"language": "ja"}, ensure_ascii=False)
    if "章節梗概員" in system:
        return json.dumps(
            {"digest": "本章梗概：人物登场，情节推进。",
             "state": {"綾小路": "关系推进。"}},
            ensure_ascii=False,
        )
    if "逐章分析师" in system:
        return json.dumps(
            {
                "characters": [],
                "terms": [],
                "style_note": "",
                "tone": "",
                "narration": "",
                "pacing": "",
                "register": "",
                "dialogue_style": "",
                "rhetoric": "",
            },
            ensure_ascii=False,
        )
    return json.dumps({}, ensure_ascii=False)


def _valid_analysis_handler(messages, tier, json_mode):
    """風格鍵有實值 → valid。"""
    system = messages[0]["content"]
    if "语言识别器" in system:
        return json.dumps({"language": "ja"}, ensure_ascii=False)
    if "章節梗概員" in system:
        return json.dumps(
            {"digest": "本章梗概：人物登场，情节推进。",
             "state": {"綾小路": "关系推进。"}},
            ensure_ascii=False,
        )
    if "逐章分析师" in system:
        return json.dumps(
            {
                "characters": [],
                "terms": [],
                "style_note": "本章节奏加快",
            },
            ensure_ascii=False,
        )
    return json.dumps({}, ensure_ascii=False)


def _analyzer_calls(client: FakeClient) -> list[dict]:
    return [c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]]


class TestUnderstandingStateRecovery(unittest.TestCase):
    """狀態機 + 有界恢復 + 指紋 + understand 冪等（PRD 驗收）。"""

    def _make(self, handler):
        self._tmp = tempfile.TemporaryDirectory()
        state_dir = os.path.join(self._tmp.name, "state")
        cfg = _svc_config(state_dir)
        cfg.pipeline.chapter_analysis_concurrency = 1  # 確定呼叫序（狀態機斷言用）
        store = RunStore(state_dir)
        store.save_analysis({"characters": [], "terms": []})
        # >4000 字 + 尾端標記：全窗（8000）含標記、半窗（4000）截掉
        src = "テスト" + "あ" * 5000 + "ENDMARK"
        chapters = [{"index": 0}, {"index": 1}]
        loaded = {
            ci: Chapter(index=ci, title="", segments=[Segment(index=0, source=src)], meta={})
            for ci in (0, 1)
        }
        client = FakeClient(handler=handler)
        orch = Orchestrator(cfg, client=client)
        svc = UnderstandingService(orch._runtime)
        return svc, loaded, chapters, store, client

    def tearDown(self):
        self._tmp.cleanup()

    def test_exact_two_requests_then_empty_confirmed(self):
        """可解析但全空 → suspect_empty → 換設定重投 1 次 → 仍空 → empty_confirmed。

        單一 retry owner：每 recovery epoch 恰 2 個 HTTP 請求（8000 全窗 + 4000 半窗）。
        """
        svc, loaded, chapters, store, client = self._make(_empty_analysis_handler)
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        calls = _analyzer_calls(client)
        self.assertEqual(len(calls), 4)  # 2 章 × 恰 2 請求（無第 3 次）
        # 每章 recovery epoch：請求 1 全窗（含 ENDMARK）、請求 2 半窗（截掉）
        for first_user, second_user in (
            (calls[0]["messages"][-1]["content"], calls[1]["messages"][-1]["content"]),
            (calls[2]["messages"][-1]["content"], calls[3]["messages"][-1]["content"]),
        ):
            self.assertIn("ENDMARK", first_user)
            self.assertNotIn("ENDMARK", second_user)
        self.assertEqual(loaded[0].meta["chapter_analysis_status"], "empty_confirmed")
        self.assertEqual(loaded[0].meta["attempts"], 2)
        self.assertIn("action_fingerprint", loaded[0].meta)
        events = [e["event"] for e in self._read_events(store)]
        self.assertIn("analyzer_empty_confirmed", events)

    def test_valid_rerun_zero_requests(self):
        """valid 章重跑（understand 路徑 retry_empty_confirmed=True）→ 0 新請求。"""
        svc, loaded, chapters, store, client = self._make(_valid_analysis_handler)
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        self.assertEqual(loaded[0].meta["chapter_analysis_status"], "valid")
        first = len(_analyzer_calls(client))
        self.assertEqual(first, 2)  # 2 章 × 1 請求
        svc._map_chapter_evidence(
            loaded, chapters, store, None, UnderstandingRunOptions(retry_empty_confirmed=True)
        )
        self.assertEqual(len(_analyzer_calls(client)), first)  # 0 新請求

    def test_empty_confirmed_rerun_gated_by_retry_flag(self):
        """empty_confirmed 重跑：retry=False → 0 請求；retry=True → 重投（再 2 請求）。"""
        svc, loaded, chapters, store, client = self._make(_empty_analysis_handler)
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        first = len(_analyzer_calls(client))
        self.assertEqual(first, 4)  # 2 章 × 2 請求
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        self.assertEqual(len(_analyzer_calls(client)), first)  # retry=False → 0 請求
        svc._map_chapter_evidence(
            loaded, chapters, store, None, UnderstandingRunOptions(retry_empty_confirmed=True)
        )
        self.assertEqual(len(_analyzer_calls(client)), first + 4)  # 重投恰 +4（2 章 × 2）

    def test_unselected_chapters_zero_requests(self):
        """chapter_indices 限定 → 未選章 analyze_chapter_once 呼叫數 = 0。"""
        svc, loaded, chapters, store, client = self._make(_valid_analysis_handler)
        svc._map_chapter_evidence(
            loaded, chapters, store, None, UnderstandingRunOptions(chapter_indices=[0])
        )
        self.assertEqual(len(_analyzer_calls(client)), 1)  # 僅章 0
        self.assertIn("chapter_analysis", loaded[0].meta)
        self.assertNotIn("chapter_analysis", loaded[1].meta)

    def test_fingerprint_change_invalidates_analysis(self):
        """action_fingerprint 變 → 舊分析失效重投。"""
        svc, loaded, chapters, store, client = self._make(_valid_analysis_handler)
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        first = len(_analyzer_calls(client))
        loaded[0].meta["action_fingerprint"] = "stale"
        svc._map_chapter_evidence(loaded, chapters, store, None, UnderstandingRunOptions())
        calls = _analyzer_calls(client)
        self.assertEqual(len(calls), first + 1)  # 僅章 0 重投（1 請求）

    @staticmethod
    def _read_events(store: RunStore) -> list[dict]:
        path = store.event_log_path
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

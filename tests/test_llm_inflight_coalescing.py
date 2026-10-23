"""LLM in-flight coalescing + 輪級單飛閘（2026-10-22 llm-redundancy-fix，M1a）。

- client 層（``LLMClient.complete``）：併發同 key 呼叫合併——後到者等待第一筆
  完成後回放成功回應（事件 ``llm_inflight_coalesced`` + memoized 成對日誌）；
  錯誤回應不 put/不放回（only-success 契約）；等待者逾時/第一筆失敗 → 自行重入
  provider（不連坐，迴圈重入，第一筆 finally pop key 保證終止）。
- 輪級（``UnderstandingService._canonicalize_single_flight``）：同輪 in-flight
  同輸入的 canonicalize → 後來者直接複用首次提案（零額外 LLM）；第一筆失敗/逾時
  → 後來者接管重入。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from trans_novel.llm.base import LLMClient
from trans_novel.llm.replay_cache import LLMReplayCache
from trans_novel.pipeline.understanding import UnderstandingService


class _BlockingFakeClient(LLMClient):
    """可編程阻塞 provider：模擬慢回應（delay），測試 in-flight 併發窗口。"""

    def __init__(self, *, delay: float = 0.3, fail_first: bool = False):
        super().__init__()
        self.delay = delay
        self.fail_first = fail_first
        self.calls: list[dict] = []

    def _complete(
        self,
        messages,
        *,
        tier: str = "strong",
        json_mode: bool = False,
        max_tokens: int | None = None,
        stage: str | None = None,
        schema: dict | None = None,
    ) -> str:
        self.calls.append({"stage": stage, "tier": tier})
        time.sleep(self.delay)
        if self.fail_first and len(self.calls) == 1:
            raise RuntimeError("simulated provider failure")
        return json.dumps({"ok": True, "text": "fixed-response"}, ensure_ascii=False)


class TestInflightCoalescing(unittest.TestCase):
    """client 層 in-flight coalescing（併發同 key 計數器）。"""

    def _client_with_cache(self, client: LLMClient) -> None:
        d = tempfile.mkdtemp()
        client.set_replay_cache(LLMReplayCache(os.path.join(d, "c.json"), flush_every=1))

    def test_concurrent_same_key_coalesced(self) -> None:
        """PRD AC#1：兩線程同 key 同時 complete → provider 計數 == 1，第二呼叫回放同文本，
        ``llm_inflight_coalesced`` 事件出現。"""
        client = _BlockingFakeClient(delay=0.3)
        self._client_with_cache(client)
        events: list[str] = []
        client.set_event_sink(lambda event, **kw: events.append(event))
        messages = [{"role": "user", "content": "concurrent"}]
        results: dict[str, str] = {}

        def run(name: str) -> None:
            results[name] = client.complete(
                messages, tier="cheap", json_mode=True, max_tokens=512, stage="test"
            )

        t1 = threading.Thread(target=run, args=("first",))
        t2 = threading.Thread(target=run, args=("second",))
        t1.start()
        time.sleep(0.05)  # 確保第一筆已 in-flight
        t2.start()
        t1.join()
        t2.join()
        # 第二呼叫落進 in-flight 窗口 → 合併回放，provider 只打一次
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(results["first"], results["second"])
        self.assertIn("llm_inflight_coalesced", events)

    def test_failed_first_call_waiter_reenters(self) -> None:
        """一分一敗：第一筆失敗（無 put）→ 等待者被 set 喚醒後 cache.get 為 None →
        重入自行重打 provider（計數 == 2）；成功者文本正確入快取，失敗者不污染。"""
        client = _BlockingFakeClient(delay=0.3, fail_first=True)
        self._client_with_cache(client)
        messages = [{"role": "user", "content": "fail-first"}]
        results: dict[str, str] = {}
        errors: dict[str, str] = {}

        def run_first() -> None:
            try:
                results["first"] = client.complete(messages, tier="cheap", json_mode=True)
            except RuntimeError as exc:
                errors["first"] = str(exc)

        def run_second() -> None:
            results["second"] = client.complete(messages, tier="cheap", json_mode=True)

        t1 = threading.Thread(target=run_first)
        t1.start()
        time.sleep(0.05)
        t2 = threading.Thread(target=run_second)
        t2.start()
        t1.join()
        t2.join()
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(errors["first"], "simulated provider failure")
        self.assertEqual(
            results["second"],
            json.dumps({"ok": True, "text": "fixed-response"}, ensure_ascii=False),
        )

    def test_waiter_timeout_reenters_provider(self) -> None:
        """逾時逸出：等待者等待超時（``_inflight_wait_override`` 縮小等待值）→
        不連坐，自行重打 provider（計數 == 2）。"""
        client = _BlockingFakeClient(delay=0.4)
        client._inflight_wait_override = 0.1  # 等待超時 0.1s < 第一筆 0.4s
        self._client_with_cache(client)
        messages = [{"role": "user", "content": "timeout"}]
        results: dict[str, str] = {}

        def run(name: str) -> None:
            results[name] = client.complete(messages, tier="cheap", json_mode=True)

        t1 = threading.Thread(target=run, args=("first",))
        t2 = threading.Thread(target=run, args=("second",))
        t1.start()
        time.sleep(0.05)
        t2.start()
        t1.join()
        t2.join()
        # 等待者 0.1s 逾時 → 重入打 provider（與第一筆並發）
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(results["first"], results["second"])

    def test_no_cache_keeps_legacy_behavior(self) -> None:
        """未綁定 replay cache → 無 in-flight 表，行為與歷史逐位元等價（每次打 provider）。"""
        client = _BlockingFakeClient(delay=0.1)
        messages = [{"role": "user", "content": "no-cache"}]
        client.complete(messages, tier="cheap")
        client.complete(messages, tier="cheap")
        self.assertEqual(len(client.calls), 2)


class TestCanonicalizeRoundLevelGate(unittest.TestCase):
    """輪級單飛閘（``_canonicalize_single_flight``，單元層級）。"""

    @staticmethod
    def _make_service(stub) -> UnderstandingService:
        runtime = SimpleNamespace(
            analyzer=SimpleNamespace(canonicalize_sources=stub),
            client=SimpleNamespace(provider_timeout=0.1),
        )
        return UnderstandingService(runtime)

    def test_same_round_second_call_reuses_proposal(self) -> None:
        """同輪第二次呼叫直接複用首次提案（stub 只被調用一次，零額外 LLM）。"""
        calls: list[int] = []

        def stub(sampling_chars, sampling_terms, char_sources, term_sources, aliases, *, existing=None, book_brief="", drop_speech_marks=False):
            calls.append(1)
            time.sleep(0.2)
            return {"characters": {"A": {"aliases": ["a1"]}}, "terms": {}}

        service = self._make_service(stub)
        args = ({}, {}, ["x"], ["t"], {})
        kw = {"existing": {"version": 1, "characters": {}, "terms": {}}, "book_brief": ""}
        results: dict[str, dict] = {}

        def run_first() -> None:
            results["first"] = service._canonicalize_single_flight(*args, **kw)

        def run_second() -> None:
            results["second"] = service._canonicalize_single_flight(*args, **kw)

        t1 = threading.Thread(target=run_first)
        t1.start()
        time.sleep(0.05)
        t2 = threading.Thread(target=run_second)
        t2.start()
        t1.join()
        t2.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(results["first"], results["second"])
        self.assertEqual(results["second"]["characters"], {"A": {"aliases": ["a1"]}})

    def test_failed_first_second_call_reenters(self) -> None:
        """第一筆失敗（回 None）→ 第二筆重入（stub 被調用兩次），不連坐。"""
        calls: list[int] = []

        def stub(sampling_chars, sampling_terms, char_sources, term_sources, aliases, *, existing=None, book_brief="", drop_speech_marks=False):
            calls.append(1)
            time.sleep(0.1)
            if len(calls) == 1:
                return None  # 第一輪失敗
            return {"characters": {"A": {"aliases": ["a1"]}}, "terms": {}}

        service = self._make_service(stub)
        args = ({}, {}, ["x"], ["t"], {})
        kw = {"existing": {"version": 1}, "book_brief": ""}
        results: dict[str, dict] = {}

        def run_first() -> None:
            results["first"] = service._canonicalize_single_flight(*args, **kw)

        def run_second() -> None:
            results["second"] = service._canonicalize_single_flight(*args, **kw)

        t1 = threading.Thread(target=run_first)
        t1.start()
        time.sleep(0.05)
        t2 = threading.Thread(target=run_second)
        t2.start()
        t1.join()
        t2.join()
        # 第一筆失敗（結果 None）→ 第二筆見 holder 結果為 None → 接管重入
        self.assertEqual(len(calls), 2)
        self.assertIsNotNone(results["second"])
        self.assertEqual(results["second"]["characters"], {"A": {"aliases": ["a1"]}})


if __name__ == "__main__":
    unittest.main()

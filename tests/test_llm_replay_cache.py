"""LLM 請求位元組級 replay 緩存（2026-10-22 vote-replay-memoize，PRD B 案）。

- 單元（PRD 驗收標準 2）：fake provider 計數器——同 payload 二次呼叫 0 網路、
  回應位元組一致。
- 持久化：state/<book>/llm_replay_cache.json round-trip（原子寫、載入一次）。
- key 確定性：同一邏輯請求 → 同 key；任一入參變（stage/tier/json_mode/max_tokens/
  messages）→ key 變。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.llm.providers.fake import FakeClient
from trans_novel.llm.replay_cache import LLMReplayCache, build_replay_key


def _fixed_handler(messages, tier, json_mode):
    return json.dumps({"ok": True, "text": "fixed-response"}, ensure_ascii=False)


class TestReplayCacheKey(unittest.TestCase):
    """key 確定性與敏感度（純函數，零 LLM）。"""

    def test_same_logical_request_same_key(self) -> None:
        messages = [{"role": "user", "content": "你好"}]
        k1 = build_replay_key(None, "cheap", True, 512, messages)
        # messages 的等價副本（同邏輯請求）→ 同 key
        k2 = build_replay_key(None, "cheap", True, 512, [dict(m) for m in messages])
        self.assertEqual(k1, k2)

    def test_key_sensitive_to_inputs(self) -> None:
        messages = [{"role": "user", "content": "你好"}]
        k1 = build_replay_key(None, "cheap", True, 512, messages)
        self.assertNotEqual(k1, build_replay_key("other", "cheap", True, 512, messages))
        self.assertNotEqual(k1, build_replay_key(None, "strong", True, 512, messages))
        self.assertNotEqual(k1, build_replay_key(None, "cheap", False, 512, messages))
        self.assertNotEqual(k1, build_replay_key(None, "cheap", True, 1024, messages))
        self.assertNotEqual(k1, build_replay_key(None, "cheap", True, None, messages))
        self.assertNotEqual(
            k1, build_replay_key(None, "cheap", True, 512, [{"role": "user", "content": "再见"}])
        )


class TestReplayCacheClient(unittest.TestCase):
    """fake provider 計數器：同 payload 重放 0 網路 + 位元組一致 + 持久化。"""

    def _client_with_cache(self, **kw):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "llm_replay_cache.json")
        client = FakeClient(handler=_fixed_handler)
        client.set_replay_cache(LLMReplayCache(path, **kw))
        return client

    def test_second_identical_call_zero_network(self) -> None:
        """PRD 驗收標準 2：二次呼叫 0 網路、回應位元組一致。"""
        client = self._client_with_cache(flush_every=1)
        messages = [{"role": "user", "content": "你好"}]
        r1 = client.complete(messages, tier="cheap", json_mode=True, max_tokens=512, stage="test")
        first_calls = len(client.calls)
        r2 = client.complete(messages, tier="cheap", json_mode=True, max_tokens=512, stage="test")
        # 第二次命中緩存 → provider 零新呼叫
        self.assertEqual(len(client.calls), first_calls)
        self.assertEqual(r1, r2)
        self.assertEqual(json.loads(r1), json.loads(r2))

    def test_different_payloads_hit_network(self) -> None:
        client = self._client_with_cache(flush_every=1)
        client.complete([{"role": "user", "content": "a"}], tier="cheap")
        client.complete([{"role": "user", "content": "b"}], tier="cheap")
        # 不同 payload → 各走一次網路（計數器 = 2）
        self.assertEqual(len(client.calls), 2)

    def test_disabled_cache_passes_through(self) -> None:
        """測試預設關：enabled=False 時每次呼叫都走網路（無緩存命中）。"""
        d = tempfile.mkdtemp()
        client = FakeClient(handler=_fixed_handler)
        client.set_replay_cache(
            LLMReplayCache(os.path.join(d, "c.json"), flush_every=1, enabled=False)
        )
        client.complete([{"role": "user", "content": "x"}], tier="cheap")
        client.complete([{"role": "user", "content": "x"}], tier="cheap")
        self.assertEqual(len(client.calls), 2)

    def test_hit_writes_memoized_log_pair(self) -> None:
        """命中時照寫 llm_request_logs 成對記錄（memoize 標記，log 只增不斷）。"""
        d = tempfile.mkdtemp()
        client = FakeClient(handler=_fixed_handler)
        client.set_replay_cache(LLMReplayCache(os.path.join(d, "c.json"), flush_every=1))
        pairs: list[tuple[str, dict]] = []
        events: list[tuple[str, dict]] = []
        client.set_io_sink(lambda direction, record: pairs.append((direction, record)))
        client.set_event_sink(lambda event, **kw: events.append((event, kw)))
        messages = [{"role": "user", "content": "y"}]
        client.complete(messages, tier="cheap", json_mode=True)
        client.complete(messages, tier="cheap", json_mode=True)
        # 首次（miss）成對無 memoized 鍵；第二次（hit）成帶 memoized=True 標記
        memoized = [p for p in pairs if p[1].get("memoized") is True]
        self.assertEqual(len(memoized), 2)  # 命中的 request + response 各一條
        self.assertTrue(any(e[0] == "llm_replay_hit" for e in events))

    def test_cache_persistence_roundtrip(self) -> None:
        """llm_replay_cache.json 原子持久化：新進程載入同一檔案即可命中（0 網路）。"""
        d = tempfile.mkdtemp()
        path = os.path.join(d, "llm_replay_cache.json")
        client = FakeClient(handler=_fixed_handler)
        client.set_replay_cache(LLMReplayCache(path, flush_every=1))
        messages = [{"role": "user", "content": "x"}]
        client.complete(messages, tier="cheap", json_mode=True)
        self.assertTrue(os.path.isfile(path))

        # 新緩存實例載入同一檔案 → 命中（跨進程重放零網路）
        client2 = FakeClient(handler=_fixed_handler)
        client2.set_replay_cache(LLMReplayCache(path, flush_every=1))
        r = client2.complete(messages, tier="cheap", json_mode=True)
        self.assertEqual(len(client2.calls), 0)  # 持久化命中，0 網路
        self.assertEqual(r, client.complete(messages, tier="cheap", json_mode=True))

    def test_usage_summary_flushes_below_flush_every(self) -> None:
        """F2 夾具（2026-10-22 vote-replay-memoize）：收尾 usage_summary 必落盤。

        flush_every 預設 16；只有 1 筆新 key 時於舊行為（無收尾 hook）會整批
        丟失（實證：15:30 單批 run 後無 llm_replay_cache.json）。現在
        usage_summary() 作為確定收尾點 flush 未達閾值的 dirty key。
        """
        d = tempfile.mkdtemp()
        path = os.path.join(d, "llm_replay_cache.json")
        client = FakeClient(handler=_fixed_handler)
        client.set_replay_cache(LLMReplayCache(path))  # flush_every=16 走預設
        client.complete([{"role": "user", "content": "flush-hook"}], tier="cheap")
        client.usage_summary()  # 收尾點：flush 未達 16 筆的 dirty key
        self.assertTrue(os.path.isfile(path))

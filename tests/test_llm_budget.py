"""llm/budget.py 纯函数测试（Option A 总帐口径，2026-10-23）。

覆盖：
- ``estimate_prompt_tokens`` / ``estimate_messages_tokens``（ceil 保守估算；
  D1：messages 全量 content 求和，system 不得漏）。
- ``split_batch_by_budget``（折半递归、单条超预算 ValueError、item_label 文案）。
- ``input_budget_for``（ledger − 输出下限；<= 0 fail-loud）。
- ``clamp_output_tokens``（两分支：显式原样-or-raise，floor 不杀显式小参数；
  None 派生、不足 floor raise）。
- ``probe_server_window``（无 base_url → None；成功缓存；失败事件 + raise）。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from trans_novel.llm.budget import (
    CLAMP_FLOOR,
    _probe_cache,
    clamp_output_tokens,
    estimate_messages_tokens,
    estimate_prompt_tokens,
    input_budget_for,
    probe_server_window,
    split_batch_by_budget,
)


def _item(i: int) -> dict[str, object]:
    return {"source": f"标题{i}"}


class TestEstimate(unittest.TestCase):
    def test_prompt_tokens_ceil(self):
        self.assertEqual(estimate_prompt_tokens("a" * 20, "b" * 10), 22)
        self.assertEqual(estimate_prompt_tokens("", ""), 0)

    def test_messages_sum_includes_system(self):
        # D1：system 部分必须计入（messages 口径 ≠ 仅 user）
        messages = [
            {"role": "system", "content": "s" * 15},
            {"role": "user", "content": "u" * 15},
        ]
        self.assertEqual(estimate_messages_tokens(messages), 22)
        # 非 str content 按空计，不炸
        self.assertEqual(estimate_messages_tokens([{"role": "user", "content": None}]), 0)
        self.assertEqual(estimate_messages_tokens([]), 0)


class TestSplitBatch(unittest.TestCase):
    def test_fits_unchanged(self):
        batch = [_item(i) for i in range(6)]

        def render(items):
            return "s" * 100, "u" * 100

        self.assertEqual(split_batch_by_budget(batch, render, 200), [batch])

    def test_halves_and_label_message(self):
        batch = [_item(i) for i in range(4)]

        def render(items):
            return "s" * 150, "u" * 150

        with self.assertRaises(ValueError) as ctx:
            split_batch_by_budget(batch, render, 100, item_label="摘要块")
        self.assertIn("单条摘要块仍超预算", str(ctx.exception))

    def test_default_label(self):
        batch = [_item(0)]

        def render(items):
            return "s" * 300, "u" * 0

        with self.assertRaises(ValueError) as ctx:
            split_batch_by_budget(batch, render, 100)
        self.assertIn("单条批次仍超预算", str(ctx.exception))


class TestInputBudget(unittest.TestCase):
    def test_ledger_minus_need(self):
        self.assertEqual(input_budget_for(100000, CLAMP_FLOOR), 100000 - 4096)

    def test_non_positive_raises(self):
        with self.assertRaises(ValueError):
            input_budget_for(4096, CLAMP_FLOOR)
        with self.assertRaises(ValueError):
            input_budget_for(100, 4096)


class TestClamp(unittest.TestCase):
    def test_none_derives_remaining(self):
        # est=1 → 100000−1
        self.assertEqual(clamp_output_tokens(None, 1, 100000), 99999)

    def test_none_below_floor_raises(self):
        with self.assertRaises(ValueError) as ctx:
            clamp_output_tokens(None, 99999, 100000)
        self.assertIn("总帐不足", str(ctx.exception))

    def test_explicit_small_param_untouched(self):
        # D2：floor 不适用于显式小参数（synopsis 600 / dialog_attribution 2000）
        self.assertEqual(clamp_output_tokens(600, 50000, 100000), 600)
        self.assertEqual(clamp_output_tokens(2000, 90000, 100000), 2000)

    def test_explicit_over_remaining_raises(self):
        with self.assertRaises(ValueError) as ctx:
            clamp_output_tokens(50000, 90000, 100000)
        self.assertIn("总帐不足", str(ctx.exception))

    def test_explicit_equal_remaining_ok(self):
        self.assertEqual(clamp_output_tokens(10000, 90000, 100000), 10000)


class TestProbe(unittest.TestCase):
    def setUp(self):
        _probe_cache.clear()

    def tearDown(self):
        _probe_cache.clear()

    def test_no_base_url_returns_none(self):
        class NoBase:
            pass

        class Store:
            def log_event(self, *a, **k):
                raise AssertionError("离线路径不应记事件")

        self.assertIsNone(probe_server_window(Store(), NoBase()))

    def test_success_caches_by_base_url(self):
        import httpx

        events = []

        class Store:
            def log_event(self, event, **data):
                events.append((event, data))

        client = type("C", (), {"base_url": "http://x:8000/v1", "api_key_env": None})()
        resp = unittest.mock.MagicMock()
        resp.json.return_value = {"data": [{"max_model_len": 180000}]}
        with patch.object(httpx, "get", return_value=resp) as get:
            self.assertEqual(probe_server_window(Store(), client), 180000)
            # 第二次命中缓存，不再 GET
            self.assertEqual(probe_server_window(Store(), client), 180000)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(events[0][0], "prompt_budget_probe")

    def test_failure_logs_and_raises(self):
        import httpx

        events = []

        class Store:
            def log_event(self, event, **data):
                events.append((event, data))

        client = type("C", (), {"base_url": "http://x:8000/v1", "api_key_env": None})()
        with patch.object(httpx, "get", side_effect=RuntimeError("down")):
            with self.assertRaises(ValueError):
                probe_server_window(Store(), client)
        self.assertEqual(events[0][0], "prompt_budget_probe_failed")
        # 失败不写缓存
        self.assertEqual(_probe_cache, {})


if __name__ == "__main__":
    unittest.main()

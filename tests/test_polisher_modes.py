"""polish / expand / drill 模式测试（离线）：索引输出契约 + PolisherError 上抛。

三种模式都是严格 mutation 契约：结构化错误（JSON 不可解析 / 索引不符 /
索引对象或 text 类型不符 / 空白元素）上抛 PolisherError，绝不静默原样返回。
唯一执行体是 rewrite(mode, ...)；调用方以 mode 区分行为。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.agents.polisher import POLISH_MODES, Polisher, PolisherError
from trans_novel.config import Config
from trans_novel.llm.errors import EmptyContentError
from trans_novel.llm.providers.fake import FakeClient


def _cfg():
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
        }
    )


def _ok_response(texts, key="polished"):
    return json.dumps(
        {key: [{"i": i, "text": t} for i, t in enumerate(texts)]},
        ensure_ascii=False,
    )


def _prompt_n(user: str) -> int:
    """从 user 提示词解析「共 N 段」的段数。"""
    import re

    m = re.search(r"共\s*(\d+)\s*段", user)
    return int(m.group(1)) if m else 0


def _targets_from_user(user: str) -> list[str]:
    """从 user 提示词解析编号输入列表（[0] 甲 [1] 乙 → ["甲","乙"]）。

    仅取「对应原文」区块之前的编号段，避免把原文编号也误抓进来。
    """
    import re

    head = user.split("【对应原文")[0]
    return re.findall(r"\[\d+\]\s*(\S+)", head)


def _idx_response(pairs: list[dict]) -> str:
    """构造带索引对象数组的 JSON 响应（pairs 为 [{"i":int,"text":str},…]）。"""
    return json.dumps({"polished": pairs}, ensure_ascii=False)


class TestPolisherModes(unittest.TestCase):
    def test_modes_are_polish_expand_drill(self):
        self.assertEqual(POLISH_MODES, ("polish", "expand", "drill"))

    def test_rewrite_ok_returns_equal_length(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["润色甲", "润色乙"]))
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(client.calls[-1]["tier"], "strong")

    def test_rewrite_rejects_unknown_mode_without_call(self):
        client = FakeClient()
        p = Polisher(client, _cfg())
        with self.assertRaisesRegex(ValueError, "未知润色模式"):
            p.rewrite("bogus", ["甲"])
        self.assertEqual(len(client.calls), 0)

    def test_rewrite_selects_mode_template(self):
        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "扩写" in system:
                return _ok_response(["扩写甲"])
            self.fail(f"未命中预期模板：{system[:60]}")

        client = FakeClient(handler=handler)
        Polisher(client, _cfg()).rewrite("expand", ["甲"])

    def test_rewrite_empty_returns_empty_without_call(self):
        client = FakeClient()
        p = Polisher(client, _cfg())
        self.assertEqual(p.rewrite("polish", []), [])
        self.assertEqual(len(client.calls), 0)


class TestPolisherSourceRegister(unittest.TestCase):
    """P1：傳入 sources 時驗證等長並把原文注入提示詞（語域守恆錨）。"""

    def test_sources_mismatch_raises_before_call(self):
        client = FakeClient()
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"], sources=["甲"])
        self.assertEqual(ctx.exception.reason, "source_target_mismatch")
        self.assertEqual(len(client.calls), 0)

    def test_sources_injected_into_user_prompt(self):
        def handler(messages, tier, json_mode):
            user = messages[-1]["content"]
            self.assertIn("【对应原文（供語域守恆參考）】", user)
            self.assertIn("[0] 肉棒插入", user)
            return _ok_response(["润色甲"])

        client = FakeClient(handler=handler)
        Polisher(client, _cfg()).rewrite("polish", ["润色甲"], sources=["肉棒插入"])

    def test_without_sources_keeps_legacy_prompt_shape(self):
        def handler(messages, tier, json_mode):
            user = messages[-1]["content"]
            self.assertNotIn("对应原文", user)
            return _ok_response(["润色甲"])

        client = FakeClient(handler=handler)
        Polisher(client, _cfg()).rewrite("polish", ["润色甲"])


class TestPolisherExpand(unittest.TestCase):
    def test_expand_ok_returns_equal_length(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["扩写甲", "扩写乙"]))
        p = Polisher(client, _cfg())
        out = p.rewrite("expand", ["甲", "乙"])
        self.assertEqual(out, ["扩写甲", "扩写乙"])
        self.assertEqual(client.calls[-1]["tier"], "strong")

    def test_expand_preserves_inline_newline(self):
        # 段内多段以 \n 分隔：原样保留，不拆段
        client = FakeClient(handler=lambda m, t, j: _ok_response(["首段\n次段", "乙"]))
        p = Polisher(client, _cfg())
        out = p.rewrite("expand", ["甲", "乙"])
        self.assertEqual(out, ["首段\n次段", "乙"])
        self.assertEqual(len(out), 2)  # 段数不变

    def test_expand_uses_expand_template(self):
        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            self.assertIn("扩写", system)
            self.assertIn("\\n", user)  # 提示段内换行分隔方式
            return _ok_response(["扩写甲", "扩写乙"])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        p.rewrite("expand", ["甲", "乙"])

    def test_expand_empty_returns_empty_without_call(self):
        client = FakeClient()
        p = Polisher(client, _cfg())
        self.assertEqual(p.rewrite("expand", []), [])
        self.assertEqual(len(client.calls), 0)

    def test_expand_mismatch_raises(self):
        # 模型对任何输入都返回空数组 → 整批纠偏两轮后仍失败 → 上抛 mismatch
        client = FakeClient(handler=lambda m, t, j: _ok_response([]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("expand", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_expand_malformed_json_raises(self):
        client = FakeClient(handler=lambda m, t, j: "")
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("expand", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "malformed_json")

    def test_expand_transport_error_propagates_raw(self):
        def handler(messages, tier, json_mode):
            raise RuntimeError("provider 挂了")

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(RuntimeError):
            p.rewrite("expand", ["甲", "乙"])


class TestPolisherDrill(unittest.TestCase):
    def test_drill_ok_returns_equal_length(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["精简甲", "精简乙"]))
        p = Polisher(client, _cfg())
        out = p.rewrite("drill", ["甲", "乙"])
        self.assertEqual(out, ["精简甲", "精简乙"])
        self.assertEqual(client.calls[-1]["tier"], "strong")

    def test_drill_uses_drill_template(self):
        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            self.assertIn("剃刀", system)
            return _ok_response(["精简甲", "精简乙"])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        p.rewrite("drill", ["甲", "乙"])

    def test_drill_mismatch_raises(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response([]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("drill", ["甲", "乙", "丙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")


class TestPolisherStrictContract(unittest.TestCase):
    """polish / expand / drill 共用的严格等长契约（无保守回退）。"""

    def test_polish_ok_returns_equal_length(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["润色甲", "润色乙"]))
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])

    def test_polish_mismatch_raises(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response([]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_polish_mismatch_recovered_by_corrective_retry(self):
        # 索引缺漏（段合并/漂移的结构性痕迹）→ 整批纠偏重投自愈，不拆半。
        # 模拟首次缺索引 1（off-by-one）→ 纠偏重投返回完整索引 → 等长。
        responses = [
            _ok_response(["润色甲"]),  # 缺索引 1
            _ok_response(["润色甲", "润色乙"]),
        ]
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            return responses[i]

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(state["i"], 2)  # 一次初投 + 一次纠偏重投，未拆半

    def test_structural_error_written_to_run_dir(self):
        # 结构化失败时，完整模型输出（不截断）应持久化到 <run_dir>/polish_errors.jsonl
        with tempfile.TemporaryDirectory() as d:
            client = FakeClient(handler=lambda m, t, j: _ok_response([]))  # 持续 mismatch
            p = Polisher(client, _cfg())
            p.run_dir = d
            with self.assertRaises(PolisherError):
                p.rewrite("polish", ["甲", "乙"])
            log_path = os.path.join(d, "polish_errors.jsonl")
            self.assertTrue(os.path.exists(log_path))
            with open(log_path, encoding="utf-8") as fh:
                lines = [ln for ln in fh.read().splitlines() if ln]
            self.assertTrue(lines)  # 至少一条记录
            rec = json.loads(lines[0])
            self.assertEqual(rec["reason"], "polished_mismatch")
            self.assertEqual(rec["expected"], 2)
            self.assertEqual(rec["got"], [])  # 完整内容（未截断），便于事后排查
            # 当时发送给模型的输入（含编号译文/原文）也应完整落盘
            self.assertIn("input", rec)
            self.assertIn("甲", rec["input"]["user"])
            self.assertIn("system", rec["input"])

    def test_polish_malformed_json_raises(self):
        client = FakeClient(handler=lambda m, t, j: "")
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲"])
        self.assertEqual(ctx.exception.reason, "malformed_json")

    def test_polish_transport_error_propagates_raw(self):
        def handler(messages, tier, json_mode):
            raise RuntimeError("provider 挂了")

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(RuntimeError):
            p.rewrite("polish", ["甲", "乙"])

    def test_non_string_item_raises(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["文本", 123]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_null_item_raises(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["文本", None]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_empty_item_raises(self):
        def handler(messages, tier, json_mode):
            # 按请求段数回应，确保每轮均因空白 text 失败而非索引不符。
            n = _prompt_n(messages[1]["content"])
            return _ok_response(["文本", ""] if n >= 2 else [""])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "empty_polished_item")

    def test_whitespace_only_item_raises(self):
        def handler(messages, tier, json_mode):
            n = _prompt_n(messages[1]["content"])
            return _ok_response(["文本", "   "] if n >= 2 else ["   "])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "empty_polished_item")

    def test_empty_item_recovered_via_corrective_retry(self):
        # 实测失败模式（2026-08-24 polish_errors.jsonl）：模型合并相邻段后补空串
        # 凑数 → empty_polished_item；纠偏重投后应自愈，而非直接上抛。
        responses = [
            _ok_response(["润色甲乙", ""]),  # 首投：段 [0]+[1] 合并、尾部补空
            _ok_response(["润色甲", "润色乙"]),  # 纠偏重投：恢复正常
        ]
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            return responses[i]

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(state["i"], 2)  # 恰好一次纠偏重投，未拆半

    def test_empty_item_single_segment_still_raises(self):
        # 单段批不纠偏，空白 text 直接上抛以维持非静默契约。
        client = FakeClient(handler=lambda m, t, j: _ok_response([""]))
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲"])
        self.assertEqual(ctx.exception.reason, "empty_polished_item")


class TestPolisherChunkingAndRetry(unittest.TestCase):
    """D8 分包 + 整批纠偏重投：大批次按 2/3 预算分包，不拆半。"""

    def _cfg(self, max_chars_per_batch=1800):
        return Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
                "segment": {"max_chars_per_batch": max_chars_per_batch},
            }
        )

    def test_small_batch_single_call(self):
        # 源字符 ≤ 2/3 预算 → 单次调用，不触发分包或纠偏。
        client = FakeClient(handler=lambda m, t, j: _ok_response(["润色甲", "润色乙"]))
        p = Polisher(client, self._cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(len(client.calls), 1)

    def test_large_batch_chunks_by_two_thirds_budget(self):
        # 预算 1800 → 2/3 = 1200。构造源字符总量超预算 → 分包成 ≥2 次调用，拼接等长
        long_seg = "源" * 800  # 800 字符
        targets = ["t1", "t2", "t3"]
        sources = [long_seg, long_seg, long_seg]  # 3×800 = 2400 > 1200

        def handler(messages, tier, json_mode):
            user = messages[-1]["content"]
            n = _prompt_n(user)
            return _ok_response([f"润色{i}" for i in range(n)])

        client = FakeClient(handler=handler)
        p = Polisher(client, self._cfg())
        out = p.rewrite("polish", targets, sources=sources)
        self.assertEqual(len(out), len(targets))
        self.assertGreater(len(client.calls), 1)  # 触发分包

    def test_malformed_json_recovered_by_corrective_retry(self):
        # malformed_json 走整批纠偏重投自愈（不拆半）：首次返回非法 JSON，
        # 纠偏重投返回合法完整 JSON → 等长。
        responses = [
            "这不是合法 JSON",
            _ok_response(["润色甲", "润色乙"]),
        ]
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            return responses[i]

        client = FakeClient(handler=handler)
        p = Polisher(client, self._cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(state["i"], 2)  # 一次初投 + 一次纠偏重投，未拆半

    def test_single_segment_mismatch_still_raises(self):
        # 单段仍 mismatch（空数组）→ 上抛，不无限递归
        client = FakeClient(handler=lambda m, t, j: _ok_response([]))
        p = Polisher(client, self._cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_invalid_item_not_split_raises_directly(self):
        # invalid 元素质量错误不纠偏，直接上抛（reason 保持原样）
        client = FakeClient(handler=lambda m, t, j: _ok_response(["文本", 123]))
        p = Polisher(client, self._cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")


class TestPolisherIndexedContract(unittest.TestCase):
    """带索引对象契约（2026-08-24）：{"polished":[{"i":int,"text":str},…]}。"""

    def _idx(self, pairs):
        return json.dumps({"polished": pairs}, ensure_ascii=False)

    def test_out_of_order_auto_resort(self):
        # 模型乱序返回 {i:1},{i:0} → 本地按 i 升序重排，0 次额外呼叫
        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": 1, "text": "乙"}, {"i": 0, "text": "甲"}]
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["甲", "乙"])
        self.assertEqual(len(client.calls), 1)  # 无额外重投

    def test_missing_index_raises_mismatch(self):
        client = FakeClient(handler=lambda m, t, j: _ok_response(["甲"]))  # 缺 i=1
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_duplicate_index_raises_mismatch(self):
        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": 0, "text": "甲"}, {"i": 0, "text": "甲"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_out_of_range_index_raises_mismatch(self):
        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": 0, "text": "甲"}, {"i": 2, "text": "乙"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "polished_mismatch")

    def test_non_integer_i_raises_invalid(self):
        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": "0", "text": "甲"}, {"i": 1, "text": "乙"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_missing_text_raises_invalid(self):
        client = FakeClient(
            handler=lambda m, t, j: self._idx([{"i": 0}, {"i": 1, "text": "乙"}])
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_empty_text_retries_up_to_max_rounds(self):
        # 模型持续返回空白 text → 初投 + 2 次纠偏 = 3 次呼叫后上抛（MAX_RECOVERY_ROUNDS=2）
        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": 0, "text": "甲"}, {"i": 1, "text": ""}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "empty_polished_item")
        self.assertEqual(len(client.calls), 3)

    def test_single_segment_failure_raises_without_retry(self):
        # 单段批无法纠偏（无上下文可借），任何结构化错误直接上抛
        client = FakeClient(
            handler=lambda m, t, j: self._idx([{"i": 0, "text": ""}])
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲"])
        self.assertEqual(ctx.exception.reason, "empty_polished_item")
        self.assertEqual(len(client.calls), 1)

    def test_no_chunk_split_event_emitted(self):
        # 触发纠偏重投路径，断言全程不产生拆半事件（事件名由拼接构造，避免源码字面命中）
        forbidden = "polish_" + "chunk_split"
        events: list[str] = []

        def sink(event, **data):
            events.append(event)

        client = FakeClient(
            handler=lambda m, t, j: self._idx(
                [{"i": 0, "text": "甲"}, {"i": 1, "text": ""}]
            )
        )
        client.set_event_sink(sink)
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError):
            p.rewrite("polish", ["甲", "乙"])
        self.assertNotIn(forbidden, events)


class TestPolisherEmptyContentHalve(unittest.TestCase):
    """empty_content（EmptyContentError）砍半重投一次：缩短思考长度，不盲目重投。"""

    def _raise_empty(self, messages, tier, json_mode):
        raise EmptyContentError(
            stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
        )

    def test_full_batch_halves_and_succeeds(self):
        # 17 段全批 EmptyContentError → 拆 8/9 段各重投一次成功（1 + 2 = 3 呼叫）。
        import re

        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            if i == 0:
                raise EmptyContentError(
                    stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
                )
            # 从 user 提示词解析编号原文，按半批实际段数回应，验证顺序（左半 + 右半）。
            targets = re.findall(r"\[\d+\]\s*(\S+)", messages[1]["content"])
            return _ok_response([f"润色{t}" for t in targets])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        targets = [f"段{i}" for i in range(17)]
        out = p.rewrite("polish", targets)
        self.assertEqual(out, [f"润色{target}" for target in targets])  # 左半 + 右半保序
        self.assertEqual(state["i"], 3)

    def test_half_still_empty_raises_with_cap(self):
        # 砍半后右半仍空 → 上抛，总呼叫上限 = 3（初投 + 左半成功 + 右半空），不再递归。
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            if i == 0:
                # 全批空 → 触发砍半
                raise EmptyContentError(
                    stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
                )
            if i == 2:
                # 右半（第二次递归调用）仍空 → 上抛
                raise EmptyContentError(
                    stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
                )
            # 左半成功
            return _ok_response(["润色甲"])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(EmptyContentError):
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(state["i"], 3)

    def test_single_segment_raises_without_halving(self):
        # 单段批无法砍半 → 直接上抛，仅 1 次呼叫。
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            state["i"] += 1
            raise EmptyContentError(
                stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
            )

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(EmptyContentError):
            p.rewrite("polish", ["甲"])
        self.assertEqual(state["i"], 1)

    def test_empty_content_written_to_run_dir(self):
        # 空响应须以 reason=="empty_content" 落盘 polish_errors.jsonl（含当时输入）。
        with tempfile.TemporaryDirectory() as d:
            client = FakeClient(handler=self._raise_empty)
            p = Polisher(client, _cfg())
            p.run_dir = d
            with self.assertRaises(EmptyContentError):
                p.rewrite("polish", ["甲", "乙"])
            log_path = os.path.join(d, "polish_errors.jsonl")
            self.assertTrue(os.path.exists(log_path))
            with open(log_path, encoding="utf-8") as fh:
                lines = [ln for ln in fh.read().splitlines() if ln]
            # 全批与左半各空一次；每次请求恰落一条，无重复记录。
            self.assertEqual(len(lines), 2)
            records = [json.loads(line) for line in lines]
            rec = records[0]
            self.assertEqual(rec["reason"], "empty_content")
            self.assertEqual(rec["expected"], 2)
            self.assertIn("甲", rec["input"]["user"])
            self.assertIn("system", rec["input"])
            self.assertEqual([record["expected"] for record in records], [2, 1])


class TestPolisherFloatIndexAndDuplicate(unittest.TestCase):
    """索引型别宽容 + 伪造分数索引/相邻重复段砍半恢复（2026-08-24 实测案例）。"""

    def test_float_integer_index_accepted(self):
        # i=10.0 浮点整數值 → 無損轉 int 接受，返回對應 text。
        targets = [f"段{i}" for i in range(11)]
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [
                    {"i": float(i) if i == 10 else i, "text": target}
                    for i, target in enumerate(targets)
                ]
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", targets)
        self.assertEqual(out, targets)

    def test_fractional_index_halves_and_succeeds(self):
        # i=10.5 真分數索引 → 批>1 砍半各重投一次成功（1 初投 + 2 半 = 3 呼叫）。
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            if i == 0:
                return _idx_response(
                    [{"i": 0, "text": "甲"}, {"i": 10.5, "text": "乙"}]
                )
            targets = _targets_from_user(messages[1]["content"])
            return _ok_response([f"润色{t}" for t in targets])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(state["i"], 3)

    def test_fractional_index_single_segment_raises(self):
        # 单段批遇分数索引 → 直接上抛（1 次呼叫），不砍半。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response([{"i": 0.5, "text": "甲"}])
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲"])
        self.assertEqual(ctx.exception.reason, "fractional_polished_index")
        self.assertEqual(len(client.calls), 1)

    def test_duplicate_adjacent_different_source_halves(self):
        # 相邻两段 text 相同且原文不同 → duplicate_polished_item，砍半成功。
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            i = state["i"]
            state["i"] += 1
            if i == 0:
                return _idx_response(
                    [{"i": 0, "text": "X"}, {"i": 1, "text": "X"}]
                )
            targets = _targets_from_user(messages[1]["content"])
            return _ok_response([f"润色{t}" for t in targets])

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"], sources=["srcA", "srcB"])
        self.assertEqual(out, ["润色甲", "润色乙"])
        self.assertEqual(state["i"], 3)

    def test_duplicate_adjacent_same_source_not_triggered(self):
        # 相邻 text 相同但原文也相同 → 合法（小說重複），不觸發，1 次呼叫。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"i": 0, "text": "X"}, {"i": 1, "text": "X"}]
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"], sources=["same", "same"])
        self.assertEqual(out, ["X", "X"])
        self.assertEqual(len(client.calls), 1)

    def test_non_adjacent_duplicate_not_triggered(self):
        # 不相鄰重複（中間隔其他段）→ 不觸發，1 次呼叫。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"i": 0, "text": "X"}, {"i": 1, "text": "Y"}, {"i": 2, "text": "X"}]
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙", "丙"], sources=["a", "b", "c"])
        self.assertEqual(out, ["X", "Y", "X"])
        self.assertEqual(len(client.calls), 1)

    def test_duplicate_skipped_when_sources_none(self):
        # sources is None → 無對齊依據，跳過偵測，1 次呼叫。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"i": 0, "text": "X"}, {"i": 1, "text": "X"}]
            )
        )
        p = Polisher(client, _cfg())
        out = p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(out, ["X", "X"])
        self.assertEqual(len(client.calls), 1)

    def test_missing_i_still_invalid(self):
        # 缺 i → 仍 invalid_polished_item 硬拋。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"text": "甲"}, {"i": 1, "text": "乙"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_string_i_still_invalid(self):
        # i="abc" → 仍 invalid_polished_item 硬拋。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"i": 0, "text": "甲"}, {"i": "abc", "text": "乙"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_boolean_i_still_invalid(self):
        # bool 是 int 子类，但不是合法 JSON 索引。
        client = FakeClient(
            handler=lambda m, t, j: _idx_response(
                [{"i": True, "text": "甲"}, {"i": 1, "text": "乙"}]
            )
        )
        p = Polisher(client, _cfg())
        with self.assertRaises(PolisherError) as ctx:
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(ctx.exception.reason, "invalid_polished_item")

    def test_fractional_then_empty_content_does_not_split_twice(self):
        # 分数索引已砍半后，半批 empty_content 直接上抛，不再叠加第二次砍半。
        state = {"i": 0}

        def handler(messages, tier, json_mode):
            state["i"] += 1
            if state["i"] == 1:
                return _idx_response([{"i": 0, "text": "甲"}, {"i": 1.5, "text": "乙"}])
            raise EmptyContentError(
                stage="Polisher", tier="strong", reasoning_len=100, completion_tokens=50
            )

        client = FakeClient(handler=handler)
        p = Polisher(client, _cfg())
        with self.assertRaises(EmptyContentError):
            p.rewrite("polish", ["甲", "乙"])
        self.assertEqual(state["i"], 2)


if __name__ == "__main__":
    unittest.main()

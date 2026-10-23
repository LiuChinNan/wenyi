"""标题批预算拆分与角色批级 grep 纯函数测试（10-23-title-batch-glossary-overflow R3/R4/R5）。

覆盖：
- ``estimate_prompt_tokens``：ceil 保守估算（chars / 1.4）。
- ``_split_title_batch``：超预算折半递归、单条超预算 ValueError、
  拆半后每半批重算子集（render_batch 调用次数断言）。
- ``_titles_batch_characters``：char_keys(include_target=False) 口径的
  批级 grep（source + aliases NFKC 命中；target 不参与）。
- ``_titles_batch_digests``（R5）：逐章摘要按批内项位置一一对应；
  TOC 项经 toc_entry_id 反查、spine 回退章按 index 直取、无对应章空摘要保位；
  批内全空 → 空串（字节相容）。
"""

from __future__ import annotations

import unittest

from trans_novel.pipeline.translation import (
    _PROMPT_CHARS_PER_TOKEN,
    _split_title_batch,
    _titles_batch_characters,
    _titles_batch_digests,
    estimate_prompt_tokens,
)


def _item(source: str) -> dict[str, object]:
    return {"record": {"title": source}, "source": source}


class TestEstimatePromptTokens(unittest.TestCase):
    """estimate_prompt_tokens：ceil(chars / 1.4) 保守下界。"""

    def test_ceil_math(self):
        # 30 字符 / 1.4 = 21.43 → 22
        self.assertEqual(estimate_prompt_tokens("a" * 20, "b" * 10), 22)
        # 31 字符 / 1.4 = 22.14 → 23（向上取整）
        self.assertEqual(estimate_prompt_tokens("a" * 21, "b" * 10), 23)
        # 空 prompt → 0
        self.assertEqual(estimate_prompt_tokens("", ""), 0)

    def test_ratio_constant(self):
        # 实测 408,035 字符 ≈ 180,001 tokens（≈2.27 字符/token）；
        # 1.4 为保守下界（2026-10-24 校准：CJK 散文实测 1.45，1.5 低估 3.8%），
        # estimate ≥ 真实值 → 拆半偏多安全。
        self.assertEqual(_PROMPT_CHARS_PER_TOKEN, 1.4)
        # 408,035 字符 → ceil(408035/1.4) = 291454（≥ 180,001 真实值）
        self.assertEqual(estimate_prompt_tokens("x" * 408035, ""), 291454)


class TestSplitTitleBatch(unittest.TestCase):
    """_split_title_batch：超预算折半递归；单条超预算 ValueError。"""

    def test_fits_within_budget_unchanged(self):
        batch = [_item(f"标题{i}") for i in range(6)]
        rendered = {}

        def render_batch(items):
            # 每批 6 项，system 100 字符 + user 100 字符 = 200 字符
            # → est = ceil(200/1.4) = 143 ≤ 200 预算
            rendered[len(items)] = True
            return "s" * 100, "u" * 100

        out = _split_title_batch(batch, render_batch, 200)
        self.assertEqual(out, [batch])
        self.assertEqual(len(rendered), 1)  # 只渲染一次（整批）

    def test_over_budget_splits_into_halves(self):
        batch = [_item(f"标题{i}") for i in range(8)]
        calls = []

        def render_batch(items):
            calls.append(len(items))
            # prompt 体量随批内项数增长：8 项批 chars = 100 + 250*8 = 2100
            # → est = 1500 > 1000 预算 → 拆 4+4；
            # 4 项批 chars = 100 + 250*4 = 1100 → est = 786 ≤ 1000 → 达标
            return "s" * 100, "u" * (250 * len(items))

        out = _split_title_batch(batch, render_batch, 1000)
        self.assertEqual(len(out), 2)
        self.assertEqual(len(out[0]), 4)
        self.assertEqual(len(out[1]), 4)
        # 先渲染整批（8 项）判超 → 每半批（4 项）各渲染一次重算子集
        self.assertEqual(calls, [8, 4, 4])

    def test_recursive_split_to_single(self):
        batch = [_item(f"标题{i}") for i in range(4)]
        calls = []

        def render_batch(items):
            calls.append(len(items))
            # 4 项：chars 300 → est 215 > 100 → 拆 2+2；
            # 2 项：chars 300 → est 215 > 100 → 拆 1+1；
            # 1 项：chars 300 → est 215 > 100 → ValueError
            return "s" * 150, "u" * 150

        with self.assertRaises(ValueError) as ctx:
            _split_title_batch(batch, render_batch, 100)
        self.assertIn("单条标题批仍超预算", str(ctx.exception))
        self.assertIn("chars=300", str(ctx.exception))
        self.assertIn("est_tokens=215", str(ctx.exception))
        self.assertIn("budget_tokens=100", str(ctx.exception))
        # 左半批的单条超预算即抛错，右半批不再渲染（异常传播）
        self.assertEqual(calls, [4, 2, 1])


class TestTitlesBatchCharacters(unittest.TestCase):
    """_titles_batch_characters：批级角色 grep（char_keys include_target=False 口径）。"""

    def _characters(self) -> list[dict]:
        return [
            {"source": "堀北", "target": "堀北译名", "aliases": ["堀北さん"]},
            {"source": "小夏帆", "target": "小夏帆", "aliases": []},
            {"source": "龍田川虎太郎", "target": "龙田川", "aliases": ["龍田川"]},
        ]

    def test_source_hit(self):
        # 标题含「堀北」字面（NFKC 正規化子串命中）
        titles_text = "第1章 堀北的早晨\n第2章 考试"
        mentioned = _titles_batch_characters(self._characters(), titles_text)
        self.assertEqual([c["source"] for c in mentioned], ["堀北"])

    def test_alias_hit(self):
        # 标题只含別名「堀北さん」→ 命中（aliases 参与匹配，include_target=False 仍含 aliases）
        titles_text = "番外 堀北さん的一天"
        mentioned = _titles_batch_characters(self._characters(), titles_text)
        self.assertEqual([c["source"] for c in mentioned], ["堀北"])

    def test_target_not_matched(self):
        # include_target=False：target「龙田川」（简中译名）不匹配
        # 标题含 target 字面但 source/alias 都不在 → 不命中
        titles_text = "第9章 龙田川的告别"
        mentioned = _titles_batch_characters(self._characters(), titles_text)
        self.assertEqual(mentioned, [])

    def test_nfkc_normalization(self):
        # 全角空白 \u3000 经 NFKC 正規化為普通空白；标题含 source 全名 → 命中
        titles_text = "第3章\u3000小夏帆与堀北的约定"
        mentioned = _titles_batch_characters(self._characters(), titles_text)
        sources = [c["source"] for c in mentioned]
        self.assertIn("堀北", sources)
        self.assertIn("小夏帆", sources)

    def test_empty_and_malformed(self):
        self.assertEqual(_titles_batch_characters(None, "第1章"), [])
        self.assertEqual(_titles_batch_characters([], "第1章"), [])
        # 非 dict 条目（旧 state 畸形）跳过
        mixed = [self._characters()[0], "garbage", None]
        mentioned = _titles_batch_characters(mixed, "堀北")
        self.assertEqual(len(mentioned), 1)
        # 零命中 → 空列表
        self.assertEqual(_titles_batch_characters(self._characters(), "第99章 完全无关"), [])


class TestTitlesBatchDigests(unittest.TestCase):
    """_titles_batch_digests：R5 逐章摘要按位对应（title-batch-glossary-overflow）。"""

    def test_toc_entry_resolves_via_entry_id(self):
        items = [
            {"record": {"entry_id": "e1", "title": "第1章"}, "source": "第1章"},
            {"record": {"entry_id": "e2", "title": "第2章"}, "source": "第2章"},
        ]
        text = _titles_batch_digests(items, {"e1": "摘要一", "e2": "摘要二"}, {})
        # 摘要与标题按位置一一对应（换行分隔）
        self.assertEqual(text, "摘要一\n摘要二")

    def test_spine_fallback_chapter_resolves_via_index(self):
        items = [
            {"record": {"index": 3, "title": "第4章"}, "source": "第4章"},
        ]
        text = _titles_batch_digests(items, {}, {3: "第4章摘要"})
        self.assertEqual(text, "第4章摘要")

    def test_missing_chapter_keeps_positional_alignment(self):
        # TOC 项无对应章（扉页/版权项）→ 空摘要，但空行保持位置对齐
        items = [
            {"record": {"entry_id": "cover", "title": "封面"}, "source": "封面"},
            {"record": {"index": 1, "title": "第2章"}, "source": "第2章"},
        ]
        text = _titles_batch_digests(items, {}, {1: "第2章摘要"})
        self.assertEqual(text, "\n第2章摘要")

    def test_all_empty_returns_empty_string(self):
        # 批内摘要全空 → 空串（与 render() setdefault 行为字节相容）
        items = [
            {"record": {"entry_id": "e9"}, "source": "X"},
            {"record": {"index": 9}, "source": "Y"},
        ]
        self.assertEqual(_titles_batch_digests(items, {"e9": ""}, {9: ""}), "")

    def test_malformed_record(self):
        # 旧 state 畸形记录（无 entry_id/index）→ 空摘要
        items = [{"record": {"title": "第1章"}, "source": "第1章"}]
        self.assertEqual(_titles_batch_digests(items, {}, {}), "")


if __name__ == "__main__":
    unittest.main()

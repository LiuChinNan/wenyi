"""3 個高上下文翻譯語用測試。

驗證 LLM 能否在實際段落中處理日語隱諱用字習慣。

三個測試方向：
- 委婉語：「局部」→ 私處／下腹
- 慣用語字面化：成語被作者重新 literalize
- 校園敬語：「君／醬」→ 同學（非先生／小姐）

繁簡兼容：must_contain 任一匹配即可（OR）；must_not_contain 全部不出現（AND）。
"""

from __future__ import annotations

import json
import os
import re
import unittest

import pytest
import zhconv

from trans_novel.agents import prompts
from trans_novel.agents.translator import Translator
from trans_novel.config import Config
from trans_novel.llm import build_client
from trans_novel.llm.providers.fake import FakeClient

os.environ.setdefault("API_KEY", "XXX")


def _norm(text: str) -> str:
    """統一為簡體，移除空白與標點，方便比對關鍵字。"""
    return re.sub(
        r"[^\w]", "", zhconv.convert(text.strip(), "zh-cn").lower()
    )


def _contains_any(text: str, keywords: list[str]) -> bool:
    """任一 keyword 出现在 text 中（繁簡兼容）。"""
    norm = _norm(text)
    return any(_norm(kw) in norm for kw in keywords)


def _contains_none(text: str, keywords: list[str]) -> bool:
    """所有 keyword 都不出现在 text 中（繁簡兼容）。"""
    norm = _norm(text)
    return not any(_norm(kw) in norm for kw in keywords)


# ── 測試案例 ─────────────────────────────────────────────────────────────────

_EUPHEMISM = (
    "委婉語：局部 → 私處／下腹",
    (
        "撮影が終わると、彼女は足元に落ちた細長い布をすぐ拾った。"
        "けれど、肩に掛けるための飾り布では、どうやっても足りない。"
        "胸元を押さえると腰から下が落ち着かず、そちらへ回せば今度は上が心細い。"
        "壁際まで後ずさりして、身体を斜めにしたり、片手で押さえたり。"
        "スタッフが戻ってくる気配がするたび、また持ち替える。"
        "たった一枚で局部を隠すだけなのに、すっかり四苦八苦していた。"
    ),
    ["私处", "私密处", "下腹", "隐私"],   # must_contain: 任一即可
    ["局部"],                                # must_not_contain: 全部不出现
)

_IDIOM_LITERALIZED = (
    "惯用语字面化：猫の手も借りたい",
    (
        "引越しの最中で、猫の手も借りたいほど忙しい。"
        "すると、玄関の前に猫がいて、段ボールを押し付けた。"
        "本当に猫の手を借りたんだ。"
    ),
    ["猫", "忙", "不可开交"],                # 忙 + 猫同时出现 = 字面化
    [],
)

_SCHOOL_HONORIFIC = (
    "校园敬语：君 → 同学（非先生／小姐）",
    (
        "柊木君、テストの点数、発表したよ。"
        "すごい点数だ、柊木君。クラスで一番だったね。"
    ),
    ["同学"],
    ["先生", "小姐"],
)


def _make_effect_test(case):
    title, source, must_contain, must_not_contain = case

    def test(self: "TestPragmaticEffectiveness") -> None:
        client = build_client(self.config)
        translation = self._translate_with(client, source)
        if not _contains_any(translation, must_contain):
            self.fail(
                f"原则「{title}」：译文应保留效果，需含任一「{must_contain}」\n"
                f"原文：{source}\n"
                f"译文：{translation}"
            )
        if must_not_contain and not _contains_none(translation, must_not_contain):
            self.fail(
                f"原则「{title}」：译文踩了常见误译，不应含「{must_not_contain}」\n"
                f"原文：{source}\n"
                f"译文：{translation}"
            )

    test.__name__ = f"test_{case[0].split(':')[0]}"
    test.__qualname__ = f"TestPragmaticEffectiveness.{test.__name__}"
    test.__doc__ = f"【{title}】真实 LLM 翻译应保留该语用效果。"
    return test


class TestPragmaticEffectiveness(unittest.TestCase):
    """高上下文翻译语用测试。真实 LLM（本地 vLLM）。

    标记为 llm，CI 默认跳过；本地需 `pytest --with-llm` 才执行。
    """

    pytestmark = pytest.mark.llm

    def setUp(self) -> None:
        self.config = Config.load()
        self.config.llm.tiers["strong"].options.update(
            {"thinking": False, "request_overrides": {"temperature": 0.1}}
        )

    def _translate_with(self, client, source: str) -> str:
        translator = Translator(client, self.config)
        return translator.translate_batch([source])[0]

    def test_00_harness_control(self):
        """离线控制测试：FakeClient 能驱动 Translator 并产生译文。"""

        def handler(messages, tier, json_mode):
            del messages, tier
            return json.dumps({"translations": ["测试译文"]}, ensure_ascii=False) if json_mode else ""

        out = self._translate_with(FakeClient(handler=handler), "任意日文段落。")
        self.assertEqual(out, "测试译文")


for _case in [_EUPHEMISM, _IDIOM_LITERALIZED, _SCHOOL_HONORIFIC]:
    _t = _make_effect_test(_case)
    setattr(TestPragmaticEffectiveness, f"test_{_case[0].split(':')[0]}", _t)


if __name__ == "__main__":
    unittest.main()
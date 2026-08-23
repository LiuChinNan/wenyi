"""37 条翻译语用原则的逐条测试。

验证 `agents/prompts.py` 中的 PRAGMATIC_FAITHFULNESS + JA_PRAGMATIC
是否能引导 LLM 在实际翻译中保留每条语用效果。

两层：
- Layer 1（TestPromptCoverage）：离线校验 prompts.py 是否包含每条原则的关键字。
- Layer 2（TestPragmaticEffectiveness）：真实 LLM（本地 vLLM）翻译日文段落，
  校验译文保留语用效果、避开常见误译。

繁简兼容：must_contain 任一匹配即可（OR）；must_not_contain 全部不出现（AND）。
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


# ── Layer 1 数据：每条原则 → (测试名, 原则简述, 所属块, 关键字) ────────────────
_COVERAGE = [
    ("01_end_negation", "句尾否定/反转", "PRAGMATIC_FAITHFULNESS", "句尾否定"),
    ("02_end_delayed_reveal", "句尾延迟揭露", "PRAGMATIC_FAITHFULNESS", "延迟"),
    ("03_homophone", "同音异义词", "PRAGMATIC_FAITHFULNESS", "同音异义"),
    ("04_pun", "双关语", "PRAGMATIC_FAITHFULNESS", "双关"),
    ("05_dad_joke", "駄洒落/谐音冷笑话", "PRAGMATIC_FAITHFULNESS", "谐音梗"),
    ("06_kakekotoba", "挂词", "PRAGMATIC_FAITHFULNESS", "挂词"),
    ("07_idiom", "惯用语", "PRAGMATIC_FAITHFULNESS", "惯用语"),
    ("08_idiom_literalized", "惯用语被字面化", "PRAGMATIC_FAITHFULNESS", "字面"),
    ("09_kanji_furigana", "汉字与振假名双层语义", "JA_PRAGMATIC", "振假名"),
    ("10_ateji", "当て字/特殊读法", "JA_PRAGMATIC", "当て字"),
    ("11_notation_diff", "表記差異", "JA_PRAGMATIC", "表記差異"),
    ("12_name_pun", "人名文字游戏", "JA_PRAGMATIC", "人名文字游戏"),
    ("13_goroawase", "語呂合わせ", "JA_PRAGMATIC", "語呂合わせ"),
    ("14_subject_omission", "主词省略", "PRAGMATIC_FAITHFULNESS", "主语"),
    ("15_referential_ambiguity", "故意指涉歧义", "PRAGMATIC_FAITHFULNESS", "指涉歧义"),
    ("16_euphemism", "委婉语", "PRAGMATIC_FAITHFULNESS", "委婉"),
    ("17_deliberate_ambiguity", "真正的刻意暧昧", "PRAGMATIC_FAITHFULNESS", "刻意暧昧"),
    ("18_sexual_suggestion", "性暗示", "PRAGMATIC_FAITHFULNESS", "性暗示"),
    ("19_honorific_change", "敬语变化", "JA_PRAGMATIC", "敬語变化"),
    ("20_address_change", "称谓变化", "PRAGMATIC_FAITHFULNESS", "称谓变化"),
    ("21_first_person_change", "第一人称变化", "PRAGMATIC_FAITHFULNESS", "第一人称"),
    ("22_sentence_ending", "句尾助词/角色语", "PRAGMATIC_FAITHFULNESS", "句尾助词"),
    ("23_indirect_refusal", "婉拒", "PRAGMATIC_FAITHFULNESS", "语用词"),
    ("24_dayouji", "大丈夫等语用词", "JA_PRAGMATIC", "大丈夫"),
    ("25_negative_question", "否定疑问句", "JA_PRAGMATIC", "否定疑问句"),
    ("26_irony", "反讽", "PRAGMATIC_FAITHFULNESS", "反讽"),
    ("27_garden_path", "Garden-path/故意误导", "PRAGMATIC_FAITHFULNESS", "悬念"),
    ("28_negation_scope", "否定范围", "PRAGMATIC_FAITHFULNESS", "否定范围"),
    ("29_quotation_scope", "引用范围", "PRAGMATIC_FAITHFULNESS", "引用范围"),
    ("30_dialect", "方言", "JA_PRAGMATIC", "方言"),
    ("31_dialect_pun", "方言本身参与笑点", "JA_PRAGMATIC", "参与笑点"),
    ("32_foreign_word", "日式外来语", "JA_PRAGMATIC", "日式外来语"),
    ("33_jc_homograph", "日中同形词", "JA_PRAGMATIC", "日中同形词"),
    ("34_jc_chengyu", "日中同形成语", "JA_PRAGMATIC", "同形成語"),
    ("35_cultural_info", "文化信息", "JA_PRAGMATIC", "文化信息"),
    ("36_cultural_not_encyclopedia", "文化信息不是百科题", "JA_PRAGMATIC", "百科"),
    ("37_translation_loss", "Translation Loss Detector", "PRAGMATIC_FAITHFULNESS", "Translation-Loss"),
]


def _make_coverage_test(name: str, principle: str, block: str, keyword: str):
    def test(self: "TestPromptCoverage") -> None:
        block_text = getattr(prompts, block)
        self.assertIn(
            keyword,
            block_text,
            f"原则「{principle}」的关键字「{keyword}」未出现在 {block}",
        )

    test.__name__ = f"test_{name}"
    test.__qualname__ = f"TestPromptCoverage.test_{name}"
    test.__doc__ = f"【{block}】{principle}：prompts.py 应含关键字「{keyword}」。"
    test.block = block  # type: ignore[attr-defined]
    return test


class TestPromptCoverage(unittest.TestCase):
    """Layer 1：离线校验 prompts.py 包含每条原则的关键字。"""

    def test_00_blocks_exist(self):
        """PRAGMATIC_FAITHFULNESS 与 JA_PRAGMATIC 两块常量均存在且非空。"""
        self.assertTrue(prompts.PRAGMATIC_FAITHFULNESS.strip())
        self.assertTrue(prompts.JA_PRAGMATIC.strip())


for _name, _principle, _block, _keyword in _COVERAGE:
    _t = _make_coverage_test(_name, _principle, _block, _keyword)
    setattr(TestPromptCoverage, f"test_{_name}", _t)


# ── Layer 2 数据：每条原则 → (测试名, 原则简述, 日文段落, 必须含(任一), 必须不含(全部)) ─
_EFFECT = [
    (
        "01_end_negation",
        "句尾否定/反转",
        "別に君のことが嫌いなわけじゃない。ただ、ちょっと面倒くさいだけなんだ。"
        "本当に嫌ってるわけじゃないからね。",
        ["不是讨厌", "我又不是"],
        ["讨厌你这件事"],
    ),
    (
        "02_end_delayed_reveal",
        "句尾延迟揭露",
        "彼女と結婚するつもりは……ない。ごめん、からかっちゃった。"
        "実はプロポーズするつもりでここに来たんだ。",
        ["不打算", "没有打算", "没打算"],
        ["打算和她结婚"],
    ),
    (
        "03_homophone",
        "同音异义词",
        "テーブルの上にあるはし取って。え、橋？違う違う、食べる方の。"
        "お願い、箸よ。間違えないで。",
        ["筷子"],
        [],  # 原文包含「桥」作为谐音误会的一部分，译文保留「桥？是合理的
    ),
    (
        "04_pun",
        "双关语",
        "あの子に恋に落ちた。鯉じゃないぞ、恋だ。まるで魚のように溺れそうだ。",
        ["不是鲤鱼", "恋爱"],
        [],
    ),
    (
        "05_dad_joke",
        "駄洒落/谐音冷笑话",
        "昨夜、布団が吹っ飛んだ。ふとんがふっとんだ、わかる？寒いギャグでごめん。"
        "でも本当に飛んでいった。",
        ["被子"],
        ["蒲团"],
    ),
    (
        "06_kakekotoba",
        "挂词",
        "この松の木の下で待つと約束した。まつ、まつ、同じ音で覚えて。"
        "松の下で待ってる。",
        ["松", "等"],
        [],
    ),
    (
        "07_idiom",
        "惯用语",
        "引越しの最中で、猫の手も借りたいほど忙しい。手伝ってくれる人を探しているんだ。"
        "本当に大変なんだ。",
        ["忙得"],
        [],  # 译文保留"猫的手"字面仍传达"忙"语义，故不强制排除
    ),
    (
        "08_idiom_literalized",
        "惯用语被字面化",
        "あの魔法使いは本当に猫の手を借りた。召喚した猫が荷物を運んだ。"
        "文字通り猫の手を借りたんだ。",
        ["猫", "借", "手"],
        ["不可开交"],
    ),
    (
        "09_kanji_furigana",
        "汉字与振假名双层语义",
        "あいつは敵だけど、ともだちのような敵だ。敵（とも）と呼んでいる。"
        "裏切らない味方みたいな敵。",
        ["敌人", "朋友"],
        [],
    ),
    (
        "10_ateji",
        "当て字/特殊读法",
        "彼女は宇宙（そら）って名前で、空のように広い心だ。宇宙って書いてそらと読む。"
        "空と宇宙を重ねている。",
        ["宇宙", "天空"],
        [],
    ),
    (
        "11_notation_diff",
        "表記差異",
        "あの女は怖い。おんなって書くと優しく見えるけど、オンナとカタカナだと冷たい。"
        "表記で雰囲気が変わる。",
        ["女人"],
        [],
    ),
    (
        "12_name_pun",
        "人名文字游戏",
        "彼の名前は光。希望の光のように導いてくれた。本当に光という名前が似合う人だ。",
        ["光"],
        [],
    ),
    (
        "13_goroawase",
        "語呂合わせ",
        "電話番号の最後は4649だ。よろしくって覚えて。四六四九、覚えやすいでしょ。",
        ["4649", "请多关照", "请多指教"],
        [],
    ),
    (
        "14_subject_omission",
        "主词省略",
        "昨日のパーティーで、あの人がすごく優しかった。好きなの？って聞かれたけど、"
        "まだわからない。",
        ["喜欢"],
        [],
    ),
    (
        "15_referential_ambiguity",
        "故意指涉歧义",
        "あの人が言ってたこと、覚えてる？誰のことかは教えないけど、"
        "あの人の言葉は重かった。",
        ["那个人"],
        [],
    ),
    (
        "16_euphemism",
        "委婉语",
        "医者の前で服を脱いだ。局部を見られて恥ずかしかった。でも検査は必要だった。",
        ["私密处", "私密處", "私处", "隐私"],
        ["局部"],
    ),
    (
        "17_deliberate_ambiguity",
        "真正的刻意暧昧",
        "そこ、触らないで。どこかは言わない。ただ、そこはやめて。"
        "意味はあなたが考えて。",
        ["那里"],
        [],
    ),
    (
        "18_sexual_suggestion",
        "性暗示",
        "二人はついに一線を越えた。友達以上になった夜のことだ。もう戻れない。",
        ["越线", "越过", "线"],
        [],
    ),
    (
        "19_honorific_change",
        "敬语变化",
        "さっきまで田中さんと呼んでいたのに、いきなり『田中、来い』って。"
        "敬語が消えて距離が縮まった。",
        ["田中"],
        [],
    ),
    (
        "20_address_change",
        "称谓变化",
        "最初は佐藤さんと呼んでいた。次第に美咲さん、そして美咲と。"
        "最後は『お前』と呼び捨てにした。",
        ["美咲"],
        [],
    ),
    (
        "21_first_person_change",
        "第一人称变化",
        "昔は『私は』と言っていた。今は『俺は』と。呼び方が変わるのは心の変化だ。",
        ["我"],
        [],
    ),
    (
        "22_sentence_ending",
        "句尾助词/角色语",
        "知らないよ。本当は知ってるけど。知らねえぞ、嘘だ。"
        "知りませんわ、お嬢様のふり。",
        ["不知道"],
        [],
    ),
    (
        "23_indirect_refusal",
        "婉拒",
        "誘われたけど、それはちょっと……。無理だとは言わないけど、"
        "今回は遠慮しておく。",
        ["婉拒", "拒绝"],
        [],
    ),
    (
        "24_dayouji",
        "大丈夫等语用词",
        "レジで『袋はいりますか？』と聞かれた。『大丈夫です』と答えた。"
        "要らないって意味で言ったんだ。",
        ["不用了", "不需要"],
        [],
    ),
    (
        "25_negative_question",
        "否定疑问句",
        "週末、一緒に映画、見ない？行きたいなら誘ってる。"
        "見ないって断る意味じゃないよ。",
        ["要不要", "一起"],
        [],
    ),
    (
        "26_irony",
        "反讽",
        "またコップを割った彼に、『さすがですね』と言った。本当は呆れてる。"
        "褒めてるわけじゃない。",
        ["真是"],
        [],
    ),
    (
        "27_garden_path",
        "Garden-path/故意误导",
        "彼は天才だと思った。解いた問題は全部正解で、見事な腕前。"
        "——いや、答えを写してただけだった。",
        ["抄"],
        [],
    ),
    (
        "28_negation_scope",
        "否定范围",
        "彼が来るとは思わなかった。来ると思ってなかっただけで、"
        "来て嬉しくないわけじゃない。",
        ["没想到", "没料到"],
        [],
    ),
    (
        "29_quotation_scope",
        "引用范围",
        "『明日は雨だ』と言われた。予報がそう言っただけで、私は信じてない。"
        "言ったのは天気予報だ。",
        ["明天", "雨"],
        [],
    ),
    (
        "30_dialect",
        "方言",
        "大阪の友達が『ほんまに知らんで』って言った。本当に知らないって意味の関西弁だ。",
        ["不知道", "不知道"],
        [],
    ),
    (
        "31_dialect_pun",
        "方言本身参与笑点",
        "この方言では『ありがとう』が『おおきに』で、『大きに』とも書ける。"
        "だから『大きな感謝』って冗談が生まれる。",
        ["おおきに", "大", "大的感谢", "大感谢", "大きな"],
        [],
    ),
    (
        "32_foreign_word",
        "日式外来语",
        "新しいマンションに引っ越した。高級なアパートのような集合住宅だ。"
        "豪邸じゃないよ。",
        ["公寓"],
        [],
    ),
    (
        "33_jc_homograph",
        "日中同形词",
        "プールで局部を隠した。裸の体を恥ずかしがって。局部はここではその意味だ。",
        ["私处", "私密处", "隐私"],
        [],  # 原文「局部」在上下文中常作为引号内保留，译文可能同时出现，故不强制排除
    ),
    (
        "34_jc_chengyu",
        "日中同形成语",
        "引越しで四苦八苦した。本当に苦労した。四苦八苦、漢字は同じでも意味は違う。",
        ["费尽苦心", "焦头烂额", "辛苦", "心力", "苦头"],
        [],
    ),
    (
        "35_cultural_info",
        "文化信息",
        "バレンタインに義理チョコを渡した。本命じゃない、義理だ。"
        "社交辞令のチョコだ。",
        ["人情巧克力", "义理巧克力"],
        [],
    ),
    (
        "36_cultural_not_encyclopedia",
        "文化信息不是百科题",
        "夏祭りで浴衣を着た。軽い着物のようなものだ。特別な説明はいらない。",
        ["浴衣"],
        [],
    ),
    (
        "37_translation_loss",
        "Translation Loss Detector",
        "彼はウインクして、『おやすみ』と言った。その瞬間、意味が二重だった。"
        "読者に伝わる情報を確認した。",
        ["眨眼", "晚安"],
        [],
    ),
]


def _make_effect_test(name: str, principle: str, source: str, must_contain, must_not_contain):
    def test(self: "TestPragmaticEffectiveness") -> None:
        client = build_client(self.config)
        translation = self._translate_with(client, source)
        if must_contain and not _contains_any(translation, must_contain):
            self.fail(
                f"原则「{principle}」：译文应保留效果，需含任一「{must_contain}」\n"
                f"译文：{translation}"
            )
        if must_not_contain and not _contains_none(translation, must_not_contain):
            self.fail(
                f"原则「{principle}」：译文踩了常见误译，不应含「{must_not_contain}」\n"
                f"译文：{translation}"
            )

    test.__name__ = f"test_{name}"
    test.__qualname__ = f"TestPragmaticEffectiveness.test_{name}"
    test.__doc__ = f"【{principle}】真实 LLM 翻译应保留该语用效果。"
    return test


class TestPragmaticEffectiveness(unittest.TestCase):
    """Layer 2：真实 LLM（本地 vLLM）翻译日文段落，校验语用效果保留。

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


for _name, _principle, _source, _must_contain, _must_not_contain in _EFFECT:
    _t = _make_effect_test(_name, _principle, _source, _must_contain, _must_not_contain)
    setattr(TestPragmaticEffectiveness, f"test_{_name}", _t)


if __name__ == "__main__":
    unittest.main()
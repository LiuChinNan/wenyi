"""术语 type 分类指南（_TERM_TYPE_GUIDE）单一来源与三处注入一致性测试。

覆盖 08-28-term-type-guide 的 R1（26 類型描述 + SETTING 虛構規則 + TERM 禁 catch-all）
与 R3（guide 類型名 ⊆ 白名單；三模板皆注入 guide）。
"""

import re

import pytest

from trans_novel.agents import prompts
from trans_novel.glossary.store import (
    TERM_TYPE_PRIMARY_ORDER,
    TERM_TYPE_PRIMARY_SET,
)

GUIDE = prompts._TERM_TYPE_GUIDE


def test_guide_has_no_dollar_placeholder():
    # safe_substitute 不递归；guide 不得含 $ 占位符，否则渲染后残留未替换 token。
    assert "$" not in GUIDE
    assert '"' not in GUIDE
    assert "日文" not in GUIDE
    assert "台灣繁體中文" not in GUIDE


def test_guide_covers_all_whitelist_types():
    for t in TERM_TYPE_PRIMARY_ORDER:
        assert t in GUIDE, f"白名單類型 {t} 未出現在 _TERM_TYPE_GUIDE"


def test_guide_type_names_subset_of_whitelist():
    # guide 中出現的類型名必須全部在白名單內（不得引入白名單外類型）。
    tokens = re.findall(r"[A-Z][A-Z_]{1,}", GUIDE)
    extra = [t for t in tokens if t not in TERM_TYPE_PRIMARY_SET]
    assert not extra, f"guide 含白名單外類型名：{extra}"


def test_guide_has_setting_fiction_rule_and_term_guard():
    assert "本書虛構/原創產物" in GUIDE
    assert "不歸 SETTING" in GUIDE
    assert "禁止以 TERM 當 catch-all" in GUIDE


def test_guide_has_at_least_three_type_lines():
    # 每行以「TYPE=描述」形式；至少 3 行類型描述。
    lines = [ln for ln in GUIDE.splitlines() if re.match(r"^[A-Z][A-Z_]*=", ln)]
    assert len(lines) >= 3


def test_guide_has_phonetic_and_posture_lines():
    """09-30-prompt-subtypes-posture：四行新 subtypes 在 guide 中。"""
    assert "擬音語（有聲）(giongo)" in GUIDE
    assert "擬態語（無聲狀態/動態/質感）(gitaigo)" in GUIDE
    assert "擬情語（心理/情緒）(gijougo)" in GUIDE
    assert "姿勢/體態(posture)" in GUIDE
    assert "抱く→ACTION" in GUIDE
    assert "仰向け→posture" in GUIDE
    assert "眠り→STATE" in GUIDE


@pytest.mark.parametrize(
    "name",
    ["analyzer_system", "vote_merge_term_system", "glossary_extractor_system"],
)
def test_template_injects_guide(name):
    out = prompts.render(name, src="ja", tgt="zh_TW")
    # V2：三模板皆注入 guide（含 SETTING 虛構規則句 + ≥3 類型描述句）。
    assert GUIDE in out
    assert "本書虛構/原創產物" in out
    assert "服食ウイルス" in out
    assert "$" not in out
    assert out.index(GUIDE) < out.index("仅输出 JSON")
    # 09-30：四行新 subtypes 亦注入三模板
    assert "擬音語（有聲）(giongo)" in out
    assert "擬態語（無聲狀態/動態/質感）(gitaigo)" in out
    assert "擬情語（心理/情緒）(gijougo)" in out
    assert "姿勢/體態(posture)" in out

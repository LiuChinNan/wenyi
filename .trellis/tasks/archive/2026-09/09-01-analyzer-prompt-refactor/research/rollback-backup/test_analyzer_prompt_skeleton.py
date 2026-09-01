"""分析模板四段骨架守衛測試（design §6）。

驗證：
1. 4 分析模板（analyzer_system/analyzer_user/analyzer_chapter_system/analyzer_chapter_user）
   渲染結果無裸 $ 佔位殘留。
2. 身份句計數 == 1（spec §3 驗證式）。
3. JSON 示例花括號配對可解析（spec §8）。
4. 無「守序中立陣營的守序中立陣營的」重複。
5. 分析模板無簡體標記詞。
6. 輸出鍵集合不變（對照 _ANALYSIS_TOP_LEVEL_KEYS）。
"""

from __future__ import annotations

import json
import re

from trans_novel.agents import prompts as prompts_mod

# 4 個分析模板名
_ANALYZER_TEMPLATES = [
    "analyzer_system",
    "analyzer_user",
    "analyzer_chapter_system",
    "analyzer_chapter_user",
]

# 身份句標記（spec §3 驗證式）——新骨架身份行以「你是守序中立陣營」開頭
_IDENTITY_MARKERS = ["你是守序中立陣營"]

# 已知模板變數（非殘留，是 user 模板的動態佔位）
_KNOWN_VARS = {"$sample", "$book_brief", "$known_context", "$source"}

# 簡體標記詞（分析模板新寫文字須繁體）
_SIMP_WORDS = ["术语", "输出", "小说", "书级", "汇总", "请", "仅"]


def _render_all() -> dict[str, str]:
    """渲染 4 個分析模板（src=ja, tgt=zh_TW）。"""
    return {
        name: prompts_mod.render(name, src="ja", tgt="zh_TW")
        for name in _ANALYZER_TEMPLATES
    }


def test_no_bare_dollar_residual() -> None:
    """渲染結果不得含裸 $ 佔位殘留（safe_substitute 單趟替換守衛；src=ja 與 src=en）。"""
    for src in ("ja", "en"):
        for name in _ANALYZER_TEMPLATES:
            text = prompts_mod.render(name, src=src, tgt="zh_TW")
            # 找 $xxx 模式（$ 後跟字母/下劃線），排除已知模板變數
            bare = [m for m in re.findall(r"\$[a-zA-Z_]\w*", text) if m not in _KNOWN_VARS]
            assert not bare, f"{name} src={src}: 裸佔位殘留 {bare}"


def test_no_language_specific_rules_for_en() -> None:
    """src=en 渲染不得含日文專屬規則字樣（spec §6：模板對任意 src/tgt 成立）。"""
    for name in ("analyzer_system", "analyzer_chapter_system"):
        text = prompts_mod.render(name, src="en", tgt="zh_TW")
        assert "日文假名" not in text, f"{name} src=en: 含日文專屬規則"
        assert "々" not in text.split("【術語 type 分類指南】")[0], (
            f"{name} src=en: target 規則區含日文專屬字符"
        )


def test_identity_sentence_count() -> None:
    """身份句恰好 1 句（spec §3 驗證式）——僅 system 模板含身份行。"""
    rendered = _render_all()
    for name, text in rendered.items():
        if "system" not in name:
            continue  # user 模板無身份行
        count = sum(text.count(m) for m in _IDENTITY_MARKERS)
        assert count == 1, f"{name}: 身份句計數={count}（期望 1）"


def test_json_examples_valid() -> None:
    """JSON 示例花括號配對可解析（spec §8 守衛）。"""
    rendered = _render_all()
    for name, text in rendered.items():
        bad_blocks = _find_malformed_json_blocks(text)
        # 豁免：vote_merge_character_system rule 5 的中文偽 JSON 示意（不在此 4 模板範圍）
        assert not bad_blocks, f"{name}: 畸形 JSON 塊 {bad_blocks}"


def test_no_duplicated_persona() -> None:
    """無「守序中立陣營的守序中立陣營的」重複（R1b 修復驗證）。"""
    rendered = _render_all()
    for name, text in rendered.items():
        assert "守序中立陣營的守序中立陣營的" not in text, f"{name}: persona 片段重複"
        # 也檢查 CHAPTER_DIGEST_SYSTEM（範圍外模板，R1b 修復）
    digest = prompts_mod.render("chapter_digest_system", src="ja", tgt="zh_TW")
    assert "守序中立陣營的守序中立陣營的" not in digest, "chapter_digest_system: persona 片段重複"


def test_no_simplified_markers() -> None:
    """分析模板無簡體標記詞（design §5 簡繁統一繁體）。"""
    rendered = _render_all()
    for name, text in rendered.items():
        found = [w for w in _SIMP_WORDS if w in text]
        assert not found, f"{name}: 含簡體標記詞 {found}"


def test_chapter_system_length_budget() -> None:
    """AC3：逐章 system ≤3500 字（基線 4901；短值 schema 恢復生產後回落此區間）。"""
    text = prompts_mod.render("analyzer_chapter_system", src="ja", tgt="zh_TW")
    assert len(text) <= 3500, f"analyzer_chapter_system len={len(text)} > 3500"


def test_output_key_sets_unchanged() -> None:
    """輸出 JSON 鍵集合不變（R2 契約）。"""
    from trans_novel.agents.analyzer import _ANALYSIS_TOP_LEVEL_KEYS

    # 書級：prompt 含 content_rating，host 白名單（11 鍵）同樣保留（2026-09-01 修復：
    # 舊 10 鍵白名單誤濾 content_rating，rich_bible_brief 的「內容分級」消費端斷糧）
    book = prompts_mod.render("analyzer_system", src="ja", tgt="zh_TW")
    expected_book_keys = set(_ANALYSIS_TOP_LEVEL_KEYS)
    assert "content_rating" in expected_book_keys
    book_keys = _extract_top_level_keys(book)
    assert book_keys == expected_book_keys, (
        f"analyzer_system 頂層鍵 {book_keys} ≠ 期望 {expected_book_keys}"
    )

    # 逐章：characters/terms/style_note + 6 風格鍵
    ch = prompts_mod.render("analyzer_chapter_system", src="ja", tgt="zh_TW")
    ch_keys = _extract_top_level_keys(ch)
    expected_chapter_keys = {
        "characters", "terms", "style_note",
        "tone", "narration", "pacing", "register", "dialogue_style", "rhetoric",
    }
    assert ch_keys == expected_chapter_keys, (
        f"analyzer_chapter_system 頂層鍵 {ch_keys} ≠ 期望 {expected_chapter_keys}"
    )


# ── 輔助函數 ───────────────────────────────────────────────────────────────

def _find_malformed_json_blocks(text: str) -> list[str]:
    """括號配對掃描：找花括號塊，嘗試 json.loads，失敗者列入。"""
    bad: list[str] = []
    for m in re.finditer(r"\{", text):
        start = m.start()
        depth = 0
        in_str: str | None = None
        end = None
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if c == "\\":
                    continue
                if c == in_str:
                    in_str = None
                continue
            if c in "\"'":
                in_str = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            continue
        block = text[start:end]
        try:
            json.loads(block)
        except Exception:
            bad.append(block)
    return bad


def _extract_top_level_keys(rendered: str) -> set[str]:
    """從渲染文本中提取 JSON 示例的頂層鍵名（只取最外層）。"""
    # 找最外層 JSON 塊（花括號配對掃描，取 depth 0→1 的起點）
    start = rendered.find('{')
    if start == -1:
        return set()
    depth = 0
    in_str = None
    end = None
    for i in range(start, len(rendered)):
        c = rendered[i]
        if in_str:
            if c == "\\":
                continue
            if c == in_str:
                in_str = None
            continue
        if c in "\"'":
            in_str = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        return set()
    block = rendered[start:end]
    try:
        data = json.loads(block)
        return set(data.keys())
    except Exception:
        return set()

"""分析模板 V0.5 回退守衛測試（2026-09-01 主上裁決：C1 精調版停機，回退 V0.5）。

保留仍有效的契約守衛：
1. 4 分析模板渲染無裸 $ 佔位殘留（spec §2 safe_substitute 單趟）。
2. 身份句恰好 1 句（spec §3 驗證式，V0.5 身份 = 「你是精通…」）。
3. JSON 示例花括號配對可解析（spec §8 守衛）。
4. 無「守序中立陣營的守序中立陣營的」重複（含 CHAPTER_DIGEST_SYSTEM 的 :999 修復）。
5. 輸出鍵集合 = host 白名單（15 鍵，含 content_rating、world_setting、r18_*——2026-09-01 白名單修復）。
6. src=en 不含日文專屬規則字樣（spec §6：$target_rules 佔位注入）。

已移除的 C1 風格斷言（簡體標記掃描 / ≤3500 長度預算 / 新骨架 identity 標記）——
V0.5 為簡繁混寫、4901 字、舊身份句，皆為主上裁決的回退基準，不再守衛。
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

# 身份句標記（spec §3 驗證式）——V0.5 身份行以「你是精通」開頭
_IDENTITY_MARKERS = ["你是精通", "你是一位"]

# 已知模板變數（非殘留，是 user 模板的動態佔位）
_KNOWN_VARS = {"$sample", "$book_brief", "$known_context", "$source"}


def _render_all() -> dict[str, str]:
    """渲染 4 個分析模板（src=ja, tgt=zh_TW）。"""
    return {
        name: prompts_mod.render(name, src="ja", tgt="zh_TW")
        for name in _ANALYZER_TEMPLATES
    }


def _find_malformed_json_blocks(text: str) -> list[str]:
    """掃「仅输出 JSON：」後第一個花括號塊，逐塊 json.loads 驗證。"""
    bad: list[str] = []
    for marker in ("仅输出 JSON：", "僅輸出 JSON："):
        idx = 0
        while True:
            i = text.find(marker, idx)
            if i < 0:
                break
            rest = text[i + len(marker):]
            start = rest.find("{")
            if start < 0:
                idx = i + len(marker)
                continue
            depth = 0
            end = None
            for j, ch in enumerate(rest[start:], start=start):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = j + 1
                        break
            if end is None:
                bad.append(rest[start:start + 80])
                idx = i + len(marker)
                continue
            block = rest[start:end]
            try:
                json.loads(block)
            except json.JSONDecodeError:
                bad.append(block[:80])
            idx = i + len(marker) + end
    return bad


def test_no_bare_dollar_residual() -> None:
    """渲染結果不得含裸 $ 佔位殘留（safe_substitute 單趟替換守衛；src=ja 與 src=en）。"""
    for src in ("ja", "en"):
        for name in _ANALYZER_TEMPLATES:
            text = prompts_mod.render(name, src=src, tgt="zh_TW")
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
        assert not bad_blocks, f"{name}: 畸形 JSON 塊 {bad_blocks}"


def test_no_duplicated_persona() -> None:
    """無「守序中立陣營的守序中立陣營的」重複（含 CHAPTER_DIGEST_SYSTEM 的 :999 修復）。"""
    rendered = _render_all()
    for name, text in rendered.items():
        assert "守序中立陣營的守序中立陣營的" not in text, f"{name}: persona 片段重複"
    digest = prompts_mod.render("chapter_digest_system", src="ja", tgt="zh_TW")
    assert "守序中立陣營的守序中立陣營的" not in digest, "chapter_digest_system: persona 片段重複"


def test_output_key_sets_unchanged() -> None:
    """輸出鍵集合 = host 白名單（11 鍵含 content_rating；逐章 = 證據鍵 + 6 風格鍵）。"""
    from trans_novel.agents.analyzer import _ANALYSIS_TOP_LEVEL_KEYS

    book = prompts_mod.render("analyzer_system", src="ja", tgt="zh_TW")
    book_keys = _extract_top_level_keys(book)
    assert book_keys == set(_ANALYSIS_TOP_LEVEL_KEYS), (
        f"analyzer_system 頂層鍵 {book_keys} ≠ 白名單 {set(_ANALYSIS_TOP_LEVEL_KEYS)}"
    )
    assert "content_rating" in book_keys, "書級鍵缺 content_rating（白名單修復對齊）"

    ch = prompts_mod.render("analyzer_chapter_system", src="ja", tgt="zh_TW")
    ch_keys = _extract_top_level_keys(ch)
    expected_chapter_keys = {
        "characters", "terms", "style_note",
        "tone", "narration", "pacing", "register", "dialogue_style", "rhetoric",
    }
    assert ch_keys == expected_chapter_keys, (
        f"analyzer_chapter_system 頂層鍵 {ch_keys} ≠ 期望 {expected_chapter_keys}"
    )


def _extract_top_level_keys(text: str) -> set[str]:
    """從「仅输出 JSON：」示例提取頂層鍵集合。"""
    for marker in ("仅输出 JSON：", "僅輸出 JSON："):
        i = text.find(marker)
        if i >= 0:
            break
    else:
        return set()
    rest = text[i + len(marker):]
    start = rest.find("{")
    if start < 0:
        return set()
    depth = 0
    end = None
    for j, ch in enumerate(rest[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = j + 1
                break
    if end is None:
        return set()
    try:
        data = json.loads(rest[start:end])
    except json.JSONDecodeError:
        return set()
    return set(data.keys()) if isinstance(data, dict) else set()

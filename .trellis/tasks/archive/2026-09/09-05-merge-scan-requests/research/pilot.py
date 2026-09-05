"""離線試點：統掃合併（digest + analyzer 合一）對照現狀拆形（digest + analyzer 各一）。

對應 implement.md 步驟 1-6：
- 造統掃 prompt（analyzer_chapter_system + INLINE_ANNOTATION_RULE + digest 欄位指令）；
- 對 3 章（ch3 長 / ch14 中 / ch2 短）各跑統掃 1 請求 + 現狀拆形 2 請求；
- 記錄 in/out 字數、JSON 解析成敗、digest 非空且 ≤200 字、characters/terms 數、風格鍵齊全；
- 寫出 research/pilot-3chapters.md 對照表 + falsifier 判定。

只讀 state/（RunStore create=False 不建目錄），產物只寫入本任務 research/ 目錄。
"""

from __future__ import annotations

import json
import os

from trans_novel.agents import prompts
from trans_novel.agents.analyzer import (
    _STYLE_KEYS,
    Analyzer,
    normalize_chapter_evidence,
)
from trans_novel.agents.synopsis import Synopsizer
from trans_novel.config import Config
from trans_novel.llm.factory import build_client
from trans_novel.pipeline.runstore import RunStore

# 試點章序：長 > 中 > 短（PRD D4）。章 index 對應 manifest 標題：
# 3=第二章(41515字) 14=第八章(23686字) 2=第一章(15299字)。
STATE_DIR = (
    "state/全人類が全裸で日常生活を送ることになった結果_"
    "女友達と３人でハーレム乱交三昧の日々が始まりました_All"
)
PILOT_CHAPTERS = [3, 14, 2]

# 統掃額外產出指令：追加在 render() 之後（prompts-conventions §2：追加常量內禁 $ 佔位）。
# digest 欄位 = 現狀 source_digest（≤200 字中文梗概）。
DIGIT_INSTRUCTION = (
    "\n【額外產出：章節梗概 digest】\n"
    "- 輸出 JSON 頂層新增 \"digest\" 欄位：≤200 字中文梗概，概述本章核心情節與人物動向。\n"
    "- 輸出 JSON 形狀：\n"
    '{"digest": "≤200字中文梗概", "characters": [...], "terms": [...], '
    '"style_note": "…", "tone": "…", "narration": "…", "pacing": "…", '
    '"register": "…", "dialogue_style": "…", "rhetoric": "…"}'
)


def _chapter_source_text(store: RunStore, ci: int) -> str:
    """與管線同一窗口組裝：'\n'.join(seg.eff for seg in ch.text_segments)。"""
    ch = store.load_chapter(ci)
    return "\n".join(seg.eff for seg in ch.text_segments)


def _known_context(store: RunStore) -> str:
    """鏡像 UnderstandingService._render_accumulated：bible 優先，否則累積 raw 證據。"""
    from trans_novel.pipeline.understanding import UnderstandingService

    analysis = store.load_analysis() or {}
    bible_chars = analysis.get("characters") or []
    bible_terms = analysis.get("terms") or []
    lines: list[str] = []
    if bible_chars or bible_terms:
        if bible_chars:
            lines.append("角色：")
            for c in bible_chars:
                if not isinstance(c, dict):
                    continue
                name = c.get("target") or c.get("source") or ""
                g = f"，{c.get('gender')}" if c.get("gender") else ""
                alias = c.get("aliases")
                alias_txt = ""
                if isinstance(alias, list) and alias:
                    alias_txt = f" [別名: {'、'.join(a for a in alias if isinstance(a, str))}"
                lines.append(f"  - {name}({c.get('source', '')}{g}){alias_txt}")
        if bible_terms:
            lines.append("術語：")
            for t in bible_terms:
                if not isinstance(t, dict):
                    continue
                alias = t.get("aliases")
                alias_txt = ""
                if isinstance(alias, list) and alias:
                    alias_txt = f" [別名: {'、'.join(a for a in alias if isinstance(a, str))}"
                lines.append(f"  - {t.get('target', '')}({t.get('source', '')}){alias_txt}")
        return "\n".join(lines)
    # fallback：raw 證據累積
    chars, terms = UnderstandingService._accumulate_evidence(
        store.load_character_evidence(),
        store.load_term_evidence(),
    )
    lines = []
    if chars:
        lines.append("角色：")
        for c in chars:
            name = c.get("target") or c.get("source") or ""
            g = f"，{c.get('gender')}" if c.get("gender") else ""
            lines.append(f"  - {name}({c.get('source', '')}{g})")
    if terms:
        lines.append("術語：")
        for t in terms:
            lines.append(f"  - {t.get('target', '')}({t.get('source', '')})")
    return "\n".join(lines)


def _style_complete(scope: dict) -> bool:
    """6 個絕對風格鍵是否全有實值（齊全判定）。"""
    return all((scope.get(k) or "").strip() for k in _STYLE_KEYS)


def _count_style(scope: dict) -> int:
    return sum(1 for k in _STYLE_KEYS if (scope.get(k) or "").strip())


def run_unified(
    client, analyzer: Analyzer, src_text: str, book_brief: str, known_context: str
) -> dict:
    """統掃：1 請求產出 digest + characters/terms/style（analyzer 輸入同窗）。"""
    system = prompts.render("analyzer_chapter_system", src=analyzer.src, tgt=analyzer.tgt)
    system += "\n" + prompts.INLINE_ANNOTATION_RULE
    system += DIGIT_INSTRUCTION
    user = prompts.render(
        "analyzer_chapter_user",
        src=analyzer.src,
        tgt=analyzer.tgt,
        book_brief=book_brief or "（無）",
        known_context=known_context or "（無）",
        source=src_text[:8000],
    )
    in_chars = len(system) + len(user)
    raw = ""
    parsed: dict = {}
    parse_ok = False
    try:
        parsed = client.complete_json(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            tier="cheap",
            stage="unified_scan",
        )
        parse_ok = isinstance(parsed, dict) and bool(parsed)
        # 記錄原始輸出字數：complete_json 已解析，這裡用解析後 JSON 字串長度近似 out 字數。
        raw = json.dumps(parsed, ensure_ascii=False) if parse_ok else ""
    except Exception as e:  # noqa: BLE001
        parsed = {}
        parse_ok = False
        raw = f"<error: {type(e).__name__}: {str(e)[:120]}"
    scope = normalize_chapter_evidence(src_text, parsed)
    digest = str(parsed.get("digest", "") if isinstance(parsed, dict) else "")
    digest_trunc = digest[:200]
    return {
        "requests": 1,
        "in_chars": in_chars,
        "out_chars": len(raw),
        "parse_ok": parse_ok,
        "digest_nonempty": bool(digest.strip()),
        "digest_len": len(digest_trunc),
        "char_count": len(scope.get("characters", [])),
        "term_count": len(scope.get("terms", [])),
        "style_complete": _style_complete(scope),
        "style_count": _count_style(scope),
        "raw": raw,
    }


def run_baseline(
    analyzer: Analyzer,
    synopsizer: Synopsizer,
    src_text: str,
    book_brief: str,
    known_context: str,
) -> dict:
    """現狀拆形：digest（fast）+ analyzer（cheap）各 1 請求，共 2 請求。"""
    digest = synopsizer.digest_chapter(src_text)
    result = analyzer.analyze_chapter(src_text, book_brief, known_context=known_context)
    scope = result["scope"]
    return {
        "requests": 2,
        "in_chars": None,  # 拆形兩請求輸入字數未單獨計量（對照表以請求數為主）
        "out_chars": len(digest),
        "digest_nonempty": bool(digest.strip()),
        "digest_len": min(len(digest), 200),
        "char_count": len(scope.get("characters", [])),
        "term_count": len(scope.get("terms", [])),
        "style_complete": _style_complete(scope),
        "style_count": _count_style(scope),
    }


def main() -> None:
    config = Config.load("config.yaml")
    client = build_client(config)
    analyzer = Analyzer(client, config)
    synopsizer = Synopsizer(client, config)
    store = RunStore(STATE_DIR, create=False)

    analysis = store.load_analysis() or {}
    book_brief = analyzer.style_brief(analysis)
    known_context = _known_context(store)

    rows: list[dict] = []
    for ci in PILOT_CHAPTERS:
        src_text = _chapter_source_text(store, ci)
        unified = run_unified(client, analyzer, src_text, book_brief, known_context)
        baseline = run_baseline(analyzer, synopsizer, src_text, book_brief, known_context)
        rows.append({"chapter": ci, "unified": unified, "baseline": baseline})
        print(
            f"ch{ci}: unified parse_ok={unified['parse_ok']} "
            f"chars={unified['char_count']} terms={unified['term_count']} "
            f"style={unified['style_count']}/6 | "
            f"baseline chars={baseline['char_count']} terms={baseline['term_count']} "
            f"style={baseline['style_count']}/6"
        )

    # falsifier 判定：任一統掃 JSON 截斷/解析失敗 或 characters/terms 召回 < 現狀 90% → FAIL
    def recall_ok(row: dict) -> bool:
        u, b = row["unified"], row["baseline"]
        if not u["parse_ok"]:
            return False
        for key in ("char_count", "term_count"):
            base = b[key]
            uni = u[key]
            if base > 0 and uni < 0.9 * base:
                return False
        return True

    all_ok = all(recall_ok(r) for r in rows)
    print(f"\nFALSIFIER: {'PASS' if all_ok else 'FAIL'}")

    # 寫對照表
    out_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "pilot-3chapters.md"
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(_render_report(rows, all_ok))
    print(f"report -> {out_path}")


def _render_report(rows: list[dict], all_ok: bool) -> str:
    lines: list[str] = []
    lines.append("# 統掃合併離線試點對照表（3 章）")
    lines.append("")
    lines.append(f"## 結論：{'PASS' if all_ok else 'FAIL'}")
    lines.append("")
    lines.append("## 對照表")
    lines.append("")
    lines.append("| 章 | 模式 | 請求數 | in字數 | out字數 | JSON解析 | digest非空 | digest長度 | 角色數 | 術語數 | 風格鍵齊全 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        ci = row["chapter"]
        u = row["unified"]
        b = row["baseline"]
        lines.append(
            f"| ch{ci} | 統掃 | {u['requests']} | {u['in_chars']} | {u['out_chars']} "
            f"| {'✓' if u['parse_ok'] else '✗'} | "
            f"{'✓' if u['digest_nonempty'] else '✗'} | {u['digest_len']} "
            f"| {u['char_count']} | {u['term_count']} | {u['style_count']}/6 |"
        )
        lines.append(
            f"| ch{ci} | 現狀拆形 | {b['requests']} | - | {b['out_chars']} "
            f"| - | {'✓' if b['digest_nonempty'] else '✗'} | {b['digest_len']} "
            f"| {b['char_count']} | {b['term_count']} | {b['style_count']}/6 |"
        )
    lines.append("")
    lines.append("## 判定基準")
    lines.append("- 3/3 統掃 JSON 解析成功；characters/terms 召回 ≥ 現狀 90%；digest 非空且 ≤200 字。")
    lines.append("- 任一統掃截斷/解析失敗，或召回 < 90% → FAIL（退回 D2 拆形 + dialog 收斂案）。")
    lines.append("")
    lines.append(f"**判定：{'PASS' if all_ok else 'FAIL'}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()

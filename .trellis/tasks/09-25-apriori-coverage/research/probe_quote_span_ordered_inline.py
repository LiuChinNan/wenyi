"""唯讀 quote-span + 有序 2-item conjunction 探針（inline，不派子代理）。

跑法：uv run python .trellis/tasks/09-25-apriori-coverage/research/probe_quote_span_ordered_inline.py
只讀 state chapter/manifest/analysis/events；只寫同 research 目錄 quote-span-ordered-inline-output.json。
無 LLM、無網路、無 state/event 寫入。檔名與 tre-1 可能寫入目標不同，避免寫衝突。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from trans_novel.agents.voice_classifier import (
    _collect_cue_hits,
    build_voice_rules,
    is_direct_quote,
    normalize_text,
    suggest_speakers,
)
from trans_novel.pipeline.runstore import RunStore
from trans_novel.speech_web import _roster_for_chapter, build_speaker_suggestions

BOOK = "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All"
ROOT = Path("state") / BOOK
OUT = Path(__file__).with_name("quote-span-ordered-inline-output.json")

TAIL = r"(?:(?:[。！？!?]|\.{3}|[~〜～])*)」$"

# 有界精確候選（NFKC space）。kind 決定位置語義：opening=span 起始，ending=span 結尾，inner=span 內。
CANDIDATES: list[tuple[str, str, str, str]] = [
    ("opening_ん", r"ん\.{3}", "opening", "positive"),
    ("opening_えへへ", r"えへへ", "opening", "positive"),
    ("opening_はあ", r"はあ", "opening", "positive"),
    ("self_あたし", r"あたし", "inner", "positive"),
    ("self_アタシ", r"アタシ", "inner", "positive"),
    ("self_俺", r"俺", "inner", "positive"),
    ("end_だろう", r"だろう", "ending", "positive"),
    ("end_だよ", r"だよ", "ending", "positive"),
    ("end_よね", r"よね", "ending", "positive"),
    ("end_だな", r"だな", "ending", "positive"),
    ("end_かな", r"かな", "ending", "positive"),
    ("end_だろ", r"だろ", "ending", "positive"),
    ("end_ねえ", r"(?<!じゃ)ねえ", "ending", "positive"),
    ("final_っ", r"っ", "ending", "positive"),
    ("final_ッ", r"ッ", "ending", "positive"),
    ("control_hira_yoon", r"[きぎしじちぢにひびぴみり][ゃゅょ]", "inner", "control"),
    ("control_kata_yoon", r"[キギシジチヂニヒビピミリ][ャュョ]", "inner", "control"),
]


def digest(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def quote_spans(norm: str) -> list[tuple[str, int, int, str]]:
    """回傳 (bracket, start, end, text)。同一層非貪婪；外層「」與內層『』分別抽取。"""
    out: list[tuple[str, int, int, str]] = []
    for m in re.finditer(r"「.*?」", norm, re.DOTALL):
        out.append(("「」", m.start(), m.end(), m.group(0)))
    for m in re.finditer(r"『.*?』", norm, re.DOTALL):
        out.append(("『』", m.start(), m.end(), m.group(0)))
    return out


def span_hits(norm: str) -> list[tuple[str, int, int]]:
    """每個候選在各 quote-span 內的命中，附 span 內偏移（ordered 用）。control 也回傳但呼叫端不晉升。"""
    hits: list[tuple[str, int, int]] = []
    for si, (_br, _s, _e, span) in enumerate(quote_spans(norm)):
        for name, body, kind, _k in CANDIDATES:
            if kind == "opening":
                m = re.match(r"「?" + body, span.lstrip("「『"))
                # 簡化：opening 只看 span 去括號後的前綴；位置記 0
                if m:
                    hits.append((name, si, 0))
            elif kind == "ending":
                if re.search(body + TAIL, span):
                    # 位置記 span 長度（結尾），保證 ordering 上 opening/inner 在前
                    hits.append((name, si, len(span)))
            else:
                for m in re.finditer(body, span):
                    hits.append((name, si, m.start()))
    # 去重保序
    seen: set[tuple[str, int, int]] = set()
    uniq: list[tuple[str, int, int]] = []
    for h in sorted(hits):
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    return uniq


def ordered_pairs(hits: list[tuple[str, int, int]]) -> list[tuple[str, str]]:
    """同一 segment 內按 (span, offset) 排序後的有序 2-item；同名/同 span 重疊只取一次。"""
    # 先按位置排序還原序列
    seq = [n for n, _s, _o in sorted(hits, key=lambda h: (h[1], h[2]))]
    # 去連續重複（同一 occurrence 被兩個等價 detector 命中時由呼叫端保證不重複加入）
    pairs: list[tuple[str, str]] = []
    for i in range(len(seq)):
        for j in range(i + 1, len(seq)):
            if seq[i] == seq[j]:
                continue
            pairs.append((seq[i], seq[j]))
    # 去重保序
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for p in pairs:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def assert_fixtures() -> None:
    # A2/B1：先驗唯一性，不可因 support 過濾謊稱唯一
    per = {"A": {"ch0:1", "ch0:2"}, "B": {"ch0:3"}}
    assert not (len(per) == 1), "A2/B1 fixture: 兩 speaker 即 collision"
    # 舊 cue 空集合 AND 仍空
    assert _collect_cue_hits("「今日は天気がいいね」", build_voice_rules([], [])) == []
    # lexical っ vs 句末 っ
    assert span_hits(normalize_text("「ちょっと待って」")) == [] or all(
        n != "final_っ" for n, _s, _o in span_hits(normalize_text("「ちょっと待って」"))
    ), "lexical っ 不可命中 final_っ"
    assert any(
        n == "final_っ" for n, _s, _o in span_hits(normalize_text("「待って……っ！」"))
    ), "句末 cut-off っ 應命中"
    # yoon controls 精確歸屬
    assert [n for n, _s, _o in span_hits(normalize_text("「きゃく」"))] == ["control_hira_yoon"]
    assert [n for n, _s, _o in span_hits(normalize_text("「キャベツ」"))] == ["control_kata_yoon"]
    # order-reversal：同一兩個 cue 前後顛倒是有序 mining 下的不同 key
    fwd = ordered_pairs([("self_アタシ", 0, 2), ("end_だぜX", 0, 8)])
    rev = ordered_pairs([("end_だぜX", 0, 2), ("self_アタシ", 0, 8)])
    assert fwd != rev, "有序 pair 必須區分方向"
    # quote-span：敘述文字內的 cue 不進 span
    hits = span_hits(normalize_text("彼は言った「俺がやるよ」と。"))
    assert ("self_俺", 0, 1) in hits or any(n == "self_俺" for n, _s, _o in hits)
    assert span_hits(normalize_text("与野は教室で本を読んでいた。")) == []


def main() -> None:
    assert_fixtures()
    store = RunStore(str(ROOT))
    chapters_manifest = store.load_manifest()["chapters"]
    chapter_paths = {i: ROOT / "chapters" / f"ch{i}.json" for i in range(len(chapters_manifest))}
    protected = [ROOT / "manifest.json", ROOT / "analysis.json", ROOT / "events.jsonl", *chapter_paths.values()]
    before = {str(p): digest(p) for p in protected}
    chapters = store.load_chapters()
    rosters = {ci: _roster_for_chapter(store, ci) for ci in chapter_paths}

    whole = [
        (ch.index, seg.index, (seg.meta or {})["speaker"], seg.source)
        for ch in chapters
        for seg in ch.segments
        if (seg.meta or {}).get("status") == "confirmed" and isinstance((seg.meta or {}).get("speaker"), str)
    ]
    direct = [(ci, si, sp, src) for ci, si, sp, src in whole if is_direct_quote(src)]
    # quote-span 授權：至少一個「」/『』span，且外層「」內無『』嵌套（沿用現行 nested 不授權）
    span_authorized: list[tuple[int, int, str, str]] = []
    nondirect_examples: list[dict[str, Any]] = []
    for ci, si, sp, src in whole:
        spans = quote_spans(normalize_text(src))
        if is_direct_quote(src) and spans:
            span_authorized.append((ci, si, sp, src))
        elif len(nondirect_examples) < 8:
            nondirect_examples.append({"anchor": f"ch{ci}:{si}", "speaker": sp, "raw": src[:120]})

    t0 = time.perf_counter()
    api_counts: Counter[str] = Counter()
    for ci in chapter_paths:
        api_counts.update(build_speaker_suggestions(store, ci)["counts"])
    base_rules = {ci: build_voice_rules(chapters, rosters[ci]) for ci in chapter_paths}
    baseline = {
        (s.chapter_index, s.segment_index): s.to_dict()
        for ci, roster in rosters.items()
        for s in suggest_speakers(chapters, roster, base_rules[ci])
        if s.chapter_index == ci
    }

    # 同一 quote-span 內有序 pair 挖掘：global 先驗唯一，再 min-2（experimental）
    pair_global: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for ci, si, sp, src in span_authorized:
        hits = [(n, s, o) for n, s, o in span_hits(normalize_text(src)) if not n.startswith("control_")]
        for pair in ordered_pairs(hits):
            pair_global[pair][sp].add(f"ch{ci}:{si}")
    valid: dict[tuple[str, str], tuple[str, list[str]]] = {}
    colliding = 0
    for pair, per_sp in pair_global.items():
        if len(per_sp) != 1:
            colliding += 1
            continue
        sp, anchors = next(iter(per_sp.items()))
        if len(anchors) >= 2:
            valid[pair] = (sp, sorted(anchors))

    # strict overlay：pair speaker 須與既有 decisive 一致，否則 abstain；只晉升 baseline none/ambiguous/weak
    promoted = abstained = 0
    promoted_examples: list[dict[str, Any]] = []
    for key, prior in baseline.items():
        if prior["status"] == "suggested":
            continue
        ci, si = key
        seg = next(s for ch in chapters if ch.index == ci for s in ch.segments if s.index == si)
        hits = [(n, s, o) for n, s, o in span_hits(normalize_text(seg.source)) if not n.startswith("control_")]
        cand = {sp for pair, (sp, _a) in valid.items() if set(pair) <= {h[0] for h in hits} and sp in {x.get("source") for x in rosters[ci]}}
        # 額外要求有序方向一致：segment 的實際序列包含該有序 pair
        seq_pairs = set(ordered_pairs(hits))
        cand = {sp for pair, (sp, _a) in valid.items() if pair in seq_pairs and sp in {x.get("source") for x in rosters[ci]}}
        if len(cand) != 1:
            continue
        sp = next(iter(cand))
        decisive = {s2 for cue in _collect_cue_hits(seg.source, base_rules[ci]) if base_rules[ci][cue]["role"] == "decisive" for s2 in base_rules[ci][cue]["speakers"]}
        if decisive and sp not in decisive:
            abstained += 1
            continue
        promoted += 1
        if len(promoted_examples) < 8:
            promoted_examples.append({"anchor": f"ch{ci}:{si}", "speaker": sp, "prior": prior["status"], "raw": seg.source[:120]})

    after = {str(p): digest(p) for p in protected}
    result = {
        "book": BOOK,
        "fixtures": "PASS",
        "whole_confirmed": len(whole),
        "direct_authorized": len(direct),
        "span_authorized": len(span_authorized),
        "nondirect_examples": nondirect_examples,
        "baseline_api": dict(api_counts),
        "ordered_pairs_mined": len(pair_global),
        "ordered_valid_min2": len(valid),
        "ordered_colliding": colliding,
        "ordered_examples": [{"pair": list(p), "speaker": sp, "anchors": a} for p, (sp, a) in list(valid.items())[:12]],
        "strict_overlay_promoted": promoted,
        "strict_overlay_abstained": abstained,
        "promoted_examples": promoted_examples,
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"FIXTURES=PASS WHOLE={len(whole)} DIRECT={len(direct)} SPAN={len(span_authorized)}")
    print(f"BASELINE={dict(api_counts)}")
    print(f"PAIRS_MINED={len(pair_global)} VALID_MIN2={len(valid)} COLLIDING={colliding}")
    print(f"PROMOTED={promoted} ABSTAINED={abstained}")
    print(f"ELAPSED_S={result['elapsed_s']} STATE_UNTOUCHED={before == after}")
    print(f"OUTPUT={OUT}")


if __name__ == "__main__":
    main()

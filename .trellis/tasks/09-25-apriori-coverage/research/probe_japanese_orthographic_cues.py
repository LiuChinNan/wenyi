"""唯讀日語字形／句末／同引句 conjunction 探針。

跑法：uv run python .trellis/tasks/09-25-apriori-coverage/research/probe_japanese_orthographic_cues.py
只讀 state chapter/manifest/analysis/events；只寫同 research 目錄 output JSON。無 LLM、無網路。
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
    _CUE_FAMILIES,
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
OUT = Path(__file__).with_name("japanese-orthographic-cues-output.json")

# NFKC matching space: …… -> ...; small/large and hira/kata remain distinct.
_END = r"(?:(?:[。！？!?]|\.{3}|[~〜～])*)」$"
_OPEN = r"(?:^|「)"

# 36 exact surface detectors. `control_*` are deliberate negative controls, never promotion cues.
CANDIDATES: list[tuple[str, str, str, str]] = [
    ("final_っ", r"っ" + _END, "small-tsu", "positive"),
    ("final_ッ", r"ッ" + _END, "small-tsu", "positive"),
    *[(f"final_{x}", x + _END, "small-vowel", "positive") for x in "ぁぃぅぇぉァィゥェォ"],
    ("opening_ん_ellipsis", _OPEN + r"ん\.{3}", "opening", "positive"),
    ("opening_えへへ", _OPEN + r"えへへ", "opening", "positive"),
    ("opening_ふふっ", _OPEN + r"ふふっ", "opening", "positive"),
    ("opening_ふふ", _OPEN + r"ふふ", "opening", "positive"),
    ("opening_はあ", _OPEN + r"はあ", "opening", "positive"),
    ("opening_はぁ", _OPEN + r"はぁ", "opening", "positive"),
    ("opening_へえ", _OPEN + r"へえ", "opening", "positive"),
    ("opening_へぇ", _OPEN + r"へぇ", "opening", "positive"),
    ("opening_ああ", _OPEN + r"ああ", "opening", "positive"),
    ("opening_あぁ", _OPEN + r"あぁ", "opening", "positive"),
    ("end_じゃねえ", r"じゃねえ" + _END, "rough-ending", "visibility"),
    ("end_じゃねぇ", r"じゃねぇ" + _END, "rough-ending", "visibility"),
    ("end_ねえ", r"(?<!じゃ)ねえ" + _END, "rough-ending", "visibility"),
    ("end_ねぇ", r"(?<!じゃ)ねぇ" + _END, "rough-ending", "visibility"),
    ("end_ねー", r"(?<!じゃ)ねー" + _END, "rough-ending", "visibility"),
    ("end_だろ", r"だろ" + _END, "final", "visibility"),
    ("end_だろう", r"だろう" + _END, "final", "visibility"),
    ("end_だぜ", r"だぜ" + _END, "final", "visibility"),
    ("end_だぞ", r"だぞ" + _END, "final", "visibility"),
    ("end_だな", r"だな" + _END, "final", "visibility"),
    ("end_かな", r"かな" + _END, "final", "visibility"),
    ("end_よね", r"よね" + _END, "final", "visibility"),
    ("end_だよ", r"だよ" + _END, "final", "visibility"),
    ("control_hira_yoon", r"[きぎしじちぢにひびぴみり][ゃゅょ]", "ordinary-yoon", "control"),
    ("control_kata_yoon", r"[キギシジチヂニヒビピミリ][ャュョ]", "ordinary-yoon", "control"),
]
STATIC = {text for text, _pattern, _family, _role in _CUE_FAMILIES}
STATIC_EQUIVALENT = {
    "end_じゃねえ": "じゃねえ", "end_ねえ": "ねえ", "end_だろ": "だろ",
    "end_だぜ": "だぜ", "end_だぞ": "だぞ",
}
STATIC_PATTERNS = {text: pattern for text, pattern, _family, _role in _CUE_FAMILIES}


def digest(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def source_line(path: Path, segment: int, source: str) -> int | None:
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if f'"index": {segment}' in line), 0)
    needle = '"source": ' + json.dumps(source, ensure_ascii=False)
    return next((i + 1 for i, line in enumerate(lines[start:], start) if needle in line), None)


def raw_surface(name: str, raw: str) -> str:
    """回傳 raw 原文中的精確 matched surface；不拿 NFKC offset 切 raw 字串。"""
    if name == "opening_ん_ellipsis":
        return "ん……" if "ん……" in raw else "ん..."
    if name.startswith(("final_", "opening_", "end_")):
        literal = name.split("_", 1)[1]
        return literal if literal in raw else ""
    pattern = next(pattern for candidate, pattern, _family, _kind in CANDIDATES if candidate == name)
    match = re.search(pattern, raw)
    return match.group(0) if match else ""


def anchor(paths: dict[int, Path], ci: int, si: int, raw: str, raw_span: str | None = None) -> dict[str, Any]:
    out = {"anchor": f"ch{ci}:{si}", "file_line": f"{paths[ci]}:{source_line(paths[ci], si, raw)}", "raw": raw}
    if raw_span is not None:
        out["raw_span"] = raw_span
    return out


def candidate_matches(source: str) -> list[tuple[str, tuple[int, int]]]:
    norm = normalize_text(source)
    return [(name, match.span()) for name, pattern, _family, _kind in CANDIDATES for match in re.finditer(pattern, norm)]


def exact_pair_eligibility(per_speaker: dict[str, set[str]], minimum_support: int) -> tuple[str | None, list[str]]:
    """先測所有 observed speaker 的唯一性，再測唯一 speaker 的 anchor 數。"""
    if len(per_speaker) != 1:
        return None, []
    speaker, anchors = next(iter(per_speaker.items()))
    if len(anchors) < minimum_support:
        return None, sorted(anchors)
    return speaker, sorted(anchors)


def assert_fixtures() -> None:
    # A has two anchors and B one: old support-filter bug would call it unique; corrected rule rejects.
    speaker, _anchors = exact_pair_eligibility({"A": {"ch0:1", "ch0:2"}, "B": {"ch0:3"}}, 2)
    assert speaker is None, "A2/B1 must remain globally colliding"
    assert "final_っ" not in [name for name, _ in candidate_matches("「ちょっと待って")], "lexical っ is not final-cutoff detector"
    assert [name for name, _ in candidate_matches("「待って……っ！」")] == ["final_っ"]
    assert [name for name, _ in candidate_matches("「きゃく」")] == ["control_hira_yoon"]
    assert [name for name, _ in candidate_matches("「キャベツ」")] == ["control_kata_yoon"]
    rules = build_voice_rules([], [])
    assert _collect_cue_hits("「今日は天気がいいね」", rules) == []


def statuses(chapters: list[Any], rosters: dict[int, list[dict[str, Any]]], rules: dict[int, dict[str, Any]]) -> dict[tuple[int, int], dict[str, Any]]:
    return {(s.chapter_index, s.segment_index): s.to_dict() for ci, roster in rosters.items() for s in suggest_speakers(chapters, roster, rules[ci]) if s.chapter_index == ci}


def transition_matrix(old: dict[tuple[int, int], dict[str, Any]], new: dict[tuple[int, int], dict[str, Any]]) -> dict[str, Any]:
    matrix: Counter[str] = Counter()
    speaker_changes: Counter[str] = Counter()
    for key, before in old.items():
        after = new[key]
        matrix[f"{before['status']}->{after['status']}"] += 1
        if before["speaker"] != after["speaker"]:
            speaker_changes[f"{before['speaker']}->{after['speaker']}"] += 1
    return {"status": dict(sorted(matrix.items())), "speaker_changed": sum(speaker_changes.values()), "speaker_changes": dict(sorted(speaker_changes.items()))}


def main() -> None:
    assert_fixtures()
    store = RunStore(str(ROOT))
    manifest = ROOT / "manifest.json"
    analysis = ROOT / "analysis.json"
    chapter_paths = {i: ROOT / "chapters" / f"ch{i}.json" for i in range(len(store.load_manifest()["chapters"]))}
    protected = [manifest, analysis, ROOT / "events.jsonl", *chapter_paths.values()]
    before = {str(p): digest(p) for p in protected}
    chapters = store.load_chapters()
    rosters = {ci: _roster_for_chapter(store, ci) for ci in chapter_paths}
    whole_confirmed = [(ch.index, seg.index, (seg.meta or {})["speaker"], seg.source) for ch in chapters for seg in ch.segments if (seg.meta or {}).get("status") == "confirmed" and isinstance((seg.meta or {}).get("speaker"), str)]
    direct = [(ch.index, seg.index, (seg.meta or {})["speaker"], seg.source) for ch in chapters for seg in ch.segments if (seg.meta or {}).get("status") == "confirmed" and isinstance((seg.meta or {}).get("speaker"), str) and is_direct_quote(seg.source)]
    t0 = time.perf_counter()
    baseline_api: Counter[str] = Counter()
    for ci in chapter_paths:
        baseline_api.update(build_speaker_suggestions(store, ci)["counts"])
    base_rules = {ci: build_voice_rules(chapters, rosters[ci]) for ci in chapter_paths}
    baseline = statuses(chapters, rosters, base_rules)

    # Global exact-surface evidence: preserve every observed speaker before per-chapter filtering.
    global_evidence: dict[str, dict[str, Any]] = {}
    for name, _pattern, family, kind in CANDIDATES:
        rows = [(ci, si, sp, raw, span) for ci, si, sp, raw in direct for hit, span in candidate_matches(raw) if hit == name]
        by_speaker: dict[str, set[str]] = defaultdict(set)
        examples = []
        for ci, si, sp, raw, span in rows:
            by_speaker[sp].add(f"ch{ci}:{si}")
            if len(examples) < 3:
                examples.append(anchor(chapter_paths, ci, si, raw, raw_surface(name, raw)))
        global_evidence[name] = {"family": family, "kind": kind, "speaker_anchor_counts": {sp: len(v) for sp, v in sorted(by_speaker.items())}, "examples": examples}
        equivalent = STATIC_EQUIVALENT.get(name)
        if equivalent:
            global_evidence[name]["current_immediate_static_count"] = sum(
                bool(re.search(STATIC_PATTERNS[equivalent], normalize_text(raw)))
                for _ci, _si, _sp, raw in direct
            )

    # Expanded singles: exact global evidence is retained; controls never enter matcher.
    single_rules: dict[int, dict[str, dict[str, Any]]] = {}
    for ci, roster in rosters.items():
        allowed = {x.get("source") for x in roster if isinstance(x.get("source"), str)}
        rules = {k: {"speakers": set(v["speakers"]), "role": v["role"], "anchors": list(v["anchors"])} for k, v in base_rules[ci].items()}
        for name, _pattern, _family, kind in CANDIDATES:
            if kind == "control":
                continue
            speakers = {sp for sp in global_evidence[name]["speaker_anchor_counts"] if sp in allowed}
            if speakers:
                rules["@" + name] = {"speakers": speakers, "role": "decisive" if len(speakers) == 1 else "supporting", "anchors": []}
        single_rules[ci] = rules

    def extended_status(ci: int, seg: Any) -> dict[str, Any]:
        base = baseline[(ci, seg.index)]
        hits = _collect_cue_hits(seg.source, base_rules[ci]) + ["@" + name for name, _span in candidate_matches(seg.source) if "@" + name in single_rules[ci]]
        if not hits:
            return {**base, "status": "none", "speaker": None, "matched_cues": []}
        decisive = [h for h in hits if single_rules[ci][h]["role"] == "decisive"]
        active = hits if decisive else [h for h in hits if single_rules[ci][h]["role"] == "supporting"]
        score: Counter[str] = Counter(sp for h in active for sp in single_rules[ci][h]["speakers"])
        top = [sp for sp, n in score.items() if n == max(score.values())] if score else []
        return {**base, "status": "suggested" if decisive and len(top) == 1 else "weak" if len(top) == 1 else "ambiguous" if top else "none", "speaker": top[0] if len(top) == 1 else None, "matched_cues": sorted(hits)}

    expanded = {key: extended_status(key[0], next(s for ch in chapters if ch.index == key[0] for s in ch.segments if s.index == key[1])) for key in baseline}

    # Pair mining: components must occur in same authorized direct quote and their spans must not overlap.
    pair_global: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    dependent_pairs: Counter[str] = Counter()
    for ci, si, sp, raw in direct:
        hits = [("@" + name, span) for name, span in candidate_matches(raw) if global_evidence[name]["kind"] != "control"]
        static_hits = [(text, m.span()) for text, pattern, _family, _role in _CUE_FAMILIES if text in STATIC for m in re.finditer(pattern, normalize_text(raw))]
        for i, (left, a) in enumerate(hits + static_hits):
            for right, b in (hits + static_hits)[i + 1:]:
                if left == right:
                    continue
                if not (left.startswith("@") or right.startswith("@")):
                    continue
                pair = (left, right) if left < right else (right, left)
                if max(a[0], b[0]) < min(a[1], b[1]):
                    dependent_pairs["|".join(pair)] += 1
                    continue
                pair_global[pair][sp].add(f"ch{ci}:{si}")
    eligible_global = {pair: exact_pair_eligibility(per_sp, 2) for pair, per_sp in pair_global.items()}
    valid_global = {pair: value for pair, value in eligible_global.items() if value[0] is not None}

    # Strict overlay: a pair may add an identity only if it agrees with existing decisive identity evidence;
    # disagreement abstains, never overwrites an existing decisive speaker.
    combined: dict[tuple[int, int], dict[str, Any]] = {}
    pair_applied = pair_disagreed = 0
    for key, prior in expanded.items():
        ci, si = key
        seg = next(s for ch in chapters if ch.index == ci for s in ch.segments if s.index == si)
        names = {"@" + name for name, _span in candidate_matches(seg.source)} | {text for text, pattern, _fam, _role in _CUE_FAMILIES if re.search(pattern, normalize_text(seg.source))}
        pair_speakers = {sp for pair, (sp, _anchors) in valid_global.items() if set(pair) <= names and sp in {x.get("source") for x in rosters[ci]}}
        existing_decisive = {sp for cue in _collect_cue_hits(seg.source, base_rules[ci]) if base_rules[ci][cue]["role"] == "decisive" for sp in base_rules[ci][cue]["speakers"]}
        if len(pair_speakers) == 1 and (not existing_decisive or pair_speakers == existing_decisive):
            sp = next(iter(pair_speakers))
            if prior["speaker"] != sp or prior["status"] != "suggested":
                pair_applied += 1
            combined[key] = {**prior, "status": "suggested", "speaker": sp}
        elif pair_speakers and existing_decisive and pair_speakers != existing_decisive:
            pair_disagreed += 1
            combined[key] = {**prior, "status": "ambiguous", "speaker": None}
        else:
            combined[key] = prior

    after = {str(p): digest(p) for p in protected}
    result = {
        "book": BOOK,
        "fixtures": "PASS: A2/B1 collision, lexical/final-tsu, hira/kata-yoon controls, old no-hit AND",
        "fingerprint": {"protected": before, "unchanged": before == after},
        "confirmed_direct": len(direct),
        "authorization_boundary": {"whole_confirmed": len(whole_confirmed), "non_direct_excluded": len(whole_confirmed) - len(direct), "non_direct_examples": [anchor(chapter_paths, ci, si, raw) for ci, si, _sp, raw in whole_confirmed if not is_direct_quote(raw)][:3]},
        "baseline_api": dict(baseline_api),
        "baseline_local": dict(Counter(x["status"] for x in baseline.values())),
        "global_exact_evidence": global_evidence,
        "legacy_broad_control": {"previous_expanded": {"suggested": 409, "ambiguous": 955, "weak": 65, "none": 815}, "previous_pair_claim_invalid": "75 ambiguous->suggested / 36 none->suggested used support-filtered false uniqueness"},
        "transitions": {"baseline_to_expanded_single": transition_matrix(baseline, expanded), "expanded_single_to_strict_pair": transition_matrix(expanded, combined), "baseline_to_strict_pair": transition_matrix(baseline, combined)},
        "pair": {"global_unique_min2": len(valid_global), "global_colliding": sum(1 for pair in pair_global if len(pair_global[pair]) > 1), "overlap_dependent_excluded": sum(dependent_pairs.values()), "strict_overlay_applied": pair_applied, "strict_overlay_disagreed_abstain": pair_disagreed, "examples": [{"pair": list(pair), "speaker": sp, "anchors": anchors} for pair, (sp, anchors) in list(valid_global.items())[:8]]},
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"FIXTURES=PASS CONFIRMED_DIRECT={len(direct)}")
    print(f"BASELINE={dict(baseline_api)}")
    print("TRANSITIONS=" + json.dumps(result["transitions"], ensure_ascii=False, sort_keys=True))
    print("PAIR=" + json.dumps(result["pair"], ensure_ascii=False, sort_keys=True))
    print(f"ELAPSED_S={result['elapsed_s']} STATE_UNTOUCHED={before == after}")


if __name__ == "__main__":
    main()

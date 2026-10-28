"""Gate 0 量測腳本（10-28-qa-anchor-term-exemption／PRD D1）。

**零 LLM、零寫入**：
- 術語池：``GlossaryStore.load_terms_readonly`` / ``load_active_readonly``
  （複製到 tempdir 快照後只讀，不碰正式 DB 與 WAL）。
- 章摘要：``RunStore(run_dir, create=False)`` ＋ ``ConsistencyChecker._chapter_blocks``。
- 分塊：直接複用 ``ConsistencyChecker._split_chunks`` ＋ ``_render_chunk_request``，
  但不呼叫 ``_ask_json``（即不觸發任何請求）。
- client：``FakeClient()``（無 handler，永不呼叫）；只為滿足 ``Agent.__init__``。

執行（repo 根目錄）：

    uv run python .trellis/tasks/10-28-qa-anchor-term-exemption/research/measure_pool.py

輸出：stdout 的 JSON（同一份也寫到同目錄 ``qa-pool-measurement.raw.json``，
供報告對帳；該檔在 task research/ 內，不屬 state/）。
"""

from __future__ import annotations

import glob
import json
import os
import re
from typing import Any

from trans_novel.agents import prompts
from trans_novel.agents.consistency import ConsistencyChecker
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm, binding_of
from trans_novel.llm.budget import CLAMP_FLOOR, estimate_prompt_tokens, input_budget_for
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.storage import RunStore

STATE_ROOT = "state"
OUT_PATH = os.path.join(os.path.dirname(__file__), "qa-pool-measurement.raw.json")


# ── 池統計 ────────────────────────────────────────────────────────────────


def pool_stats(terms: list[GlossaryTerm]) -> dict[str, Any]:
    """總數 + rigid/anchor 條數與百分比。"""
    rigid = sum(1 for t in terms if binding_of(t.type) == "rigid")
    total = len(terms)
    anchor = total - rigid
    pct = lambda n: round(100.0 * n / total, 1) if total else 0.0  # noqa: E731
    return {
        "total": total,
        "rigid": rigid,
        "anchor": anchor,
        "rigid_pct": pct(rigid),
        "anchor_pct": pct(anchor),
    }


def rigid_only(terms: list[GlossaryTerm]) -> list[GlossaryTerm]:
    return [t for t in terms if binding_of(t.type) == "rigid"]


def type_histogram(terms: list[GlossaryTerm]) -> dict[str, int]:
    hist: dict[str, int] = {}
    for t in terms:
        hist[t.type] = hist.get(t.type, 0) + 1
    return dict(sorted(hist.items(), key=lambda kv: -kv[1]))


# ── run 對位 ──────────────────────────────────────────────────────────────


def make_checker(ledger: int | None, src: str = "ja", tgt: str = "zh_TW") -> ConsistencyChecker:
    """建構 checker（FakeClient 無 handler，永不發出請求）。"""
    llm: dict[str, Any] = {
        "provider": "fake",
        "tiers": {"strong": {"model": "probe"}, "cheap": {"model": "probe"}},
    }
    if ledger is not None:
        llm["max_tokens"] = ledger
    cfg = Config.from_dict(
        {
            "language": {"source": src, "target": tgt},
            "llm": llm,
            "paths": {"state_dir": "unused-by-measurement"},
        }
    )
    return ConsistencyChecker(FakeClient(), cfg)


def discover_results() -> list[str]:
    return sorted(glob.glob(os.path.join(STATE_ROOT, "*", "qa", "qa-*", "result.json")))


def candidate_run_dirs() -> list[str]:
    out = []
    for path in sorted(glob.glob(os.path.join(STATE_ROOT, "*"))):
        if os.path.isdir(path) and os.path.exists(os.path.join(path, "manifest.json")):
            out.append(path)
    return out


def locate_run_dir(result: dict[str, Any], checker: ConsistencyChecker) -> tuple[str, list[str]]:
    """找出章摘要與該 qa 記錄相符的 run 目錄（即產生該結果時的章節快照）。

    回傳 (選定目錄, 全部相符目錄)。優先非 ``.bak_`` 目錄，其次字典序。
    """
    stored = {int(k): v for k, v in result["chapter_digests"].items()}
    matches: list[str] = []
    for run_dir in candidate_run_dirs():
        try:
            store = RunStore(run_dir, create=False)
            if checker.chapter_qa_digests(store) == stored:
                matches.append(run_dir)
        except Exception:  # noqa: BLE001 - 壞目錄跳過
            continue
    preferred = [d for d in matches if ".bak_" not in os.path.basename(d)]
    chosen = (preferred or matches or [None])[0]
    return chosen, matches


# ── 注入池（照 ConsistencyChecker.check 的路徑重算，但不發請求）────────────


def measure_injected_pool(
    checker: ConsistencyChecker,
    store: RunStore,
    all_terms: list[GlossaryTerm],
    active_terms: list[GlossaryTerm],
    ledger: int | None,
) -> dict[str, Any]:
    blocks = checker._chapter_digest_blocks(store)
    system = prompts.render("consistency_system", src=checker.src, tgt=checker.tgt)
    result: dict[str, Any] = {
        "chapter_blocks": len(blocks),
        "ledger": ledger,
        "system_digest": checker.system_digest(),
        "path": "legacy_single_request" if ledger is None else "chunked",
    }

    if ledger is None:
        # LEGACY：_check_single 用 terms_active()，不經 terms_in 子集。
        injected = active_terms
        result["chunks"] = [
            {
                "chapters": [label for label, _ in blocks],
                "subset": pool_stats(injected),
            }
        ]
    else:
        budget = input_budget_for(ledger, CLAMP_FLOOR)

        def render_chunk(chunk: list[tuple[str, str]]) -> tuple[str, str]:
            subset = GlossaryStore.terms_in(
                all_terms, "\n".join(snippet for _, snippet in chunk)
            )
            return checker._render_chunk_request(
                system, chunk, prompts.render_glossary(subset)
            )

        chunks = checker._split_chunks(blocks, render_chunk, budget)
        chunk_rows = []
        union: dict[str, GlossaryTerm] = {}
        for chunk in chunks:
            text = "\n".join(snippet for _, snippet in chunk)
            subset = GlossaryStore.terms_in(all_terms, text)
            for t in subset:
                union.setdefault(t.source, t)
            chunk_rows.append(
                {
                    "chapters": [label for label, _ in chunk],
                    "subset": pool_stats(subset),
                }
            )
        result["chunks"] = chunk_rows
        result["budget_tokens"] = budget
        injected = list(union.values())

    result["injected_union"] = pool_stats(injected)
    result["injected_type_histogram"] = type_histogram(injected)
    return result


# ── token 估算 ────────────────────────────────────────────────────────────


def _est(checker: ConsistencyChecker, blocks, glossary_text: str) -> int:
    system, user = checker._render_chunk_request(
        prompts.render("consistency_system", src=checker.src, tgt=checker.tgt),
        blocks,
        glossary_text,
    )
    return estimate_prompt_tokens(system, user)


def measure_tokens(
    checker: ConsistencyChecker,
    store: RunStore,
    all_terms: list[GlossaryTerm],
    active_terms: list[GlossaryTerm],
    ledger: int | None,
) -> dict[str, Any]:
    blocks = checker._chapter_digest_blocks(store)
    rigid_all = rigid_only(all_terms)
    rigid_active = rigid_only(active_terms)
    out: dict[str, Any] = {}

    # (1) all_terms 整池（單請求渲染口徑）
    cur = _est(checker, blocks, prompts.render_glossary(all_terms))
    rgd = _est(checker, blocks, prompts.render_glossary(rigid_all))
    out["all_terms_single_request"] = {
        "current": cur,
        "rigid_only": rgd,
        "saved": cur - rgd,
        "saved_pct": round(100.0 * (cur - rgd) / cur, 1) if cur else 0.0,
        "chars_current": len(prompts.render_glossary(all_terms)),
        "chars_rigid": len(prompts.render_glossary(rigid_all)),
    }

    # (2) terms_active 整池（legacy _check_single 口徑）
    cur_a = _est(checker, blocks, prompts.render_glossary(active_terms))
    rgd_a = _est(checker, blocks, prompts.render_glossary(rigid_active))
    out["terms_active_single_request"] = {
        "current": cur_a,
        "rigid_only": rgd_a,
        "saved": cur_a - rgd_a,
        "saved_pct": round(100.0 * (cur_a - rgd_a) / cur_a, 1) if cur_a else 0.0,
    }

    if ledger is None:
        out["injected_chunked"] = None
        return out

    # (3) 實際注入池（分塊路徑）——三種口徑
    budget = input_budget_for(ledger, CLAMP_FLOOR)
    system = prompts.render("consistency_system", src=checker.src, tgt=checker.tgt)

    def render_full(chunk):
        subset = GlossaryStore.terms_in(all_terms, "\n".join(s for _, s in chunk))
        return checker._render_chunk_request(system, chunk, prompts.render_glossary(subset))

    def render_rigid(chunk):
        subset = GlossaryStore.terms_in(rigid_all, "\n".join(s for _, s in chunk))
        return checker._render_chunk_request(system, chunk, prompts.render_glossary(subset))

    chunks_full = checker._split_chunks(blocks, render_full, budget)
    est_full = [estimate_prompt_tokens(*render_full(c)) for c in chunks_full]

    # (3a) 同分塊邊界，只換子集（純粹「拿掉 anchor」的差額）
    est_rigid_same_bounds = [estimate_prompt_tokens(*render_rigid(c)) for c in chunks_full]

    # (3b) 重算分塊（真實改動後行為：池變小 → 可能少切塊）
    chunks_rigid = checker._split_chunks(blocks, render_rigid, budget)
    est_rigid_rechunk = [estimate_prompt_tokens(*render_rigid(c)) for c in chunks_rigid]

    def summary(cur_list, new_list):
        c, n = sum(cur_list), sum(new_list)
        return {
            "current": c,
            "rigid_only": n,
            "saved": c - n,
            "saved_pct": round(100.0 * (c - n) / c, 1) if c else 0.0,
            "chunks_current": len(cur_list),
            "chunks_rigid": len(new_list),
            "per_chunk_current": cur_list,
            "per_chunk_rigid": new_list,
        }

    out["injected_chunked"] = {
        "same_chunk_boundaries": summary(est_full, est_rigid_same_bounds),
        "rechunked": summary(est_full, est_rigid_rechunk),
    }
    return out


# ── issues 分類 ───────────────────────────────────────────────────────────

_QUOTED = re.compile(r"「([^」]*)」")


def classify_issues(
    issues: list[dict[str, Any]], all_terms: list[GlossaryTerm]
) -> list[dict[str, Any]]:
    """逐條分類：rigid 命中 / anchor 命中 / 非 glossary 來源。

    判定依據（可追溯）：
    - ``quoted_exact``：issue detail 內 ``「…」`` 引號片段與某條 source 完全相同。
    - ``substring``：source（長度 ≥ 2）以子字串出現在 detail（引號外也算）。
    - ``alias_only``：僅經 alias 命中（同 ``GlossaryStore.terms_in`` 語義），
      單獨列出、不作為主要分類依據（避免 alias 交叉污染）。
    """
    by_source = {t.source: t for t in all_terms}
    rows = []
    for index, issue in enumerate(issues):
        detail = str(issue.get("detail", ""))
        where = str(issue.get("where", ""))
        quoted = _QUOTED.findall(detail)
        exact, substr, alias_only = [], [], []
        for term in all_terms:
            if term.source in quoted:
                exact.append(term)
            elif len(term.source) >= 2 and term.source in detail:
                substr.append(term)
        # alias 命中（只記來源條目不是 exact/substr 的）
        named = {t.source for t in exact} | {t.source for t in substr}
        for term in GlossaryStore.terms_in(all_terms, detail):
            if term.source not in named:
                alias_only.append(term)

        primary = exact or substr
        if primary:
            bindings = {binding_of(t.type) for t in primary}
            if "rigid" in bindings:
                category = "rigid_hit"
            elif "anchor" in bindings:
                category = "anchor_hit"
            else:  # pragma: no cover - binding_of 只有兩值
                category = "other"
        else:
            category = "non_glossary"
        rows.append(
            {
                "index": index,
                "type": issue.get("type"),
                "where": where,
                "detail_head": detail[:90],
                "quoted": quoted,
                "exact": [
                    {"source": t.source, "type": t.type, "binding": binding_of(t.type)}
                    for t in exact
                ],
                "substring": [
                    {"source": t.source, "type": t.type, "binding": binding_of(t.type)}
                    for t in substr
                ],
                "alias_only": [
                    {"source": t.source, "type": t.type, "binding": binding_of(t.type)}
                    for t in alias_only
                ],
                "category": category,
                "is_punctuation": issue.get("type") == "punctuation",
                "note": (
                    "對照表規定 vs 譯文"
                    if any(t.status == "conflict" for t in primary)
                    else ""
                ),
            }
        )
    del by_source
    return rows


# ── 主流程 ────────────────────────────────────────────────────────────────


def main() -> dict[str, Any]:
    results = discover_results()
    seen: dict[str, dict[str, Any]] = {}
    duplicates: dict[str, list[str]] = {}
    for path in results:
        data = json.load(open(path, encoding="utf-8"))
        qa_id = data["qa_id"]
        duplicates.setdefault(qa_id, []).append(path)
        if qa_id not in seen:
            seen[qa_id] = {"path": path, "data": data}

    report: dict[str, Any] = {"runs": [], "duplicates": duplicates}

    for qa_id, entry in sorted(seen.items()):
        data = entry["data"]
        ledger = data.get("ledger")
        checker = make_checker(ledger)
        run_dir, matched_dirs = locate_run_dir(data, checker)
        if run_dir is None:
            report["runs"].append(
                {"qa_id": qa_id, "error": "no run dir reproduces stored chapter_digests"}
            )
            continue
        db_path = os.path.join(run_dir, "glossary.db")
        all_terms = GlossaryStore.load_terms_readonly(db_path)
        active_terms = GlossaryStore.load_active_readonly(db_path)
        store = RunStore(run_dir, create=False)

        run = {
            "qa_id": qa_id,
            "result_path": entry["path"],
            "duplicate_paths": duplicates[qa_id],
            "run_dir_used": run_dir,
            "run_dirs_matching_digests": matched_dirs,
            "stored_system_digest": data.get("system_digest"),
            "recomputed_system_digest": checker.system_digest(),
            "pool_all_terms": pool_stats(all_terms),
            "pool_terms_active": pool_stats(active_terms),
            "pool_all_terms_type_histogram": type_histogram(all_terms),
            "injected": measure_injected_pool(checker, store, all_terms, active_terms, ledger),
            "tokens": measure_tokens(checker, store, all_terms, active_terms, ledger),
            "issues": classify_issues(list(data.get("issues") or []), all_terms),
        }
        report["runs"].append(run)

    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    return report


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))

#!/usr/bin/env python3
"""glossary_audit.py — 純 Python glossary / 譯文術語級污染審計（零 LLM 呼叫）。

設計約束：
- 不呼叫任何 LLM；僅做本地規則檢測。
- rules.json 為規則資料（per target-lang），換書換語向只改配置。
- 五項檢測：
    1. source 詞形契約（句讀標點 / 長度上限）
    2. target 形狀契約（括號註釋 / 句末標點 / 長度上限）
    3. target 字形純度（源語殘留 kana/々 + 簡繁混雜）
    4. 表 vs 譯文比對（source 命中原文但 target 未命中譯文 → 違例候選）
    5. 退化段偵測（譯文連續重複模式）
- 輸出 markdown 報告 + 可選生成冪等 repair.py（--repair）。

禁止直接 sqlite UPDATE：修復必須走生成的 repair.py，並經人工確認替換表後執行。
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

try:
    from zhconv import convert as zhconv_convert
except ImportError:  # pragma: no cover
    sys.stderr.write("錯誤：zhconv 未安裝（uv run python 環境應已可用）。\n")
    raise

SCRIPT_DIR = Path(__file__).resolve().parent
RULES_PATH = SCRIPT_DIR.parent / "rules.json"


def _is_cjk_ideograph(ch: str) -> bool:
    """判斷是否為 CJK 漢字（排除標點/假名/符號的區域變體干擾）。"""
    o = ord(ch)
    return (
        0x3400 <= o <= 0x4DBF  # Ext A
        or 0x4E00 <= o <= 0x9FFF  # CJK Unified
        or 0x20000 <= o <= 0x2EBFF  # Ext B~E
    )


# --------------------------------------------------------------------------- #
# 規則載入
# --------------------------------------------------------------------------- #
def load_rules(target_lang: str) -> dict:
    if not RULES_PATH.exists():
        sys.stderr.write(f"錯誤：找不到 rules.json（預期位置 {RULES_PATH}）\n")
        sys.exit(1)
    rules_all = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    lang = target_lang or rules_all.get("default_target_lang", "zh-TW")
    if lang not in rules_all.get("languages", {}):
        sys.stderr.write(f"錯誤：rules.json 無語向 {lang!r} 配置。\n")
        sys.exit(1)
    return rules_all["languages"][lang]


# --------------------------------------------------------------------------- #
# 資料來源
# --------------------------------------------------------------------------- #
def find_glossary_db(state_dir: Path) -> Path | None:
    for cand in (state_dir / "glossary.db", state_dir.parent / "glossary.db"):
        if cand.exists():
            return cand
    # 遞迴找第一個
    hits = list(state_dir.rglob("glossary.db"))
    return hits[0] if hits else None


def load_glossary(db_path: Path) -> list[dict]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT source, target, note, status FROM glossary"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# 逐段對解析： [n] 原文：<src>\n    译文：<tgt>
_PAIR_RE = re.compile(
    r"\[(\d+)\]\s*原文[:：]\s*(.*?)\n\s*译文[:：]\s*(.*?)(?=\n\[\d+\]|\n\n请|\Z)",
    re.S,
)


def resolve_scope(state_dir: Path, review_run: str | None, all_runs: bool) -> str:
    """回傳人類可讀的掃描範圍描述（用於報告）。"""
    reviews_root = state_dir / "reviews"
    if not reviews_root.exists():
        return "（無 reviews 目錄）"
    if review_run:
        return f"review run={review_run}（全部 round）"
    if all_runs:
        return "全部 review run / 全部 round"
    runs = sorted(
        (p for p in reviews_root.iterdir() if p.is_dir()), key=lambda p: p.name
    )
    if not runs:
        return "（無 review run）"
    latest_run = runs[-1]
    round_dirs = sorted(
        (
            d
            for d in (latest_run / "rounds").iterdir()
            if d.is_dir() and list(d.glob("initial/*.json"))
        ),
        key=lambda d: d.name,
    )
    if not round_dirs:
        return f"最新 review run={latest_run.name}（無 initial round）"
    latest_round = round_dirs[-1]
    return (
        f"最新 review run={latest_run.name} / 最新 round={latest_round.name}（預設）"
    )


def iter_review_files(
    state_dir: Path, review_run: str | None, all_runs: bool = False
):
    """產生 (file_path, chapter, chunk_base, data) 元組。

    範圍策略：
    - review_run 指定 → 該 run 全部 round
    - all_runs=True → 全部 run / 全部 round
    - 預設 → 僅最新 review run（目錄名排序最大）的最新 round（目錄名排序最大）
    """
    reviews_root = state_dir / "reviews"
    if not reviews_root.exists():
        return
    if review_run:
        roots = [reviews_root / review_run]
    elif all_runs:
        roots = [p for p in reviews_root.iterdir() if p.is_dir()]
    else:
        runs = sorted(
            (p for p in reviews_root.iterdir() if p.is_dir()), key=lambda p: p.name
        )
        if not runs:
            return
        latest_run = runs[-1]
        round_dirs = sorted(
            (
                d
                for d in (latest_run / "rounds").iterdir()
                if d.is_dir() and list(d.glob("initial/*.json"))
            ),
            key=lambda d: d.name,
        )
        if not round_dirs:
            return
        latest_round = round_dirs[-1]
        for f in sorted(latest_round.glob("initial/*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - 損壞的歷史 review 檔不應中斷其餘審計
                continue
            chapter = data.get("chapter")
            chunk_base = data.get("chunk_base", 0) or 0
            yield f, chapter, chunk_base, data
        return
    for root in roots:
        for f in sorted(root.rglob("rounds/*/initial/*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - 損壞的歷史 review 檔不應中斷其餘審計
                continue
            chapter = data.get("chapter")
            chunk_base = data.get("chunk_base", 0) or 0
            yield f, chapter, chunk_base, data


def extract_segments(data: dict):
    """從 review json 的 request.messages[1] 解析 (idx, src, tgt)。"""
    msgs = data.get("request", {}).get("messages", [])
    if len(msgs) < 2:
        return []
    content = msgs[1].get("content", "")
    out = []
    for m in _PAIR_RE.finditer(content):
        out.append((int(m.group(1)), m.group(2).strip(), m.group(3).strip()))
    return out


# --------------------------------------------------------------------------- #
# 五項檢測
# --------------------------------------------------------------------------- #
def detect_source_form(source: str, rules: dict) -> list[str]:
    issues: list[str] = []
    cfg = rules["source"]
    for p in cfg["forbidden_punct"]:
        if p in source:
            issues.append(f"source 含句讀標點 {p!r}")
            break
    if len(source) > cfg["max_len"]:
        issues.append(f"source 過長 {len(source)}>{cfg['max_len']}")
    return issues


def detect_target_shape(target: str, rules: dict) -> list[str]:
    issues: list[str] = []
    cfg = rules["target"]
    if re.search(cfg["annotation_regex"], target):
        issues.append("target 含括號註釋")
    for p in cfg["forbidden_punct"]:
        if p in target:
            issues.append(f"target 含標點 {p!r}")
            break
    if len(target) > cfg["max_len"]:
        issues.append(f"target 過長 {len(target)}>{cfg['max_len']}")
    return issues


def detect_target_purity(target: str, rules: dict) -> list[str]:
    issues: list[str] = []
    cfg = rules["target"]
    if re.search(cfg["source_script_regex"], target):
        issues.append("target 含源語殘留(假名/々)")
    whitelist = set(cfg.get("variant_whitelist", []))
    try:
        conv = zhconv_convert(target, cfg["zhconv_to"])
    except Exception:  # noqa: BLE001 - 字形轉換失敗時保守不報簡繁混雜
        conv = target
    # 只檢查 CJK 漢字（排除 ""→「」 等標點區域變體），
    # 且跳過 variant_whitelist 中的共用/變體字（台/臺、床/牀、着/著、里/裡…）。
    if conv != target:
        has_simp = False
        for i, ch in enumerate(target):
            if i < len(conv) and conv[i] == ch:
                continue
            if not _is_cjk_ideograph(ch):
                continue
            if ch in whitelist:
                continue
            has_simp = True
            break
        if has_simp:
            issues.append("target 含簡體字(簡繁混雜)")
    return issues


def detect_degeneration(target: str, rules: dict) -> bool:
    return bool(re.search(rules["target"]["degen_regex"], target))


# --------------------------------------------------------------------------- #
# 審計主體
# --------------------------------------------------------------------------- #
def run_audit(
    state_dir: Path, rules: dict, review_run: str | None, seed: int, all_runs: bool = False
):
    db_path = find_glossary_db(state_dir)
    if db_path is None:
        sys.stderr.write("錯誤：找不到 glossary.db。\n")
        sys.exit(1)
    glossary = load_glossary(db_path)
    scan_scope = resolve_scope(state_dir, review_run, all_runs)

    # --- glossary 層檢測（1/2/3） ---
    gloss_violations: list[dict] = []  # 詞形/形狀/純度
    for g in glossary:
        src, tgt = g["source"], g["target"]
        for kind, fn in (
            ("source_form", lambda s: detect_source_form(s, rules)),
            ("target_shape", lambda s: detect_target_shape(s, rules)),
            ("target_purity", lambda s: detect_target_purity(s, rules)),
        ):
            field = src if kind == "source_form" else tgt
            issues = fn(field)
            for iss in issues:
                gloss_violations.append(
                    {
                        "scope": "glossary",
                        "kind": kind,
                        "source": src,
                        "target": tgt,
                        "issue": iss,
                    }
                )

    # --- 譯文層：掃描 reviews ---
    # 同一邏輯 segment 會跨多個 chunk 檔重複出現（round 內 chunk 檔彼此重疊，
    # 且各檔 chunk_base 偏移不一致，故 (chapter, base+idx) 不是穩定唯一鍵）。
    # 改用 (chapter, 正規化 source) 作為邏輯 segment 唯一鍵，並收集其「所有不同
    # 譯文版本」——檢測時任一版本命中即計，避免第一版非退化但後續版本退化時
    # 被靜默丟棄。
    seg_map: dict[tuple, dict] = {}  # key -> {"src","tgts":[...],"seg":idx}
    trans_simp: list[dict] = []  # 簡體污染段
    trans_degen: list[dict] = []  # 退化段
    for f, chapter, chunk_base, data in iter_review_files(state_dir, review_run, all_runs):
        for idx, src, tgt in extract_segments(data):
            key = (chapter, re.sub(r"\s+", "", src))
            entry = seg_map.get(key)
            if entry is None:
                entry = {"src": src, "tgts": [], "seg": idx}
                seg_map[key] = entry
            if tgt not in entry["tgts"]:
                entry["tgts"].append(tgt)

    segment_count = len(seg_map)
    for key, entry in seg_map.items():
        chapter, _ = key
        tgts = entry["tgts"]
        seg = entry["seg"]
        # 純度（簡繁混雜）：任一版本命中即計
        if any(detect_target_purity(t, rules) for t in tgts):
            trans_simp.append(
                {"chapter": chapter, "seg": seg, "target": tgts[0][:80]}
            )
        # 退化：任一版本命中即計
        if any(detect_degeneration(t, rules) for t in tgts):
            trans_degen.append(
                {"chapter": chapter, "seg": seg, "target": tgts[0][:80]}
            )

    # --- 檢測 4：表 vs 譯文比對 ---
    table_mismatch: list[dict] = []
    for g in glossary:
        gsrc, gtgt = g["source"], g["target"]
        if len(gsrc) < 2:
            continue
        # 跳過含正則特殊字的 source，避免誤判
        if re.search(r"[\\.*+?(){}\[\]|^$]", gsrc):
            continue
        mismatch = 0
        for key, entry in seg_map.items():
            ssrc = entry["src"]
            tgts = entry["tgts"]
            # source 命中原文，但「所有」譯文版本都未含 target → 違例候選
            if gsrc in ssrc and all(gtgt not in t for t in tgts):
                mismatch += 1
        if mismatch > 0:
            table_mismatch.append(
                {"source": gsrc, "target": gtgt, "mismatch_segments": mismatch}
            )
    table_mismatch.sort(key=lambda x: -x["mismatch_segments"])

    # --- 20 條抽查樣本（詞形/純度） ---
    rnd = random.Random(seed)
    sample_pool = list(gloss_violations) + [
        {"scope": "translation", "kind": "target_purity", "source": "(譯文段)",
         "target": t["target"], "issue": "譯文含簡體/源語殘留"}
        for t in trans_simp
    ]
    sample = rnd.sample(sample_pool, min(20, len(sample_pool)))

    return {
        "db_path": db_path,
        "glossary_count": len(glossary),
        "segment_count": segment_count,
        "scan_scope": scan_scope,
        "gloss_violations": gloss_violations,
        "trans_simp": trans_simp,
        "trans_degen": trans_degen,
        "table_mismatch": table_mismatch,
        "sample": sample,
    }


# --------------------------------------------------------------------------- #
# 報告
# --------------------------------------------------------------------------- #
def write_report(
    result: dict, out_path: Path, review_run: str | None, known_issues: list[dict] | None
) -> None:
    L: list[str] = []
    A = L.append
    A("# Glossary Audit 報告")
    A("")
    A(f"- glossary.db：`{result['db_path']}`")
    A(f"- 術語條目數：{result['glossary_count']}")
    A(f"- 譯文掃描段數（去重）：{result['segment_count']}")
    A(f"- 掃描範圍：{result.get('scan_scope', '（未指定）')}")
    if review_run:
        A(f"- 限定 review run：`{review_run}`")
    A("")
    A("## 1. source 詞形契約違例（glossary.source）")
    src_v = [v for v in result["gloss_violations"] if v["kind"] == "source_form"]
    A(f"- 命中：{len(src_v)} 條")
    for v in src_v[:30]:
        A(f"  - `{v['source']}` → {v['issue']}")
    A("")
    A("## 2. target 形狀契約違例（glossary.target）")
    shp_v = [v for v in result["gloss_violations"] if v["kind"] == "target_shape"]
    A(f"- 命中：{len(shp_v)} 條")
    for v in shp_v[:30]:
        A(f"  - `{v['source']}` / `{v['target']}` → {v['issue']}")
    A("")
    A("## 3. target 字形純度違例（glossary.target + 譯文）")
    pur_v = [v for v in result["gloss_violations"] if v["kind"] == "target_purity"]
    A(f"- glossary 層命中：{len(pur_v)} 條")
    for v in pur_v[:30]:
        A(f"  - `{v['source']}` / `{v['target']}` → {v['issue']}")
    A(f"- 譯文層簡體/源語殘留段：{len(result['trans_simp'])} 段")
    A("")
    A("## 4. 表 vs 譯文比對（違例候選）")
    A(f"- 有 mismatch 的術語數：{len(result['table_mismatch'])}")
    A("- Top 30（按 mismatch 段數降序）：")
    for m in result["table_mismatch"][:30]:
        A(f"  - `{m['source']}` → `{m['target']}` ：{m['mismatch_segments']} 段")
    A("")
    A("## 5. 退化段偵測")
    A(f"- 命中：{len(result['trans_degen'])} 段")
    for d in result["trans_degen"][:20]:
        A(f"  - ch{d['chapter']}[{d['seg']}]：{d['target']}…")
    A("")
    A("## 抽查樣本（詞形/純度檢測，隨機 20 條）")
    for s in result["sample"]:
        A(f"- [{s['scope']}/{s['kind']}] `{s['source']}` / `{s['target']}` → {s['issue']}")
    A("")
    A("## 已知 SSOT 錯誤核對（來自 --known-issues）")
    if known_issues:
        A(f"- 核對項數：{len(known_issues)}")
        detected_srcs = {v["source"] for v in result["gloss_violations"]}
        for ki in known_issues:
            # 相容新格式（merge_alias 用 main_source / alias_sources）
            src = ki.get("source") or ki.get("main_source")
            if src is None:
                aliases = ki.get("alias_sources", [])
                hit = any(a in detected_srcs for a in aliases)
                label = "/".join(aliases)
            else:
                hit = src in detected_srcs
                label = src
            old = ki.get("old_target", "")
            new = ki.get("new_target", "")
            if hit:
                A(f"  - ✅ 已偵測：`{label}` （{old} → {new}）")
            else:
                A(f"  - ⚠️ 未自動偵測（語意/人工項）：`{label}` （{old} → {new}）")
    else:
        A("- 未提供 --known-issues，跳過核對。")
    A("")
    out_path.write_text("\n".join(L) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# repair.py 生成
# --------------------------------------------------------------------------- #
REPAIR_TEMPLATE = '''#!/usr/bin/env python3
"""repair.py — 冪等 glossary.db 修復腳本（由 glossary_audit.py 生成）。

【禁止事項】不得手動寫 sqlite UPDATE；只能執行本腳本。
【流程】跑審計 → 讀報告 → 人工確認替換表 → 生成本腳本 → --dry-run → --apply。
【冪等】重跑 --apply 無副作用。三種動作：
  - update_target：db target==old_target 才 UPDATE；已為 new_target 則跳過；
    old_target 不符（已被改）則 SKIP 報錯。
  - merge_alias：把 alias_sources 各條目 status='retired'（已 retired 則跳過）；
    並把這些 source 追加進 main_source 的 aliases JSON 陣列（已含則跳過）。
  - set_aliases：把 source 的 aliases 設為指定陣列（集合相等則跳過，否則
    UPDATE）；不 retire 任何條目（如需 retire 請搭配 merge_alias）。
"""
import argparse
import json
import sqlite3
import time

DB = __DB_PATH__

REPLACEMENTS = __REPLACEMENTS__


def _parse_aliases(s):
    """把 glossary.aliases 欄（JSON 字串）解析為 list；非法值回傳 None。"""
    if not s:
        return []
    try:
        v = json.loads(s)
        return v if isinstance(v, list) else None
    except Exception:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="實際寫入（預設為 dry-run）")
    args = ap.parse_args()
    dry = not args.apply

    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA busy_timeout=5000")
    changed = 0
    for r in REPLACEMENTS:
        action = r.get("action", "update_target")
        if action == "update_target":
            src = r["source"]
            old = r["old_target"]
            new = r["new_target"]
            row = conn.execute("SELECT target FROM glossary WHERE source=?", (src,)).fetchone()
            if row is None:
                print("SKIP  (無此 source)        " + repr(src))
                continue
            cur = row[0]
            if cur == new:
                print("OK    (已修復，跳過)        " + repr(src) + " -> " + repr(new))
                continue
            if cur != old:
                print("SKIP  (before 不符，人工介入) " + repr(src) + ": db=" + repr(cur) + " 預期=" + repr(old))
                continue
            if dry:
                print("DRY   (將更新)             " + repr(src) + ": " + repr(old) + " -> " + repr(new))
            else:
                conn.execute(
                    "UPDATE glossary SET target=?, updated_at=? WHERE source=?",
                    (new, time.time(), src),
                )
                print("APPLY (已更新)             " + repr(src) + ": " + repr(old) + " -> " + repr(new))
                changed += 1
        elif action == "merge_alias":
            main_src = r["main_source"]
            alias_sources = r["alias_sources"]
            # 先確認 main 與既有 aliases 均可用；失敗時不得 retire alias，避免資料遺失。
            mrow = conn.execute("SELECT aliases FROM glossary WHERE source=?", (main_src,)).fetchone()
            if mrow is None:
                print("SKIP  (無此 main source)    " + repr(main_src))
                continue
            cur_aliases = _parse_aliases(mrow[0])
            if cur_aliases is None:
                print("SKIP  (main aliases 非法 JSON，人工介入) " + repr(main_src))
                continue
            # 1) retire 各 alias_source（冪等）
            for a in alias_sources:
                row = conn.execute("SELECT status FROM glossary WHERE source=?", (a,)).fetchone()
                if row is None:
                    print("SKIP  (無此 alias source)  " + repr(a) + " (merge into " + repr(main_src) + ")")
                    continue
                cur_status = row[0]
                if cur_status == "retired":
                    print("OK    (alias 已 retired)    " + repr(a))
                    continue
                if dry:
                    print("DRY   (將 retire)          " + repr(a) + " status=" + repr(cur_status))
                else:
                    conn.execute(
                        "UPDATE glossary SET status='retired', updated_at=? WHERE source=?",
                        (time.time(), a),
                    )
                    print("APPLY (已 retire)          " + repr(a) + " status=" + repr(cur_status) + " -> 'retired'")
                    changed += 1
            # 2) 把 alias_sources 追加進 main 的 aliases（冪等：已含則跳過）
            new_aliases = list(cur_aliases)
            added = []
            for a in alias_sources:
                if a not in new_aliases:
                    new_aliases.append(a)
                    added.append(a)
            if not added:
                print("OK    (aliases 已含，跳過)    " + repr(main_src) + " aliases=" + json.dumps(cur_aliases, ensure_ascii=False))
                continue
            final_aliases = json.dumps(new_aliases, ensure_ascii=False)
            if dry:
                print("DRY   (將更新 aliases)     " + repr(main_src) + ": " + json.dumps(cur_aliases, ensure_ascii=False) + " -> " + final_aliases)
            else:
                conn.execute(
                    "UPDATE glossary SET aliases=?, updated_at=? WHERE source=?",
                    (final_aliases, time.time(), main_src),
                )
                print("APPLY (已更新 aliases)     " + repr(main_src) + " -> " + final_aliases)
                changed += 1

        elif action == "set_aliases":
            src = r["source"]
            new_aliases = r["aliases"]
            row = conn.execute("SELECT aliases FROM glossary WHERE source=?", (src,)).fetchone()
            if row is None:
                print("SKIP  (無此 source)        " + repr(src))
                continue
            cur = _parse_aliases(row[0])
            if cur is None:
                cur = []
            if set(cur) == set(new_aliases):
                print("OK    (aliases 已相等，跳過)  " + repr(src) + " aliases=" + json.dumps(cur, ensure_ascii=False))
                continue
            final_aliases = json.dumps(new_aliases, ensure_ascii=False)
            if dry:
                print("DRY   (將更新 aliases)     " + repr(src) + ": " + json.dumps(cur, ensure_ascii=False) + " -> " + final_aliases)
            else:
                conn.execute(
                    "UPDATE glossary SET aliases=?, updated_at=? WHERE source=?",
                    (final_aliases, time.time(), src),
                )
                print("APPLY (已更新 aliases)     " + repr(src) + " -> " + final_aliases)
                changed += 1

        else:
            print("SKIP  (未知 action)         " + repr(action))
            continue
    if not dry:
        conn.commit()
        print("\\n完成：實際更新 " + str(changed) + " 條。")
    else:
        print("\\n以上為 dry-run 預覽，未寫入。加 --apply 執行。")
    conn.close()


if __name__ == "__main__":
    main()
'''


def generate_repair(replacements: list[dict], db_path: Path, out_path: Path) -> None:
    # 輕量結構校驗：確保生成出的 repair.py 不會在執行期 KeyError
    for i, r in enumerate(replacements):
        action = r.get("action", "update_target")
        if action == "update_target":
            for k in ("source", "old_target", "new_target"):
                if k not in r:
                    sys.stderr.write(f"錯誤：replacements[{i}] update_target 缺欄位 {k!r}\n")
                    sys.exit(1)
        elif action == "merge_alias":
            for k in ("main_source", "alias_sources"):
                if k not in r:
                    sys.stderr.write(f"錯誤：replacements[{i}] merge_alias 缺欄位 {k!r}\n")
                    sys.exit(1)
            if not isinstance(r["alias_sources"], list):
                sys.stderr.write(f"錯誤：replacements[{i}] merge_alias.alias_sources 須為陣列\n")
                sys.exit(1)
            if r["main_source"] in r["alias_sources"]:
                sys.stderr.write(
                    f"錯誤：replacements[{i}] main_source 不可同時是 alias source\n"
                )
                sys.exit(1)
        elif action == "set_aliases":
            for k in ("source", "aliases"):
                if k not in r:
                    sys.stderr.write(f"錯誤：replacements[{i}] set_aliases 缺欄位 {k!r}\n")
                    sys.exit(1)
            if not isinstance(r["aliases"], list):
                sys.stderr.write(f"錯誤：replacements[{i}] set_aliases.aliases 須為陣列\n")
                sys.exit(1)
            if not all(isinstance(x, str) for x in r["aliases"]):
                sys.stderr.write(f"錯誤：replacements[{i}] set_aliases.aliases 元素須為字串\n")
                sys.exit(1)
        else:
            sys.stderr.write(f"錯誤：replacements[{i}] 未知 action {action!r}\n")
            sys.exit(1)
    text = REPAIR_TEMPLATE.replace(
        "__DB_PATH__", json.dumps(str(db_path), ensure_ascii=False)
    ).replace("__REPLACEMENTS__", json.dumps(replacements, ensure_ascii=False))
    out_path.write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description="Glossary / 譯文術語級污染審計（零 LLM）")
    ap.add_argument("state_dir", help="書籍 state 目錄")
    ap.add_argument("--report", help="輸出 markdown 報告路徑")
    ap.add_argument("--repair", help="生成冪等 repair.py 路徑")
    ap.add_argument(
        "--replacements",
        help=(
            "替換表 JSON，用於生成 repair.py。支援三種動作（action 欄位，預設 "
            "update_target）："
            "[{action:'update_target',source,old_target,new_target}, ...] 或 "
            "[{action:'merge_alias',main_source,alias_sources:[...]}, ...] 或 "
            "[{action:'set_aliases',source,aliases:[...]}, ...]"
        ),
    )
    ap.add_argument(
        "--target-lang",
        default=None,
        help="rules.json 語向（預設採 rules.json 的 default_target_lang）",
    )
    ap.add_argument("--review-run", default=None, help="限定單一 review run 目錄名")
    ap.add_argument(
        "--all-runs",
        action="store_true",
        help="掃描全部 review run / 全部 round（預設僅掃最新 run 的最新 round）",
    )
    ap.add_argument(
        "--known-issues",
        help="已知 SSOT 錯誤清單 JSON（[{source,old_target,new_target},...]），用於報告核對覆蓋",
    )
    ap.add_argument("--seed", type=int, default=20260826, help="抽查隨機種子")
    args = ap.parse_args()

    state_dir = Path(args.state_dir).resolve()
    if not state_dir.exists():
        sys.stderr.write(f"錯誤：state 目錄不存在 {state_dir}\n")
        sys.exit(1)

    rules = load_rules(args.target_lang)
    result = run_audit(state_dir, rules, args.review_run, args.seed, args.all_runs)

    known_issues = None
    if args.known_issues:
        known_issues = json.loads(Path(args.known_issues).read_text(encoding="utf-8"))

    if args.report:
        write_report(
            result, Path(args.report).resolve(), args.review_run, known_issues
        )
        print(f"報告已寫入：{args.report}")

    if args.repair:
        if not args.replacements:
            sys.stderr.write("錯誤：生成 repair.py 需搭配 --replacements <json>。\n")
            sys.exit(1)
        repl = json.loads(Path(args.replacements).read_text(encoding="utf-8"))
        generate_repair(repl, result["db_path"], Path(args.repair).resolve())
        print(f"repair.py 已生成：{args.repair}（先 --dry-run 檢視，再 --apply）")

    # 終端摘要
    print("── 審計摘要 ──")
    print(f"glossary 條目：{result['glossary_count']}")
    print(f"譯文段（去重）：{result['segment_count']}")
    print(f"source 詞形違例：{sum(1 for v in result['gloss_violations'] if v['kind']=='source_form')}")
    print(f"target 形狀違例：{sum(1 for v in result['gloss_violations'] if v['kind']=='target_shape')}")
    print(f"target 純度違例(glossary)：{sum(1 for v in result['gloss_violations'] if v['kind']=='target_purity')}")
    print(f"譯文簡體/源語殘留段：{len(result['trans_simp'])}")
    print(f"表vs譯文 mismatch 術語數：{len(result['table_mismatch'])}")
    print(f"退化段：{len(result['trans_degen'])}")


if __name__ == "__main__":
    main()

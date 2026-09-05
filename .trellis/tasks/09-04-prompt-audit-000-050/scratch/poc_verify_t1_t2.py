#!/usr/bin/env python3
"""POC: verify T1 (JA_PRAGMATIC dead) + T2 (27 vs 26) against TRUE logs.

Read-only. Touches nothing under trans_novel/ or state/. Tickets 01/02/03.
Exit 0 = T1+T2 both confirmed. Exit 1 = anything unconfirmed.
"""
import json
import re
import sys

BOOK = "/Users/cnliu/project_cn/github.work.wenyi/state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All"
MERGED_050 = BOOK + "/merged/llm_pairs_050.jsonl"
PROMPTS_PY = "/Users/cnliu/project_cn/github.work.wenyi/trans_novel/agents/prompts.py"
FIXTURE = "/Users/cnliu/project_cn/github.work.wenyi/.scratch/prompt-audit-poc/fixture_translator_050_1.json"

PUNCT_FP = ["全形", "半角"]
PRAG_FP = ["语用保真原则"]
JA_FP = ["日语专属语用机制", "振假名"]

failures = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        failures.append(name)


# ---- T1: TRUE translator system prompt ----
with open(MERGED_050, encoding="utf-8") as f:
    rec = json.loads(f.readline())
req = rec.get("request", rec)
msgs = req.get("messages", [])
check("T1.0 TRUE record has request.messages", len(msgs) >= 2, f"(n_msgs={len(msgs)})")
system = msgs[0].get("content", "") if msgs else ""
check("T1.1 translator-shaped", ("【待译" in system) or ("translations" in system))
check("T1.2 PUNCT present", all(fp in system for fp in PUNCT_FP))
check("T1.3 PRAGMATIC present", all(fp in system for fp in PRAG_FP))
check("T1.4 JA block absent", all(fp not in system for fp in JA_FP),
      f"(sys_len={len(system)})")

# ---- T1b: render() source forces empty ----
src = open(PROMPTS_PY, encoding="utf-8").read()
render_lines = [ln.strip() for ln in src.splitlines() if "ja_pragmatic" in ln]
forced_empty = any('""' in ln or "''" in ln for ln in render_lines)
check("T1.5 render forces ja_pragmatic empty", forced_empty,
      f"({len(render_lines)} ja_pragmatic lines)")
ja_def = "日语专属语用机制" in src
check("T1.6 JA_PRAGMATIC def exists but unused", ja_def)

# ---- T2: 27 vs 26 (scope: _TERM_TYPE_GUIDE literal only) ----
guide = src.split("_TERM_TYPE_GUIDE = (", 1)[1].split("\n)\n", 1)[0]
m = re.search(r"白名單?\s*(\d+)\s*類型", guide)
header_num = m.group(1) if m else "?"
types = re.findall(r'"([A-Z][A-Z_]*?)=', guide)
check("T2.1 header says 27", header_num == "27", f"(header={header_num})")
check("T2.2 enumerated == 26", len(types) == 26, f"(count={len(types)})")
check("T2.3 mismatch real", header_num != str(len(types)),
      f"({header_num} vs {len(types)}: {','.join(types)})")

# ---- T3: freeze fixture (read-only copy of TRUE pair) ----
resp = rec.get("response", {})
trans = []
if isinstance(resp, dict):
    for v in resp.values():
        if isinstance(v, dict) and isinstance(v.get("translations"), list):
            trans = v["translations"]
            break
    if not trans and isinstance(resp.get("translations"), list):
        trans = resp["translations"]
fixture = {
    "meta": {
        "source": "merged/llm_pairs_050.jsonl:1",
        "stage": "translator-shaped",
        "system_len": len(system),
        "response_translations_len": len(trans),
    },
    "request": req,
    "response": resp,
}
with open(FIXTURE, "w", encoding="utf-8") as f:
    json.dump(fixture, f, ensure_ascii=False)
check("T3.1 fixture frozen", True, f"({FIXTURE})")

print(f"\n{len(failures)} failures: {failures}" if failures else "\nALL CONFIRMED")
sys.exit(1 if failures else 0)

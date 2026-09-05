#!/usr/bin/env python3
"""POC: send OLD vs NEW prompts to vLLM, compare outputs.

Read-only vs repo/state (writes only under .scratch/). Ticket: vllm-verify.
TRUE log finding: merged/llm_pairs_001.jsonl:1 system ALREADY says 26 類型,
while current SSOT template says 27 (prompts.py:481) — template regressed
(or logs predate it). So:
OLD = TRUE request verbatim (26, proven output exists in logs).
NEW = same, single swap 26 -> 27 (current-template wording).
Tests whether the wrong number perturbs model output.
reasoning_effort low (else thinking burns the whole budget, content=None).
Exit 0 = both calls OK, both JSON, same top-level keys. Else exit 1.
"""
import json
import sys
import urllib.request

BOOK = "/Users/cnliu/project_cn/github.work.wenyi/state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All"
MERGED_001 = BOOK + "/merged/llm_pairs_001.jsonl"
OUT = "/Users/cnliu/project_cn/github.work.wenyi/.scratch/prompt-audit-poc/"
URL = "http://localhost:18001/v1/chat/completions"

OLD_S = "白名單 26 類型"
NEW_S = "白名單 27 類型"
failures = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail, flush=True)
    if not cond:
        failures.append(name)


def post(messages, tag):
    body = {
        "model": "Qwen3.5-27B",
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 32000,
        "response_format": {"type": "json_object"},
        "extra_body": {"reasoning_effort": "low"},
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    for attempt in ([body, None] if True else []):
        pass
    try:
        req = urllib.request.Request(URL, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            raw = r.read().decode("utf-8")
    except Exception as e:
        # fallback: retry without response_format (some servers reject it)
        try:
            del body["response_format"]
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(URL, data=data,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as r:
                raw = r.read().decode("utf-8")
            print(f"({tag}: retried without response_format)", flush=True)
        except Exception as e2:
            return None, f"{e} / retry: {e2}"
    with open(OUT + f"vllm_{tag}.json", "w", encoding="utf-8") as f:
        f.write(raw)
    return raw, ""


with open(MERGED_001, encoding="utf-8") as f:
    rec = json.loads(f.readline())
old_msgs = rec.get("request", rec).get("messages", [])
check("V.0 TRUE request messages", len(old_msgs) >= 2, f"(n={len(old_msgs)})")
n_hit = sum(m.get("content", "").count(OLD_S) for m in old_msgs
            if isinstance(m.get("content"), str))
check("V.1 exactly 1 swap site", n_hit == 1, f"(hits={n_hit})")

new_msgs = [dict(m) for m in old_msgs]
for m in new_msgs:
    if isinstance(m.get("content"), str) and OLD_S in m["content"]:
        m["content"] = m["content"].replace(OLD_S, NEW_S)

raw_old, err_old = post(old_msgs, "old")
check("V.2 OLD call OK", raw_old is not None, err_old[:200])
raw_new, err_new = post(new_msgs, "new")
check("V.3 NEW call OK", raw_new is not None, err_new[:200])


def parse(raw):
    try:
        content = json.loads(raw)["choices"][0]["message"]["content"]
        return json.loads(content), len(content)
    except Exception as e:
        return None, f"parse: {e}"


if raw_old and raw_new:
    obj_old, len_old = parse(raw_old)
    obj_new, len_new = parse(raw_new)
    check("V.4 OLD output is JSON", isinstance(obj_old, dict), str(len_old)[:100])
    check("V.5 NEW output is JSON", isinstance(obj_new, dict), str(len_new)[:100])
    if isinstance(obj_old, dict) and isinstance(obj_new, dict):
        check("V.6 same top-level keys", set(obj_old) == set(obj_new),
              f"(old={sorted(obj_old)} new={sorted(obj_new)})")
        for k in obj_old:
            vo, vn = obj_old[k], obj_new[k]
            lo = len(vo) if isinstance(vo, list) else vo
            ln = len(vn) if isinstance(vn, list) else vn
            print(f"INFO key={k} old_len={lo} new_len={ln}", flush=True)

print(f"\n{len(failures)} failures: {failures}" if failures else "\nVLLM VERIFY OK")
sys.exit(1 if failures else 0)

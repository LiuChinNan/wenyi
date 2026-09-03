#!/usr/bin/env python3
"""把 llm_prompts.jsonl 与 llm_responses.jsonl 按时间配对，
合并成 "request\nresponse" 对，并按上下文长度上限（默认 50k 字符）分块输出。

用法：
    python3 scrips/merge_llm_pairs.py <book_dir> [--cap 50000] [--out-subdir merged]

- request  = prompt 原始 JSON（保留完整 prompt 对象）
- response = response 的 content 文本
- 每个输出文件 <= cap（字符数），单对超大时允许该文件略超（不拆分）
- 输出：<book_dir>/merged/llm_pairs_000.jsonl, _001.jsonl ...

配对规则：两个文件都按 ts 升序；每个 response 对应「时间上最近的前一个 prompt」
（用 bisect 找 ts <= response.ts 的最大 prompt）。
"""
import argparse
import bisect
import json
import os
import sys


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l for l in f.read().splitlines() if l.strip()]


def pair_prompts_to_responses(prompts, responses):
    """按 (stage, 时间) 配对：每个 response 配「同 stage 内 ts 最近前驱」的 prompt。

    只按时间最近前驱（不校验 stage）会跨 stage 接错（response 的 stage 序列是
    Analyzer/Synopsizer 交替交错）。故先按 stage 分组，再在组内 bisect。
    返回 (prompt_json_str, response_str) 列表。
    """
    from collections import defaultdict
    stage_ts = defaultdict(list)
    stage_idx = defaultdict(list)
    for i, p in enumerate(prompts):
        st = p.get("stage")
        stage_ts[st].append(p["ts"])
        stage_idx[st].append(i)
    pairs = []
    unmatched = 0
    for r in responses:
        st = r.get("stage")
        ts_list = stage_ts.get(st, [])
        idx_list = stage_idx.get(st, [])
        pos = bisect.bisect_right(ts_list, r["ts"]) - 1
        if pos < 0:
            unmatched += 1
            continue
        p = prompts[idx_list[pos]]
        request = json.dumps(p, ensure_ascii=False)  # Q4=B 保留原始 JSON
        response = r.get("content", "")
        pairs.append((request, response))
    return pairs, unmatched


def chunk_pairs(pairs, cap):
    """把配对按 cap（字符数）分块。单对超过 cap 时独占一个文件（Q2=A 允许略超）。"""
    files = []
    cur = []
    cur_size = 0
    for request, response in pairs:
        # 一对的大小 = request + 换行 + response
        size = len(request) + 1 + len(response)
        if size > cap:
            # 单对就超：先把已累积的落盘，再单独成一个文件
            if cur:
                files.append(cur)
                cur = []
                cur_size = 0
            files.append([(request, response)])
            continue
        if cur_size + size > cap and cur:
            files.append(cur)
            cur = [(request, response)]
            cur_size = size
        else:
            cur.append((request, response))
            cur_size += size
    if cur:
        files.append(cur)
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("book_dir", help="state/<book> 目录，需含 llm_prompts.jsonl 与 llm_responses.jsonl")
    ap.add_argument("--cap", type=int, default=50000, help="单文件字符上限（默认 50000）")
    ap.add_argument("--out-subdir", default="merged", help="输出子目录名（默认 merged）")
    args = ap.parse_args()

    base = args.book_dir
    pf = os.path.join(base, "llm_prompts.jsonl")
    rf = os.path.join(base, "llm_responses.jsonl")
    for p in (pf, rf):
        if not os.path.exists(p):
            sys.exit(f"缺少输入文件: {p}")

    prompt_lines = read_lines(pf)
    resp_lines = read_lines(rf)
    prompts = [json.loads(l) for l in prompt_lines]
    responses = [json.loads(l) for l in resp_lines]

    pairs, unmatched = pair_prompts_to_responses(prompts, responses)
    chunks = chunk_pairs(pairs, args.cap)

    out_dir = os.path.join(base, args.out_subdir)
    os.makedirs(out_dir, exist_ok=True)
    for i, chunk in enumerate(chunks):
        out_path = os.path.join(out_dir, f"llm_pairs_{i:03d}.jsonl")
        with open(out_path, "w", encoding="utf-8") as f:
            for request, response in chunk:
                # "request\nresponse" 对
                f.write(request + "\n" + response + "\n")
        size = sum(len(rq) + 1 + len(rs) for rq, rs in chunk)
        flag = " (略超 cap)" if size > args.cap else ""
        print(f"{os.path.basename(out_path)}: {len(chunk)} 对, {size} 字符{flag}")

    print(f"\n共 {len(chunks)} 个文件, {len(pairs)} 对, 未匹配 {unmatched}")
    print(f"输出目录: {out_dir}")


if __name__ == "__main__":
    main()

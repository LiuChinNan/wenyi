#!/usr/bin/env python3
"""把 llm_prompts.jsonl 与 llm_responses.jsonl 按 stage 分组、文件序配对，
合并成 JSONL 对（每行一个 JSON 对象），并按上下文长度上限（默认 50k 字符）分块输出。

用法：
    python3 scrips/merge_llm_pairs.py <book_dir> [--cap 50000] [--out-subdir merged]

- 每行输出 = {"request": <完整 prompt 对象>, "response": "<content 文本>"}
- 每个输出文件 <= cap（字符数），单对超大时允许该文件略超（不拆分）
- 输出：<book_dir>/merged/llm_pairs_000.jsonl, _001.jsonl ...

配对规则：两个 JSONL 文件由两个并发进程写入，时间戳会碰撞（7 个重复 ts）。
按文件序（append 顺序）配对：同 stage 内第 i 个 prompt ↔ 第 i 个 response。
文件序才是真实调用序，不受时间戳碰撞影响。
"""
import argparse
import json
import os
import sys


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l for l in f.read().splitlines() if l.strip()]


def pair_prompts_to_responses(prompts, responses):
    """按 stage 分组、文件序配对：同 stage 内第 i 个 prompt ↔ 第 i 个 response。

    两个并发进程写入同一 JSONL 文件，时间戳碰撞（7 个重复 ts）使 bisect 不可靠。
    文件序（append 顺序）才是真实调用序，不受时间戳碰撞影响。
    返回 (prompt_obj, response_str) 列表（prompt_obj 为原始 dict，供 JSONL 输出）。
    """
    from collections import defaultdict
    # 按 stage 分组：记录每个 stage 的 prompt 文件序索引
    stage_prompt_idx = defaultdict(list)
    for i, p in enumerate(prompts):
        stage_prompt_idx[p.get("stage")].append(i)
    # 按 stage 分组：记录每个 stage 的 response 文件序索引
    stage_resp_idx = defaultdict(list)
    for i, r in enumerate(responses):
        stage_resp_idx[r.get("stage")].append(i)

    pairs = []
    unmatched = 0
    for st, resp_indices in stage_resp_idx.items():
        prompt_indices = stage_prompt_idx.get(st, [])
        for j, ri in enumerate(resp_indices):
            if j >= len(prompt_indices):
                unmatched += 1
                continue
            p = prompts[prompt_indices[j]]
            r = responses[ri]
            response = r.get("content", "")
            pairs.append((p, response))
    return pairs, unmatched


def _pair_size(prompt_obj, response) -> int:
    """计算一对 JSONL 行的字符数（JSON 序列化后）。"""
    line = json.dumps({"request": prompt_obj, "response": response}, ensure_ascii=False)
    return len(line) + 1  # +1 for newline


def chunk_pairs(pairs, cap):
    """把配对按 cap（字符数）分块。单对超过 cap 时独占一个文件（Q2=A 允许略超）。"""
    files = []
    cur = []
    cur_size = 0
    for prompt_obj, response in pairs:
        size = _pair_size(prompt_obj, response)
        if size > cap:
            # 单对就超：先把已累积的落盘，再单独成一个文件
            if cur:
                files.append(cur)
                cur = []
                cur_size = 0
            files.append([(prompt_obj, response)])
            continue
        if cur_size + size > cap and cur:
            files.append(cur)
            cur = [(prompt_obj, response)]
            cur_size = size
        else:
            cur.append((prompt_obj, response))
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
            for prompt_obj, response in chunk:
                pair = {"request": prompt_obj, "response": response}
                f.write(json.dumps(pair, ensure_ascii=False) + "\n")
        size = sum(_pair_size(p, r) for p, r in chunk)
        flag = " (略超 cap)" if size > args.cap else ""
        print(f"{os.path.basename(out_path)}: {len(chunk)} 对, {size} 字符{flag}")

    print(f"\n共 {len(chunks)} 个文件, {len(pairs)} 对, 未匹配 {unmatched}")
    print(f"输出目录: {out_dir}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""glossary 審計（唯讀，不改 DB）。

任務：`.trellis/tasks/10-25-review-budget-glossary-bloat` R6。
用途：量測 glossary 規模與注入成本結構，產出候選清單供主上裁決；
      本腳本**只讀** `glossary.db` 與 `chapters/*.json`，不寫任何檔。

用法：
    uv run python .trellis/tasks/10-25-review-budget-glossary-bloat/research/glossary_audit.py \
        state/<book-dir>
"""

from __future__ import annotations

import collections
import glob
import json
import os
import re
import sys

from trans_novel.agents import prompts
from trans_novel.glossary.store import GlossaryStore, is_speech_marker


def _chapter_files(book_dir: str) -> list[str]:
    """按章號排序章檔（避免 ch10 排在 ch2 前面）。"""
    files = glob.glob(os.path.join(book_dir, "chapters", "ch*.json"))
    return sorted(files, key=lambda p: int(re.search(r"ch(\d+)", p).group(1)))


def main(book_dir: str) -> int:
    store = GlossaryStore(os.path.join(book_dir, "glossary.db"))
    terms = store.all_terms()
    print(f"# glossary 審計：{book_dir}")
    print(f"\n條目總數 = {len(terms)}")

    # 1) 單字條目（最可疑：grep 會到處命中）
    single = [t for t in terms if len(t.source) <= 1]
    print(f"\n## 1. 單字條目（{len(single)}）")
    print(", ".join(f"{t.source}({t.type})" for t in single))

    # 2) speech marker stoplist 違約（應 retired / 不進 SSOT）
    markers = [t for t in terms if is_speech_marker(t.source)]
    print(f"\n## 2. speech marker 命中 stoplist（{len(markers)}）")
    print(", ".join(f"{t.source}→{t.target}({t.status})" for t in markers) or "（無）")

    # 3) 書名/作者名變體（掃 source 含全書標題片段的條目）
    title_like = [t for t in terms if "校園女神" in t.source or "校园女神" in t.source]
    print(f"\n## 3. 書名變體條目（{len(title_like)}）")
    for t in title_like:
        print(f"- {t.source} → {t.target} ({t.type}/{t.status})")

    # 4) 逐章命中分布 + 5) 短條目字元佔比
    counts: collections.Counter[str] = collections.Counter()
    chapters: list[tuple[int, int, int, int]] = []  # index, hits, chars, short_chars
    for path in _chapter_files(book_dir):
        data = json.load(open(path, encoding="utf-8"))
        segs = [s for s in data.get("segments", []) if (s.get("source") or "").strip()]
        if not segs:
            continue
        text = "\n".join((s.get("source_annotated") or s["source"]) for s in segs)
        hits = GlossaryStore.terms_in(terms, text)
        short = [t for t in hits if len(t.source) <= 2]
        chars = len(prompts.render_glossary(hits))
        short_chars = len(prompts.render_glossary(short))
        chapters.append((data["index"], len(hits), chars, short_chars))
        for t in hits:
            counts[t.source] += 1

    print("\n## 4. 逐章命中")
    print("| ch | 命中條目 | glossary chars | ≤2字條目 chars | 佔比 |")
    print("|---|---|---|---|---|")
    for index, hits, chars, short_chars in chapters:
        share = f"{short_chars / chars:.0%}" if chars else "-"
        print(f"| {index} | {hits} | {chars} | {short_chars} | {share} |")

    universal = sorted(
        (src for src, n in counts.items() if n >= len(chapters) * 0.8), key=counts.get, reverse=True
    )
    print(f"\n## 5. ≥80% 章節命中（{len(universal)}）")
    print(", ".join(universal))

    print("\n## 6. 摘要")
    total_chars = sum(c for _, _, c, _ in chapters)
    total_short = sum(s for _, _, _, s in chapters)
    print(f"- 章級 glossary 渲染總量 = {total_chars} chars（每章一次注入 → 乘審校塊數即成本）")
    print(f"- 其中 ≤2 字條目 = {total_short} chars（{total_short / total_chars:.0%}）")
    print(f"- 單章最大命中 = {max(h for _, h, _, _ in chapters)} 條 / "
          f"{max(c for _, _, c, _ in chapters)} chars")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))

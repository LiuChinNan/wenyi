"""編補註記的三率量測（離線、零 LLM）：意志主語／競爭加碼／男凝鏡頭＋殘留率。

用法：
    uv run python tools/measure_notes.py <新 chapters 目錄> [舊 chapters 目錄]

**口徑（2026-10-31 主上定案）：只報同段配對。** 偵測每次選的段不同，
兩輪整章比例**不可直接比**（實測：A 輪 9/10、B 輪 0/8，換段就翻盤）。
給舊目錄時只統計兩邊都有的段；給單一目錄時只列段號，不做跨輪結論。

口徑（2026-10-31 定案，詞表隨語料迭代；改詞表要同步改這裡的註解）：
- 意志主語：動作有她的意志當主語（我故意／我偏要／我自己…）
- 競爭加碼：看見旁人在做之後的加碼（他們在操／我也想／不甘／更騷…）
  **教訓**：初版只收「比她們／更痴」→ 實際語料是「因為他們在操，我也想操」，會誤判 0%。
- 男凝鏡頭：誰在看／被看／遠處／旁人／圍觀／啪啪聲…
- 殘留：假名、第三人稱（引號外）、拉丁詞。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KANA = re.compile("[\u3041-\u309f\u30a1-\u30ff]")
QUOTED = re.compile(r"「[^」]*」|『[^』]*』")
LATIN = re.compile(r"\b[A-Za-z]{2,}\b")

WILL = (
    "我故意", "我偏要", "我自己", "我伸手", "我把", "我主動", "我挺", "我騎", "我跨",
    "我抓", "我按", "我送", "我扭", "我含", "我餵",
)
COMPETE = (
    "他們在操", "也在操", "我也想", "有人在做", "有人在操", "比誰", "不甘", "更騷",
    "更痴", "記住的是我", "別人都可以", "也想操",
)
GAZE = (
    "遠處", "被看", "視線", "目光", "看著我", "有人在看", "旁人", "圍觀", "聽得見", "啪啪聲",
)


def load(directory: str) -> dict[tuple[str, int], str]:
    out: dict[tuple[str, int], str] = {}
    for path in sorted(Path(directory).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        chapters = data if isinstance(data, list) else data.get("chapters", [data])
        for chapter in chapters:
            for seg in chapter.get("segments", []):
                for note in seg.get("meta", {}).get("editor_notes", []) or []:
                    if note.get("kind") == "r18_supplement":
                        out[(path.name, seg.get("index", -1))] = note["text"]
    return out


def rate(notes: dict, keys) -> str:
    hit = sum(any(k in t for k in keys) for t in notes.values())
    total = max(len(notes), 1)
    return f"{hit}/{total} ({hit * 100 // total}%)"


def segments(notes: dict) -> list[int]:
    return sorted(idx for _name, idx in notes)


def report(label: str, notes: dict) -> None:
    print(f"\n== {label}：{len(notes)} 條 ==")
    print("  意志主語  ", rate(notes, WILL))
    print("  競爭加碼  ", rate(notes, COMPETE))
    print("  男凝鏡頭  ", rate(notes, GAZE))
    print("  假名殘留  ", rate(notes, ()) if False else
          f"{sum(bool(KANA.search(t)) for t in notes.values())}/{len(notes)}")
    third = sum("她" in QUOTED.sub("", t) for t in notes.values())
    latin = sum(bool(LATIN.search(t)) for t in notes.values())
    print(f"  第三人稱  {third}/{len(notes)} | 拉丁詞 {latin}/{len(notes)}")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法：measure_notes.py <新 chapters 目錄> [舊 chapters 目錄]")
    new = load(sys.argv[1])
    report("新", new)
    print("  段號：", segments(new))
    if len(sys.argv) > 2:
        old = load(sys.argv[2])
        shared = sorted(set(old) & set(new), key=lambda k: (k[0], k[1]))
        if not shared:
            print("\n兩邊沒有共同段，無法配對比較（不同章或不同選段）")
            return
        paired_old = {k: old[k] for k in shared}
        paired_new = {k: new[k] for k in shared}
        print(f"\n=== 同段配對 {len(shared)} 條（唯一可比的數字）===")
        for label, keys in (("意志主語", WILL), ("競爭加碼", COMPETE), ("男凝鏡頭", GAZE)):
            o = sum(any(x in t for x in keys) for t in paired_old.values())
            n = sum(any(x in t for x in keys) for t in paired_new.values())
            print(f"  {label}：舊 {o}/{len(shared)} → 新 {n}/{len(shared)}")
        print("  段號：", [k[1] for k in shared])


if __name__ == "__main__":
    main()

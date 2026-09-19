"""`build_occurrence_context` 確定性構造器單測（09-19-refine-occurrence-context）。

覆蓋封頂行為：
- 第 6 個 hit 被丟（max_hits=5）
- 第 7 個前文段被丟（before=6）
- 零 hit → 空串
"""

from __future__ import annotations

import json
from pathlib import Path

from trans_novel.nlp.grep import build_occurrence_context


def _write_run_dir(run_dir: str, segments: list[dict]) -> None:
    """寫入最小 run 狀態：manifest + chapters/ch0.json（供 grep_term 掃段）。"""
    import os

    os.makedirs(os.path.join(run_dir, "chapters"), exist_ok=True)
    manifest = {"chapters": [{"index": 0}]}
    with open(Path(run_dir) / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False)
    ch0 = {"index": 0, "title": "第1章", "segments": segments}
    with open(Path(run_dir) / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
        json.dump(ch0, f, ensure_ascii=False)


def test_hit_cap_drops_6th_hit(tmp_path: Path) -> None:
    """術語命中 6 段 → 只取前 5 個 hit（第 6 個丟）。"""
    run_dir = str(tmp_path)
    # 12 段，「大海渡」命中 seg 0-5（6 個 hit）
    segments = [
        {"index": i, "source": f"段{i}：大海渡在場景{i}。"} for i in range(12)
    ]
    _write_run_dir(run_dir, segments)
    block = build_occurrence_context(run_dir, "大海渡")
    # 前 5 個 hit（seg 0-4）；seg 5（第 6 個 hit）被丟 → 其前文窗（seg0-4）不該出現
    assert "0:5" not in block
    # 保留 hit 的前文段：seg0-3（各 hit 的前文窗並集）
    for i in range(4):
        assert f"0:{i}:" in block
    # seg4 是 hit 本身（非前文段）→ 不該作為前文出現
    assert "0:4:" not in block
    # 命中位點前文塊標題存在
    assert block.startswith("【出現文脈（命中位點前文）")


def test_preceding_cap_drops_7th_preceding(tmp_path: Path) -> None:
    """命中段前 10 段 → 只取末 6 段（第 7 個前文段被丟）。"""
    run_dir = str(tmp_path)
    # 12 段，「龍田川」只命中 seg 10（1 個 hit）
    segments = [
        {"index": i, "source": (f"段{i}：龍田川在場景{i}。" if i == 10 else f"段{i}。")}
        for i in range(12)
    ]
    _write_run_dir(run_dir, segments)
    block = build_occurrence_context(run_dir, "龍田川")
    # seg10 的前文段 = seg0-9（10 段）；封頂 before=6 → 只取末 6 段（seg4-9）
    for i in range(4, 10):
        assert f"0:{i}:" in block
    # 第 7 個前文段（seg3）被丟
    assert "0:3:" not in block
    assert "0:0:" not in block
    assert block.startswith("【出現文脈（命中位點前文）")


def test_zero_hit_returns_empty(tmp_path: Path) -> None:
    """零 hit 術語 → 回傳空串（無懸空標題）。"""
    run_dir = str(tmp_path)
    segments = [
        {"index": i, "source": f"段{i}：普通場景。"} for i in range(6)
    ]
    _write_run_dir(run_dir, segments)
    block = build_occurrence_context(run_dir, "不存在的術語")
    assert block == ""

"""舊資料 subtype 搬移腳本（offline）。

規則來源：`.trellis/tasks/09-30-gender-term-posture-brainstorm/research/pairing-review.md`。

功能：
- dry-run：讀規則表，輸出每庫影響筆數報告，不寫入。
- execute：逐庫 `.bak` 備份後寫入 type / type_secondary。
- 冪等：重跑零變更。
- 只動 type / type_secondary，不碰 target / 譯文 / 其他欄。

用法：
    uv run python -m trans_novel.glossary.subtype_remap --dry-run <db1> <db2> ...
    uv run python -m trans_novel.glossary.subtype_remap --execute <db1> <db2> ...
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from dataclasses import field as dc_field

# ── 規則表（SSOT：pairing-review.md）────────────────────────────────────

@dataclass(frozen=True)
class RemapRule:
    """單條搬移規則：(subtype, 錯配 type 集合) → 目標 (type, type_secondary)。"""
    subtype: str
    wrong_types: frozenset[str]
    target_type: str
    target_secondary: str


# 搬移規則（13 組）
REMAP_RULES: tuple[RemapRule, ...] = (
    # 1. onomatopoeia: STATE → TERM
    RemapRule("onomatopoeia", frozenset({"STATE"}), "TERM", ""),
    # 2. sexual_act: TERM/FOREIGN_LANG → ACTION（note 保原語）
    RemapRule("sexual_act", frozenset({"TERM", "FOREIGN_LANG"}), "ACTION", ""),
    # 3. sexual_anatomy: TERM → BODY_PART
    RemapRule("sexual_anatomy", frozenset({"TERM"}), "BODY_PART", ""),
    # 4. nickname: TERM → PERSON
    RemapRule("nickname", frozenset({"TERM"}), "PERSON", ""),
    # 5. character_descriptor: TITLE/TERM → PERSON
    RemapRule("character_descriptor", frozenset({"TITLE", "TERM"}), "PERSON", ""),
    # 6. fixed_expression: TERM/CONCEPT → IDIOM
    RemapRule("fixed_expression", frozenset({"TERM", "CONCEPT"}), "IDIOM", ""),
    # 7. metaphor: TERM/CONCEPT → IDIOM
    RemapRule("metaphor", frozenset({"TERM", "CONCEPT"}), "IDIOM", ""),
    # 8. slang: FOREIGN_LANG/CONCEPT/NORP/IDIOM → TERM
    RemapRule("slang", frozenset({"FOREIGN_LANG", "CONCEPT", "NORP", "IDIOM"}), "TERM", ""),
    # 9. clothing/furniture: ITEM → PRODUCT
    RemapRule("clothing", frozenset({"ITEM"}), "PRODUCT", ""),
    RemapRule("furniture", frozenset({"ITEM"}), "PRODUCT", ""),
    # 10. honorific_form: PERSON → TITLE
    RemapRule("honorific_form", frozenset({"PERSON"}), "TITLE", ""),
    # 11. sexual_position: TERM → STATE|posture
    RemapRule("sexual_position", frozenset({"TERM"}), "STATE", "posture"),
    # 12. academic_term: TERM → CONCEPT
    RemapRule("academic_term", frozenset({"TERM"}), "CONCEPT", ""),
    # 13. manner_adverb/descriptive_expression/texture_descriptor: TERM → TERM|gitaigo
    RemapRule("manner_adverb", frozenset({"TERM"}), "TERM", "gitaigo"),
    RemapRule("descriptive_expression", frozenset({"TERM"}), "TERM", "gitaigo"),
    RemapRule("texture_descriptor", frozenset({"TERM"}), "TERM", "gitaigo"),
)

# 廢棄/合併規則（subtype 清空為空串，不刪行）
DISCARD_SUBTYPES: frozenset[str] = frozenset((
    # 合併：sound_effect → onomatopoeia（同義，零熵）
    "sound_effect",
    # 循環值：body/body_part
    "body", "body_part",
    # 外語已表外語，subtype 零熵
    "loanword", "english_loanword", "foreign_word",
    # 循環：physical_action/facility/location
    "physical_action", "facility", "location",
))

# 特殊：idiom（IDIOM 下的 idiom subtype 是循環值）
# 按行重判具體 kind → 也清空
DISCARD_SUBTYPES = DISCARD_SUBTYPES | frozenset({"idiom"})


@dataclass
class DbReport:
    """單庫 dry-run 報告。"""
    db_path: str
    remap_count: int = 0
    discard_count: int = 0
    details: list[str] = dc_field(default_factory=list)

    def total(self) -> int:
        return self.remap_count + self.discard_count


def _find_rule(subtype: str, current_type: str) -> RemapRule | None:
    """查找匹配 subtype + 錯配 type 的搬移規則。"""
    for rule in REMAP_RULES:
        if subtype == rule.subtype and current_type in rule.wrong_types:
            return rule
    return None


def _process_db(db_path: str, dry_run: bool) -> DbReport:
    """處理單個 glossary.db，回傳報告。"""
    report = DbReport(db_path=db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")

    # 檢查必要列是否存在（舊庫可能缺失）
    cols = [r[1] for r in conn.execute("PRAGMA table_info(glossary)").fetchall()]
    if "type_secondary" not in cols:
        # 無 type_secondary 列：subtype 全為空，無搬移/廢棄目標
        conn.close()
        return report
    if "status" not in cols:
        # 極舊庫無 status 列，全表視為 active
        rows = conn.execute("SELECT source, type, type_secondary FROM glossary").fetchall()
    else:
        rows = conn.execute(
            "SELECT source, type, type_secondary FROM glossary WHERE status != 'retired'"
        ).fetchall()

    updates: list[tuple[str, str, str]] = []  # (source, new_type, new_secondary)

    for row in rows:
        source = row["source"]
        cur_type = (row["type"] or "").strip()
        cur_sub = (row["type_secondary"] or "").strip()

        # 1) 搬移規則
        rule = _find_rule(cur_sub, cur_type)
        if rule is not None:
            if (cur_type, cur_sub) != (rule.target_type, rule.target_secondary):
                updates.append((source, rule.target_type, rule.target_secondary))
                report.remap_count += 1
                report.details.append(
                    f"[REMAP] {source}: {cur_type}|{cur_sub} → {rule.target_type}|{rule.target_secondary}"
                )
            continue

        # 2) 廢棄/合併規則
        if cur_sub in DISCARD_SUBTYPES:
            if cur_sub != "":
                updates.append((source, cur_type, ""))
                report.discard_count += 1
                report.details.append(
                    f"[DISCARD] {source}: {cur_type}|{cur_sub} → {cur_type}|"
                )

    if not dry_run and updates:
        # 備份
        bak_path = db_path + ".bak"
        if not os.path.exists(bak_path):
            shutil.copy2(db_path, bak_path)
        now = time.time()
        for source, new_type, new_sub in updates:
            conn.execute(
                "UPDATE glossary SET type=?, type_secondary=?, updated_at=? WHERE source=?",
                (new_type, new_sub, now, source),
            )
        conn.commit()

    conn.close()
    return report


def run(db_paths: list[str], dry_run: bool) -> list[DbReport]:
    """對多個 glossary.db 執行搬移/廢棄，回傳報告列表。"""
    reports = [
        _process_db(db_path, dry_run) for db_path in db_paths
    ]
    return reports


def print_reports(reports: list[DbReport], dry_run: bool) -> None:
    """輸出 dry-run 報告。"""
    total_remap = sum(r.remap_count for r in reports)
    total_discard = sum(r.discard_count for r in reports)
    mode = "DRY-RUN" if dry_run else "EXECUTE"
    print(f"=== Subtype Remap {mode} Report ===")
    print(f"Total: {len(reports)} DBs, {total_remap} remaps, {total_discard} discards\n")
    for r in reports:
        name = os.path.basename(os.path.dirname(r.db_path)) or r.db_path
        print(f"  {name}: {r.total()} changes ({r.remap_count} remap, {r.discard_count} discard)")
        for d in r.details:
            print(f"    {d}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="舊資料 subtype 搬移/廢棄腳本（offline）"
    )
    parser.add_argument("dbs", nargs="+", help="glossary.db 路徑")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只報告，不寫入")
    group.add_argument("--execute", action="store_true", help="備份後寫入")
    args = parser.parse_args()

    dry_run = args.dry_run
    reports = run(args.dbs, dry_run)
    print_reports(reports, dry_run)


if __name__ == "__main__":
    main()

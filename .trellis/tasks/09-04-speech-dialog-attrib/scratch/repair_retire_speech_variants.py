"""冪等修復腳本：retire 代名詞變體 stoplist 漏網條目（09-04-speech-dialog-attrib check 階段）。

證據：state glossary.db 實測 あんた/テメェ/ヤツ 以 status=ok、provenance=auto、
keep=0 活躍（stoplist v1 未涵蓋的代名詞變體）。v2 stoplist 已擴充；本腳本把
既有污染條目經 retire_term 軟刪對齊（與已套用的 6 條 retirement 同一語意）。

安全約束（§12 glossary-audit 紀律）：
- 僅 retire：provenance=auto 且 keep=0 且 status in (ok, conflict) 的精確 source 命中。
- provenance=human 或 keep=1 一律 SKIP（人工白名單契約，§10.5）。
- 冪等：已 retired → SKIP；重跑零寫入。
- 預設 dry-run；--apply 才寫。
"""

from __future__ import annotations

import sqlite3
import sys

BOOK = (
    "state/全人類が全裸で日常生活を送ることになった結果_"
    "女友達と３人でハーレム乱交三昧の日々が始まりました_All"
)
TARGETS = ("あんた", "テメェ", "ヤツ")


def main(apply: bool) -> int:
    conn = sqlite3.connect(f"{BOOK}/glossary.db")
    conn.row_factory = sqlite3.Row
    changed = 0
    for src in TARGETS:
        row = conn.execute(
            "SELECT source, status, provenance, keep FROM glossary WHERE source = ?", (src,)
        ).fetchone()
        if row is None:
            print(f"SKIP {src}: 不存在")
            continue
        if row["status"] == "retired":
            print(f"SKIP {src}: 已 retired（冪等）")
            continue
        if row["provenance"] != "auto" or row["keep"]:
            print(
                f"SKIP {src}: provenance={row['provenance']} keep={row['keep']}"
                "（人工條目保護，不動）"
            )
            continue
        if row["status"] not in ("ok", "conflict"):
            print(f"SKIP {src}: status={row['status']}（非活躍，不動）")
            continue
        if apply:
            conn.execute(
                "UPDATE glossary SET status='retired',"
                " note=COALESCE(NULLIF(note,'') || CHAR(10), '') || 'retired_speech_marker'"
                " WHERE source=?",
                (src,),
            )
            print(f"APPLY {src}: ok->{'retired'}")
        else:
            print(f"WOULD-RETIRED {src}: status={row['status']} provenance={row['provenance']}")
        changed += 1
    if apply:
        conn.commit()
    conn.close()
    print(f"{'applied' if apply else 'dry-run'}: {changed} 條待/已退")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))

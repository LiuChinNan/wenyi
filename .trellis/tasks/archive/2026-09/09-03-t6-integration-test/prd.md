# T6: Integration test + verify (All.v7_bad)

Parent: 09-02-glossary-manual-review-loop
Blocked by: T1, T2, T3, T4, T5

## What to build
End-to-end proof on
`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All.v7_bad/`:
mark → export → fix-all 大海渡女史 --alias-to 大海渡幸代 (grep select 3,
--idx single) → apply idempotent → retire → export/import round-trip.
`glossary retire` (step 10) unchanged.

## Acceptance criteria
- [ ] All parent prd acceptance criteria met:
      - export CSV full columns + idx; each surface one row
      - mark-nonreviewed → all keep=0
      - fix-all dual-write (glossary.db aliases + canonical)
      - `--idx` single-anchor works
      - apply-nlp idempotent
      - retire → keep=0 rows status=retired
      - import same-book re-apply consistent; `--to-candidate` another-book
        merge doesn't touch db
      - ruff + pytest green; no occurrence command in glossary domain

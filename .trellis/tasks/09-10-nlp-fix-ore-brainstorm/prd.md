# nlp-fix 俺雙自稱與--no-db brainstorm

## Goal

釐清兩件事並定案：(A) `俺` 同形雙說話人（波多江秀一 vs 龍田川）能否進 glossary；(B) flag 風格 `--no-db` 語義：`nlp fix --no-db` 做 `nlp fix` 所有事、去掉 glossary DB 更新、支援所有 fix options，`nlp-fix import` 無 `--no-db` flag、逐 row backup `no_db` entries（round-4 推翻 round-2/3 的 option 禁令；round-3 的 marker／backup／collision 維持）。結論來自 research 證據 + oracle 四輪對抗性 brainstorm（見 `research/`）。

## Requirements

1. (A) 禁止將 speech pronoun 作多角色 glossary identity；`俺` 雙說話人以 occurrence 級人工核實資料表達，不進 glossary。
2. (A) 既有 `俺 → 波多江` row 應 retire/remove；波多江 canonical（波多江／波多江くん／波多江秀一／秀一／秀一くん）aliases 不得含 `俺`。
3. (A) 不信任 auto `meta.speaker` 作寫入事實；不批量處理 `grep_count 1869` 次。
4. (B) `nlp fix --no-db` 接受全部既有 fix options，執行除 glossary DB mutation 外所有可表達副作用：跳過 read／validate／upsert／`set_keep`／DB alias merge；既有 `--idx`／`--all`、`--all`／`--no-grep` 互斥保留，不新增 option-combo 禁令；`TERM` 在 `--no-db` 下為 optional。
5. (B) no-DB 落點：未綁 anchor 的 term claim 存 `manual.json.no_db_terms`；已綁 anchor 的存 NER entry（均 `no_db=true`）+ NER reviewed CSV row + rerender chapters；無 term-level keep（NER CSV 保持 `reviewed=true`）；`--no-grep` 只寫 claim（仍做 canonical + rerender）；`--alias-to` 的 `canonical.json` 三閘與 alias 寫入保留。
6. (B) no-DB metadata 用免 store 的 pack-style validator（必填 source、control-char、key-length、pair target、type／gender 正規化、alias 切分去重、`alias_to` 非 self）；partial override 只讀同名 no-DB claim，不讀 DB；`--all --no-db` 先輸出選中 count，MVP cap 200，超 cap 停止並要求分批 `--idx`。
7. (B) pack schema 新增 `no_db` 欄；export 輸出兩類 `no_db=1` rows（未綁者 `idx=""`，綁定者 idx + NER metadata）；manual sidecar entry 存 `no_db=true`。
8. (B) default `nlp-fix import` 無 `--no-db` flag，逐 row 辨識：normal row 現行 DB import；`no_db=1` row 不建 store、不 validate／upsert／keep，只保存 claim，有效 idx 則 materialize manual NER + reviewed CSV 並於批末 rerender，無 idx 僅 backup claim；`glossary_candidates.csv` 不更新；不以 DB absence 猜 entry kind。
9. (B) 同 occurrence collision 採 DB-backed wins，與 import order 無關。
10. (B) `--candidate` 行為不變（忽略 `idx`／`grep_count`／no-DB replay，只合併 candidate CSV）；不做跨書 no-DB replay。
11. (B) 明示 `--no-db` 不是 no-write：render 全量重寫目標 chapters 的 `source_annotated`；import 與 fix 須回報 requested／applied／skipped／collision counts，不得稱為 dry-run／preview。

## Acceptance Criteria

- [ ] `俺` 不存在兩筆 glossary source；DB 層單一 `俺` 亦不保留。
- [ ] 兩個不同 speaker 的已核實 `俺` occurrence 可留各自 review note；first proof：龍田川直接引語一例 + 波多江直接引語一例人工確認共存。
- [ ] 所有 metadata flags 可在 no-DB sidecar／pack round-trip 保留；DB byte-identical。
- [ ] `--idx`／selection／`--all` 寫 manual、NER CSV、chapters，DB byte-identical；`--no-grep` 寫 claim、不產生 NER occurrence。
- [ ] no-DB row 可 export 後 default import 回放（含無 idx claim），DB 零變動；double-import 冪等。
- [ ] normal／no-DB collision 報明確 count，DB-backed 留存且與 order 無關；`--all` 超 cap 可觀測停止。
- [ ] renderer token mismatch 與 chapter rewrite 均有可觀測計數。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.

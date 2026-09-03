# Implement — glossary manual review loop (re-plan 2026-09-02)

> 手术式：搬移 occurrence 命令到 nlp 域 + 扩 fix-all 超集 + 补 mark-nonreviewed/import。已正确的 export/retire/7-field/alias/reviewed 代码**不重写**，仅搬移挂载点 + 扩字段。

## Checklist（有序，单向）
- [ ] 1. **搬移 `glossary grep` → `nlp grep`**：cli.py:2663 的 `glossary_app.command("grep")` 改为 `app.command("grep")` 挂 nlp 域（或 `nlp_app`）；内部 `nlp.grep.grep_term` 不动。删 glossary 域的 grep。
- [ ] 2. **搬移 `glossary fix` → `nlp fix-all`**：cli.py:2694 改挂 nlp 域、改名 `fix-all`；内部逻辑（`review_loop.fix_all` + grep + stdin 选号）保留。删 glossary 域的 fix。
- [ ] 3. **补 `glossary mark-nonreviewed`**（term 域，NEW）：cli 绑 `store.mark_all_nonreviewed:936`（`UPDATE keep=0`）。
- [ ] 4. **扩 `fix_all` 超集签名**（review_loop.py:46）：加 `target/reading/aliases/status/provenance` 参数（gender 快捷 `--female/--male/--unknown` 在 cli 层转）；`--idx` 单锚点模式；`--to/--tag` NER surface/label。
- [ ] 5. **Override + 读全套用**（review_loop.py:81-92）：提供字段覆盖 db、未提供保留；合并后读回完整 `GlossaryTerm` 传 `_write_selected_occurrences`。
- [ ] 6. **alias 双写**（review_loop.py:103）：`--alias_to X` 除 `upsert_canonical_alias`（canonical.json side-effect）外，把 alias surface 加进 glossary.db `X` 条目的 `aliases` 列（受信源）。
- [ ] 7. **扩 `_write_selected_occurrences`**（review_loop.py:188）：收完整 `GlossaryTerm`，把**所有字段**写 manual dict ner 段 + `ner_candidates.csv`（非仅 label+extra）；支持 `--idx` 单锚点（不经 grep）。
- [ ] 8. **CSV 全栏 + idx**（export.py:147）：栏 `term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx`；idx = occurrence 锚点列表（manual_dict/grep 来）。
- [ ] 9. **`glossary import [--to-candidate]`**（NEW）：读 CSV → 同书默认 upsert db + 按 idx 重套 NER（nlp-fix + db update，reentrant）；`--to-candidate` 仅 merge 进目标书 `glossary_candidates.csv`。
- [ ] 10. **retire 保留**（review_loop.py:337）：`glossary retire` 不变（keep=0 → retired）。
- [ ] 11. **集成测试**：`All.v7_bad` 端到端 `mark → export → loop 1 term (大海渡女史 --alias-to 大海渡幸代, grep 选 3, --idx 单点) → apply 幂等 → retire → export/import 往返`。

## Validation
- `uv run ruff check . && uv run pytest -q -k "glossary or nlp"` 绿
- 演示：`nlp grep 大海渡 --skip-reviewed` 列 5 择 3；`source_annotated` 3 段有 `<X-NER>`、2 段清空
- `nlp fix-all 大海渡女史 --alias-to 大海渡幸代` → glossary 两行 keep=1、canonical 簇含 女史、glossary.db `大海渡幸代.aliases` 含 `大海渡女史`
- import 同书重套一致；`--to-candidate` 异书 merge 不碰 db

## Review gates
- `trellis-check` vs `spec/backend/glossary-guidelines.md` validate 契约（validate_term_claim 不绕过）
- `trellis-check` vs `spec/backend/llm-output-preservation.md`（长度保护）
- 域边界复核：occurrence 命令无一留在 `glossary` 域

## Rollback
- 重 `export` 覆写 CSV；`UPDATE keep=1` 复活 retired；`apply-nlp` 重跑复原 `source_annotated`
- 搬移若出错：`git diff` 回退 cli 挂载点即可，不动底层函数

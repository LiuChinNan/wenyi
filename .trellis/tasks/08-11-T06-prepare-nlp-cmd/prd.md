# PRD — prepare-nlp 命令：重建標註 + 字典組合 + 錨點同步

## Goal

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令 `trans-novel prepare-nlp <book> [--force]`：以 HanLP dictionary（global 資產 ∪ per-book 凍結 lexicon）全量重建 `nlp/` sidecar，並把凍結 set 的 noun/person/honorific 以 source-anchored 錨點（target 空）增量同步進 glossary.db——**只增不刪、冪等、任何書可跑**。翻譯對照（glossary.db 既有 target）永不覆蓋、永不刪除。

## Background（證據）

- 現行 `prepare --nlp` 單一入口、無法人工介入、dictionary 注入後全量重建語意缺失（meta prd.md §現況）。
- **Oracle P0-2**：空 target 全量清空/覆寫會刪真實翻譯決策 → 本命令「不清庫、不刪既有 target」；**P0-1**：set.tsv 在 nlp/ 內會被清空 → lexicon 在書根。
- 錨點同步逐條守則（meta design.md §2.1，附圖 `.trellis/spec/backend/flow-diagrams.md` 圖 3b；研究期 `research/flow-diagrams.md` 已併入 spec）：
  - existing 不存在 → insert 錨點（target 空）
  - existing.target 空 → merge（冪等；T05 契約小改後直接填充）
  - **existing.target 非空 → SKIP**（★關鍵守則：否則空 target upsert 走 conflict 分支把既有詞打成假衝突）
- `upsert_term` 天生保留語意（store.py:380-437）；verb/adj 僅進 dict，不入 glossary.db。
- dict 組裝：global 資產（`assets/glossary/{lang}.json`，T03 產物）∪ per-book 凍結 lexicon（confirmed/frozen）——**唯讀投影**，per-book set 不回寫全域資產（Q6=C）。
- sidecar 契約 owner = T01（schema_version + source digest + analyzer id）；舊 `aggregate` key 檔視為缺失重跑。
- 已知 bug 動機：`aggregate` 舊 key 靜默不注入（orchestrator.py:372）；「クリトリ|ス」切散需 lexicon 修正驗證。

## Requirements

1. CLI：`trans-novel prepare-nlp <book> [--force]`；沿用 `.run.lock` 跨進程鎖
2. **重建語意**：清空 `nlp/` → 以組裝 dict 全量重標註 `HanLPRunner.run_document`（含 dictionary）
3. **dict 組裝**：global 資產（T03 產物 `assets/glossary/{lang}.json`）∪ per-book 凍結 lexicon（T05 模組讀取）→ HanLP dictionary（C 通道，T03 spike 驗證）；`_PIPE_CACHE` key 含 dictionary 身份（防污染）
4. **sidecar 寫入**：依 T01 契約（schema_version + source_digest + analyzer_id + segments + lexical_evidence）；舊 `aggregate` 檔視為缺失重跑
5. **glossary 錨點增量同步**：凍結 set 的 noun/person/honorific → `upsert_term` 錨點（target 空），逐條守則見上（SKIP 守則必實作）；verb/adj 僅進 dict
6. **冪等**：無 `--force` 且 `rebuild_fingerprint = hash(source_digest + analyzer_id + dict_identity)` 未變 → skip；`--force` 強制重建。**注意**：T01 `source_digest`（sidecar 欄位）僅驗源文，不得塞入 dict 身份；dict 變更偵測是本命令的 `rebuild_fingerprint`（T05 模組計算，Oracle review 2026-08-11 釐清）
7. **安全守則**：`source-lexicon.tsv` / `.frozen` 永不被本命令刪除或覆寫；glossary.db / chapters / manifest 一律不動
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段（T02 產物）；無區段 = 現狀（auto）

## Acceptance Criteria

- [ ] 新書與已 prepared 書（無 `nlp/`）跑 `prepare-nlp` → 產出完整 `nlp/ch{N}.nlp.json`（含契約欄位）；重跑（rebuild_fingerprint 未變）→ skip 不重複解析
- [ ] `--force` → 強制全量重建（rebuild_fingerprint 相同也重建）
- [ ] dict 注入生效：凍結含「クリトリス」的 lexicon 後重標註 → 該詞不再切散（實測對照）
- [ ] 錨點同步：凍結 noun/person/honorific 以空 target 入 glossary.db；**既有非空 target 詞 → SKIP，不覆蓋、不刪除、不產生假 conflict**
- [ ] 冪等：同 set 重跑 `prepare-nlp` → unchanged（無重複 insert、無 conflict 新增）；任何書（含已翻譯）可跑
- [ ] verb/adj 不入 glossary.db（僅 dict 生效）
- [ ] source-lexicon.tsv / `.frozen` 在命令前後不變（不被刪除/覆寫）
- [ ] 舊 `aggregate` key nlp 檔 → 視為缺失觸發重標註，不靜默退化
- [ ] `prepare --nlp` 舊命令行為保留（並存，不刪除）
- [ ] 全套件測試綠（含 test_nlp*.py + 錨點同步單元測試）

## 依賴 / 關係

- **必等**：T01（sidecar 契約）、T02（config nlp: 區段）、T03（dict 資產 + C 通道）、T05（lexicon 模組 + upsert_term filled 規則）
- 被消費：T08（review 讀 nlp json 產候選）
- 可延後：T04（EOS 句界，不綁首版）

## Out of Scope

- LLM 候選 / review 命令（→ T08）
- set CLI（list/confirm/freeze → T07）
- EOS 句界（→ T04，可延後）
- glossary.db 清庫/重建（全域禁止）；`glossary-set` 命令（Oracle 已砍）
- 敬稱治理（→ 08-10-glossary-honorific-support）

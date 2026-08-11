# prepare-nlp 命令家族執行計畫（implement.md）

> Meta task: 08-11-prepare-nlp-loop。v2 依 Oracle 審查修正（3 命令、雙 SSOT、Phase 順序修正：lexicon reader 先行）。

## 依賴順序總覽

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約：schema_version/digest/analyzer id + 補跑）── 必等
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等
Gate C: 08-10-T03-glossary-llm-loop 完成（dump 資產 + HanLP dictionary C 通道）── 必等
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後，不阻塞命令層
──► meta 命令層（本任務 Phase 1-4）
```

## 執行 Checklist

### Phase 0：介面凍結與連結
- [ ] `task.py add-subtask 08-11-prepare-nlp-loop <child>`（4 個：r18-resume-nlp、glossary-llm-loop、nlp-config-params、nlp-sentence-split——已完成連結，確認 task.json 與 prd.md 記載一致）
- [ ] 把 design.md §5 介面契約寫入各 child prd.md（meta 命令消費的輸入已定義）
- [ ] 驗證：`task.py list` 顯示 4 個 subtask 關係

### Phase 1：source-lexicon 基礎（先於命令，Oracle P2 順序修正）
- [ ] source-lexicon.tsv 讀寫模組（TSV 3 欄：source/type/status；註解行；原子寫；frozen 標記讀寫）
- [ ] fingerprint：lexicon + 資產的 digest 計算（供 prepare-nlp 判斷「dict 變了才重跑」）
- [ ] **契約小改**：`upsert_term` 加「existing.target 為空 → 直接填充新 target、不記 conflict」規則（store.py:428 前加判斷；附測試：錨點被 extractor 填充無 conflict、既有 target 衝突機制不變）
- [ ] 驗證：手動建立 source-lexicon.tsv → confirm → freeze → unfreeze → 檔案內容正確

### Phase 2：`prepare-nlp` 命令骨架（fork `prepare --nlp`）
- [ ] cli.py 新命令 `prepare-nlp`（`_prepare_impl` nlp 分支獨立）
- [ ] dict 組裝：global 資產 ∪ per-book frozen lexicon（優先序低→高覆寫）
- [ ] HanLP runner 接受 dictionary 參數；`_PIPE_CACHE` key 含 dictionary identity（防污染）
- [ ] 重建語意：清空 `nlp/` 重標註；**glossary.db 錨點增量同步**（凍結 set noun/person/honorific → 逐條守則：不存在 insert / target 空 merge / **target 非空 SKIP**；不清庫、不刪既有 target、冪等）；無 `--force` 且 digest 未變 → skip
- [ ] nlp json 寫入依 sidecar 契約（schema_version/digest/analyzer id）；舊 `aggregate` key 視為缺失重跑
- [ ] 驗證：`uv run trans-novel prepare-nlp sample_ja --force` → nlp/*.nlp.json 生成、新 key `lexical_evidence`；重跑 skip；glossary.db 既有 target 全保留（sqlite3 對照前後）+ 新錨點出現
- [ ] 驗證：frozen lexicon 注入後「クリトリス」不再切散（tests/test_nlp_real.py 語意或手動檢查 ch0）

### Phase 3：`prepare-nlp-set`（薄 CLI）
- [ ] `list` / `confirm`（pending→confirmed、--remove）/ `freeze` / `unfreeze`
- [ ] CLI 文案：明定「confirm 只確認原文詞界，不確認譯法；翻譯對照走 glossary refine/resolve/seed」
- [ ] 驗證：`uv run trans-novel prepare-nlp-set <book> list --status all`；freeze 後 review 合併被拒

### Phase 4：`prepare-nlp-review`（LLM 候選 → lexicon pending）
- [ ] 逐章讀 chapters/ch{N}.json source + nlp/ch{N}.nlp.json → LLM（cheap tier，JSON schema 化 `{candidates:[{source,type,reason}]}`）
- [ ] 候選合併寫入 source-lexicon.tsv（pending；去重 by source+type；已 confirmed 跳過；原子寫 + lock 防並發）
- [ ] 取證另存 `nlp/review-<ts>/ch{N}.json`（reason/章節/fingerprint）——**reason 不進 TSV**
- [ ] `_ask_json` parse 失敗回退預設值（不中斷）；無翻譯 gate；freeze 中拒絕合併
- [ ] 驗證：`uv run trans-novel prepare-nlp-review sample_ja --chapter 0` → lexicon 出現 pending；nlp json 未被修改（diff 空）；重跑不重複產生已 confirmed 條目

### Phase 5：整合與收尾
- [ ] 全書 smoke：① prepare-nlp ② review ③ set confirm ④ freeze ⑤ prepare-nlp（digest 變 → 重標註）⑥ 解凍下一輪 → 標註品質改善（新詞命中率）
- [ ] 既有翻譯流程回歸：extractor 寫 glossary.db 行為不變、無空 target 條目
- [ ] ruff + pytest 全綠；`uv run trans-novel --help` 顯示 3 新命令
- [ ] 最後 2.2 全範圍檢查（`.trellis/scripts/get_context.py --mode packages` → 各 package Quality Check）
- [ ] Phase 3.3 spec update（命令族契約寫入 .trellis/spec/）

## 驗證命令速查

```bash
uv run trans-novel prepare-nlp <book> [--force]
uv run trans-novel prepare-nlp-review <book> [--chapter N]
uv run trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze
uv run pytest
uv run ruff check .
```

## 風險檔案 / 回滾點

| 風險 | 檔案 | 回滾 |
|---|---|---|
| 誤刪 source-lexicon（SSOT） | prepare-nlp 清空邏輯 | lexicon 在書根 nlp/ 之外；任何命令不得刪除 |
| 誤動 glossary.db | prepare-nlp 重建 | 重建作用域僅 nlp/；sqlite3 驗證 |
| _PIPE_CACHE dict 污染 | nlp/runner.py | cache key 含 dictionary identity |
| lexicon 併發合併損毀 | source-lexicon 寫入模組 | 原子寫 + lock；TSV 為 SSOT 可手動修復 |
| LLM 候選 parse 失敗 | prepare-nlp-review | `_ask_json` 回退預設值，不中斷 |

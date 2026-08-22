# Implement — canonical de-alias + majority-vote merge(恢复决议版)

## 執行前檢查

- 確認 spec:`.trellis/spec/backend/index.md`、`glossary-guidelines.md`、`error-handling.md`(Agent 契約:失敗回退不中斷)。
- 驗證指令:`uv run pytest`、`uv run ruff check .`、`uv run ruff format --check .`。
- 錨點:orchestrator.py `_reconcile_bible`(:1470-1586)、`_reduce_terms`(:1629)、`_render_accumulated`(:1335);analyzer.py `merge_character_bible`(:312)、`normalize_chapter_evidence`(:150);store.py aliases(:47)、`terms_in`(:534)。

## 檢查清單(依序,每步單獨驗證)

### 步驟 1 — canonical.json 讀寫 + hash 門控
- `RunStore.load_canonical/save_canonical`(原子寫,`state/<book>/canonical.json`);canonical hash 併入 `_reconcile_bible` 門控。
- 驗證:round-trip;hash 變 → 受影響角色重 merge。

### 步驟 2 — LLM canonicalization(analyzer)
- 新增 `canonicalize_sources(sampling, staging_sources, glossary_aliases, book_brief)`(strong):輸出 `{canonical: {aliases, manual}}` 提案。
- manual:true 優先,LLM 不覆寫;失敗 → source 自為 canonical + 標 retryable,不寫 accepted。
- 驗證:提案/失敗 retryable/manual 不覆寫單元測試。

### 步驟 3 — MAJOR VOTING(analyzer,全字段)
- 新增 `vote_merge_character(source, sampling_entry, chapter_evidence, book_brief)`(strong,逐角色 1 次):
  - **逐 key 逐值計票**(per-key-per-value),嵌套欄位逐葉鍵同法(illustrate_reference 12 鍵 / sexual_desire 5 鍵)。
  - 裁決鏈:多數 → 抽樣 tie-break → 資訊量最大 → LLM 自由裁決 + conflict。
  - 輸出 merged entry + per-key conflict 標記。
- 失敗回退抽樣 entry。
- 驗證:fake_llm 四分支契約測試 + 嵌套葉鍵計票 + 跨章衝突收斂(與野 5 target → 1)。

### 步驟 4 — orchestrator 歸併重排(先 de-alias 再 digest)
- `_reconcile_bible`:證據先經 canonical 映射歸一 → digest 按 canonical source → vote-merge 逐 canonical 角色。
- 存量遷移:證據已有,只重歸併重建 bible,舊 characters 丟棄(Q7=A)。
- 驗證:集成測試(25 條 → gold fixture 5 簇 exact;digest 穩定重跑逐位元不變)。

### 步驟 5 — conflict 落點(Q-G=A)
- 角色 → `canonical.json["conflicts"]`;術語 → `term_conflicts`(現表不擴 schema)。
- 驗證:寫入/讀取測試。

### 步驟 6 — glossary.db 同步(保留被併入行)
- **不刪被併入行**(terms_in 按 source 匹配,刪行丟正文命中);canonical 主條目 upsert aliases(∪ canonical aliases)。
- 獨立譯法行(柊木さん→柊木小姐)保留;target 衝突 → term_conflicts,不覆寫既有 target。
- 驗證:被併入行保留 + 獨立譯法保留 + conflict 記錄測試。

### 步驟 7 — CLI `canonical list/edit`(Q-A=C)
- `trans-novel canonical list <book>`:映射/conflict 表格。
- `trans-novel canonical edit <book> <source> --canonical ... [--alias ...]`:改映射(manual:true),雙寫。
- 驗證:CLI 測試。

### 步驟 8 — aliases 注入 known_context + 翻譯
- `_render_accumulated` 渲染 canonical + aliases;術語 terms 加 aliases。
- 驗證:prompt 文本含 canonical 名與 aliases。

### 步驟 9 — 術語投票(僅多章)
- 多章出現的術語(31/83)走投票;單章術語直接收編。
- 驗證:多章投票/單章收編測試。

### 步驟 10 — 口癖/敬語開關（R6，2026-08-22 主上裁示）
- config `canonical.drop_speech_marks`（預設 False）。
- canonicalize prompt 注入規則（代名詞/敬語後綴不得獨立成主條目，僅可作人名 alias）。
- `_sync_glossary_aliases` 過濾：主條目命中口癖/敬語清單 → 不同步為獨立行。
- 驗證：prompt 規則注入、glossary 過濾、config 開關測試。

### 步驟 11 — oracle 審查修復（F1/F2/F3，2026-08-22）
- F1：`canonical["conflicts"]` 改合併非覆寫（術語變更不清空角色 conflict）。
- F2：glossary alias 同步改為 seed_glossary(final=True) 後單一 checkpoint（reconcile 內移除）。
- F3：CLI `--type` 限定 character|term|auto，非法 exit 2。
- 驗證：conflicts 保留、final sync 時序、CLI 非法 type 測試。

## 驗收閘

- 真實書重跑:25 條 → 5 canonical 簇(gold fixture),`canonical.json` 生成,全字段投票產出,跨章衝突收斂,glossary 被併入行保留 + 獨立譯法保留。
- digest 穩定重跑逐位元不變;手動 edit 觸發重 merge。
- `uv run pytest` + `uv run ruff check .` 全綠。

## 回滾點

- 保留現 `_reconcile_bible`/`merge_character_bible` 路徑可切回(投票僅換 merge 語義)。
- canonical.json 可版本控制回滾;`git_commit_msg` 草稿備妥,commit 前經主上確認。
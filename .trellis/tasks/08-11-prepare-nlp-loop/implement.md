# prepare-nlp 命令家族執行計畫（implement.md）

> Meta task: 08-11-prepare-nlp-loop。
>
> **版本狀態（2026-08-12）：v9 CURRENT / v3 DEPRECATED**。
> 方向糾正後執行計畫同步 v9：命令面從 3 命令（prepare-nlp / prepare-nlp-review /
> prepare-nlp-set + TSX lexicon + freeze）改為 **prepare-nlp / review-nlp +
> translate 吃標注**，SSOT 從雙源改為 **correction ledger**。v3 執行計畫全文
> 保留於 **Appendix A（DEPRECATED）**。設計依據：`design.md`（v9）+
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（意圖原典）。

## 依賴順序總覽（v9）

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約：schema_version/digest/analyzer id + 補跑）── 必等（已落地 2026-08-11）
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等（已落地 2026-08-12）
Gate C: 08-10-T03-glossary-llm-loop 完成（correction ledger + LLM 修正 + overlay + translator 吃標注）── 必等（in_progress）
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後，不阻塞命令層（--sentence 用現有 segment_ref）
Gate E: 08-11-T05-nlp-lexicon 完成（correction ledger 資料層模組）── 命令層地基，必等
Gate F: 08-11-T06 prepare-nlp-cmd / T08 prepare-nlp-review ── 命令層（T07 DEPRECATED 不實作）
──► meta 整合（本任務 Phase 5）
```

> **分解註記（2026-08-12，v9）**：原 Phase 1-4 執行內容隨 v9 重新映射——
> Phase 1（lexicon 模組）→ T05 re-scope 為 ledger 資料層；Phase 2（prepare-nlp
> 命令）→ T06 re-scope；Phase 3（prepare-nlp-set）→ **T07 DEPRECATED 不實作**；
> Phase 4（prepare-nlp-review）→ T08 re-scope 為 review-nlp。本 meta 保留：
> Phase 0 連結 + Phase 5 整合收尾。

## 執行 Checklist（v9）

### Phase 0：介面凍結與連結
- [x] `task.py add-subtask 08-11-prepare-nlp-loop <child>`（8 個：T01-T08——已完成連結，2026-08-11 核實）
- [x] 把 design.md §5 介面契約寫入各 child prd.md（v9 映射已同步，2026-08-12）
- [ ] 驗證：`task.py list` 顯示 8 個 subtask 關係

### Phase 1：correction ledger 資料層 → **T05-nlp-lexicon（RE-SCOPE）**
- [ ] ledger 模組（`trans_novel/nlp/ledger.py`）：pos.json / ner.json 讀寫
  （`{schema_version:1, revision, entries:[{target, pos|ner, from, occurrences,
  scope, confidence, comment, source, updated_at}]}`）
- [ ] upsert 語意：同 target+occurrence 衝突 → 高 confidence 勝，低者記 comment；
  revision+1；原子寫
- [ ] low-conf 查詢（confidence < 門檻，供 `--show-low`）+ scope=global 條目列舉
  （供 dict_tags 投影）
- [ ] 驗證：手動建立/更新/衝突/降 confidence → 檔案內容正確、revision 遞增

### Phase 2：`prepare-nlp` 命令 v9 → **T06-prepare-nlp-cmd（RE-SCOPE）**
- [ ] cli.py 新命令 `prepare-nlp <book> [--confidence X]`（`_prepare_impl` nlp 分支獨立）
- [ ] HanLP tok/pos/ner per chapter（現有 runner 邏輯不改）
- [ ] LLM 修正 pass（kind=pos，tier = config refine_tier）：source + HanLP 標注 +
  tagset 白名單 → fixes[]（必帶 occurrence/from/to/scope/confidence）
- [ ] 套用規則：conf ≥ 門檻寫 ledger（upsert）；< 門檻留 ledger 帶 key 不套用；
  scope=global 升 dict_tags 投影（word→tag 純映射，Oracle #2）
- [ ] overlay 重建 `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`：
  從 ledger 確定性重建 sidecar 標注；lexical_evidence 重聚
- [ ] 冪等（Oracle review 2026-08-12 修正——**digest skip ≠ refine 已跑**）：
  - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註（runstore.py:304 既有）
  - **LLM refine 層：不得以 sidecar digest 判斷**——既有有效 sidecar（如
    `prepare --nlp` 產出、尚未跑過 LLM refine）digest 不變但仍需完成全書 LLM
    pass。**須有 per-chapter refine provenance**：ledger 或 `nlp/` 記錄每章
    「已 refine（revision + 章指紋）」，skip 條件 = digest 未變 **且** 該章
    已 refine；`--force` 強制重跑 refine
  - 驗證：拿一個只有 sidecar（無 ledger refine 記錄）的書 → `prepare-nlp`
    → 該章仍執行 LLM pass 並寫 ledger；重跑 → 真 skip
- [ ] 驗證：`uv run trans-novel prepare-nlp sample_ja` → sidecar 生成 + ledger
  pos.json 寫入（含 occurrence/confidence）；重跑 skip；low-conf 條目不套用

### Phase 3：`prepare-nlp-set` → **T07（DEPRECATED，不實作）**
- [ ] ~~list / confirm / freeze / unfreeze~~ —— v9 方向作廢，不建此命令
- [ ] 替代：低 confidence 走 `review-nlp --show-low`（COMMENT 機制，C6）

### Phase 4：`review-nlp` 命令 → **T08-prepare-nlp-review（RE-SCOPE）**
- [ ] cli.py 新命令 `review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
- [ ] 範圍解析：chapter / sentence（segment_ref `ch{N}-text{M}`）/ paragraph
  （text_segments 連續塊，沿 _pack_contiguous L2929 包裝；CLI 顯示段落序）
- [ ] LLM refine（kinds=["pos","ner"]）→ apply_fixes（同 Phase 2 規則）
  → overlay 重建 → 印 diff（from→to + confidence + comment + occurrence）
- [ ] `--show-low`：掃 ledger 列 confidence < 門檻條目
- [ ] `_ask_json` parse 失敗回退預設值（不中斷）；無翻譯 gate
- [ ] 驗證：`uv run trans-novel review-nlp sample_ja --chapter 0 --sentence ch0-text3`
  → ledger revision+1、diff 輸出；`--show-low` 列表正確；nlp json 未被直接修改
  （僅 overlay 重建）

### Phase 5：整合與收尾（本 meta 直接負責）
- [ ] 前置：T03/T05/T06/T08 完成（各自驗證通過）
- [ ] translator 吃標注整合：`_call_batch` 加 nlp_annotations；prompt 加
  `$nlp_annotations` 區塊；orchestrator 翻譯步驟載入 overlay 後標注
  （無 sidecar → None 原路退化）
- [ ] 全書 smoke（Oracle #6 真實驗證）：真實單章 → 單一 span POS 修正 →
  overlay → 捕獲 prompt → live translate → 主上檢視譯文改善
- [ ] 收斂測試：一輪 review-nlp 後 revision 無變化 → 停
- [ ] 既有翻譯流程回歸：glossary extractor 行為不變；無 sidecar 書翻譯正常
- [ ] ruff + pytest 全綠；`uv run trans-novel --help` 顯示 prepare-nlp / review-nlp
- [ ] 最後 2.2 全範圍檢查（`.trellis/scripts/get_context.py --mode packages` → 各 package Quality Check）
- [ ] Phase 3.3 spec update（ledger 契約 + overlay + translator 標注契約寫入
  .trellis/spec/backend/；flow-diagrams.md 已含 v9 段落）

## 驗證命令速查（v9）

```bash
uv run trans-novel prepare-nlp <book> [--confidence X]
uv run trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]
uv run trans-novel translate <book>          # 吃 overlay 後標注
uv run pytest
uv run ruff check .
```

## 風險檔案 / 回滾點（v9）

| 風險 | 檔案 | 回滾 |
|---|---|---|
| LLM 修正品質不穩 | refine pass | 高 confidence 門檻（0.9）；低 conf 留 ledger 不套用；主上 --show-low 檢視 |
| 同詞異義誤覆寫 | apply_fixes | occurrence 定位 + from-match 驗證；僅 scope=global 升投影 |
| LLM 重跑隨機漂移 | overlay 重建 | ledger revision + 確定性重建（同標注同輸出）|
| 誤寫 sidecar / V1 違約 | overlay | sidecar 是投影，重跑即恢復；confidence 永不寫 sidecar |
| translator prompt 變長 | translator | 壓縮格式（`0: ペニス/NR`）+ refine_batch_size 上限 |
| LLM parse 失敗 | prepare-nlp/review-nlp | `_ask_json` 回退預設值，不中斷 |
| ledger 併發損毀 | ledger.py | 原子寫 + `.run.lock`；ledger 為 SSOT 可手動編輯 |

---

## Appendix A（DEPRECATED，2026-08-12）：v3 執行計畫全文

> **本附錄為 v3 執行計畫完整保留（決策軌跡，不刪）**。v3 已作廢，被 v9
> （本文檔主體）取代。**任何未來 AI session 讀到本附錄時必須知道：這是歷史
> 執行計畫，不是現行計畫**。v3 作廢原因見 `research/pos-llm-fix-design.md` §0.3
> 第三次糾正（主上親寫 6 步規格）。

### v3 依賴順序總覽

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約）── 必等（已落地 2026-08-11）
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等（已落地 2026-08-12）
Gate C: 08-10-T03-glossary-llm-loop 完成（dump 資產 + HanLP dictionary C 通道）── 必等
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後
Gate E: 08-11-T05-nlp-lexicon 完成（source-lexicon.tsv 模組 + upsert_term 契約小改）── 必等
Gate F: 08-11-T06 prepare-nlp-cmd / T07 prepare-nlp-set / T08 prepare-nlp-review ── 命令層
──► meta 整合（本任務 Phase 5）
```

### v3 執行 Checklist

- **Phase 0**：介面凍結與連結（與 v9 同，已完成）
- **Phase 1：source-lexicon 基礎 → T05**：
  - source-lexicon.tsv 讀寫模組（TSV 3 欄；註解行；原子寫；frozen 標記）
  - `rebuild_fingerprint` = `hash(source_digest + analyzer_id + dict_identity)`
  - `upsert_term` 契約小改「existing.target 空 → 直接填充不記 conflict」
    （store.py:428 前加判斷）
- **Phase 2：`prepare-nlp` 命令骨架 → T06**：
  - cli.py `prepare-nlp`；dict 組裝（global 資產 ∪ per-book frozen lexicon）；
    runner 接受 dictionary；`_PIPE_CACHE` key 含 dictionary 身份
  - 重建語意：清空 nlp/ 重標註 + glossary.db 錨點增量同步（逐條守則：
    不存在 insert / target 空 merge / target 非空 SKIP；不清庫、不刪既有 target、
    冪等）；無 --force 且 rebuild_fingerprint 未變 → skip
  - 驗證：「クリトリス」不再切散（dict 注入後）
- **Phase 3：`prepare-nlp-set` → T07**：list / confirm / freeze / unfreeze；
  文案防禦「confirm 只確認原文詞界，不確認譯法」
- **Phase 4：`prepare-nlp-review` → T08**：逐章 LLM 讀 nlp json → 候選
  `{source,type,reason}` 合併入 TSV pending；取證存 nlp/review-<ts>/；
  不寫回 nlp json
- **Phase 5：整合與收尾**：全書 smoke（① prepare-nlp ② review ③ set confirm
  ④ freeze ⑤ prepare-nlp ⑥ 解凍下一輪）；extractor 回歸；ruff + pytest 綠

### v3 驗證命令速查

```bash
uv run trans-novel prepare-nlp <book> [--force]
uv run trans-novel prepare-nlp-review <book> [--chapter N]
uv run trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze
uv run pytest
uv run ruff check .
```

### v3 風險檔案 / 回滾點

| 風險 | 檔案 | 回滾 |
|---|---|---|
| 誤刪 source-lexicon（SSOT） | prepare-nlp 清空邏輯 | lexicon 在書根 nlp/ 之外；任何命令不得刪除 |
| 誤動 glossary.db | prepare-nlp 重建 | 重建作用域僅 nlp/；sqlite3 驗證 |
| _PIPE_CACHE dict 污染 | nlp/runner.py | cache key 含 dictionary identity |
| lexicon 併發合併損毀 | source-lexicon 寫入模組 | 原子寫 + lock；TSV 可手動修復 |
| LLM 候選 parse 失敗 | prepare-nlp-review | `_ask_json` 回退預設值，不中斷 |

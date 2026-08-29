# 語言認知學診斷報告（2026-08-13，E1-E6 評分）

> 依 `.trellis/spec/guides/high-entropy-review-guide.md` 對 8 份契約文件逐檔評分。
> 主上 2026-08-13 全域元指令：契約文件必須 high-entropy——主上原話 verbatim（一字
> 不改含錯拼）+ 決策演進鏈 + 否決軌跡 + 代價 + 實錘出處。診斷目的：找出 low-entropy
> 段供重寫，防未來 AI 誤判（「You always summary my context into low entropy text.
> you bad always.」）。

## 評分總表（6 維 × 1-5，滿分 30；單維 ≤2 = 不通過）

| 檔案 | E1 意圖 | E2 決策 | E3 對抗 | E4 契約精確 | E5 歷史 | E6 未來 | 總分 | 判定 |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| meta prd.md | 5 | 5 | 5 | 4 | 5 | 5 | 29 | ✅ 通過 |
| meta design.md | 4 | 4 | 4 | 3 | 5 | 4 | 24 | ✅ 通過 |
| T06 prd.md | 4 | 4 | 4 | 2 | 5 | 4 | 23 | ❌ 不通過 |
| T05 prd.md | 4 | 4 | 4 | 2 | 5 | 2 | 21 | ❌ 不通過 |
| T08 prd.md | 4 | 4 | 3 | 1 | 5 | 3 | 20 | ❌ 不通過 |
| meta implement.md | 2 | 3 | 4 | 3 | 5 | 2 | 19 | ❌ 不通過 |
| flow-diagrams.md | 2 | 4 | 2 | 3 | 5 | 3 | 19 | ❌ 不通過 |
| glossary-guidelines.md | 2 | 3 | 3 | 1 | 5 | 3 | 17 | ❌ 不通過 |

## 跨檔一致性錯誤（5 項，全部實證）

1. **review-nlp 現行能力誤導**：T08 標題「POS/NER ... CURRENT」+ :113「唯一可執行」
   暗示 POS+NER 已可跑；`cli.py:784` 實際 `kinds=["pos"]`（2026-08-13 審查收斂
   POS-only）。修正：全檔固定術語 `CURRENT implementation: POS-only` /
   `TARGET: POS + ner_dict_tags after T08 delivery`。
2. **T05 執行結果未落檔**：T05 AC 33 條全未勾；現碼已有 schema-B APIs
   （`load_corrections`/`upsert_pos`/`upsert_ner_dict_tag`/`ner_dict_tags_for_hanlp`）
   與 tests（legacy/NER/roundtrip cases）。修正：勾選完成項 + 附實作摘要；
   未完成 T06/T08 接縫單獨標註，不可把整個 T05 判未做。
3. **legacy migration 缺主上裁示原話**：T05/T06/meta design/spec 都只有
   「fail-fast + 落清單」結論，無主上「空想 error 不參與決策」原話與「禁止或捨棄」
   出處。修正：貼 master-quotes 原話 + P0-2 審查→否決自動猜→分工→代價決策鏈。
4. **corrections schema_version 衝突**：`glossary-guidelines.md:602` 稱 corrections
   ledger `schema_version`「不動」（§6.3 仍查）；現行結構 B 無 schema_version、
   `ledger.py:214-216` 不驗此欄。修正：標 historical v12，現行改「無 schema_version」。
5. **T05 NER mutation 語意漂移**：T05 prd 同時寫「conflict/dropped」與「新增或覆寫」；
   現碼 `upsert_ner_dict_tag`（ledger.py）保留既有、回 `conflict`、revision 不變。
   修正：唯一語意定為 conflict preserve；若要覆寫，先改 code/test 再改契約。

## 逐檔重寫指引（供 fixer 執行）

### T05 prd.md（21 分）
- :121-230 REDESIGN Requirements/Acceptance：前置 `master-quotes §5` 原話 blockquote
  （「1. 全走 HanLP dict_tags...」「1. OK, keep only one from...」「2. why kind 欄位?」）
  + kind 演進代價表
- :199-207 Legacy migration：貼主上反空想原話（master-quotes §9 或 AGENTS.md 定案）+ P0-2
  審查→舊 entry 缺 N-gram→否決自動猜→T05/T06 分工→資料不丟代價；出處
  `review-2026-08-13-prd-design.md:34-40`
- :170-185 conflict/dropped：固定現碼語意（保留既有、`conflict`、revision 不變；
  出處 ledger.py:341-413）
- :209-230 AC：勾已完成項 + 實作摘要（檔案/測試名/驗證輸出/未完成接縫）

### meta prd.md（29 分，僅小補）
- 契約 5（:79-95）：貼 master-quotes §5 原話 + 回指 T05 `mark_refined` shape；
  範例不可省略 `kinds`
- REDESIGN 定稿段：加「契約 5.1 Legacy migration」摘要，回指 flow-diagrams.md:145-180

### meta design.md（24 分）
- §1.5 開頭：至少貼 master-quotes §2 引爆點、§5 kind、§8 A 案三組原話
- :109-139：每項加 `CURRENT code` / `TARGET contract` 標籤（POS-only 只屬現碼）
- :569-582 migration：共享決策表（與 T05/T06/spec 同一份，不各自壓縮）

### meta implement.md（19 分）
- RD-1~RD-6：每 block 前放最短 verbatim + 決策表連結；RD-2 補 A 案演進鏈
  （HANDOFF_0813_1808:54-61,164-171）；RD-3 明示 T08 現行 POS-only；
  RD-6 拆「T05 已完成」vs「T06/T08/T09 未完成」，不得讓未來 AI 重做 ledger

### T06 prd.md（23 分）
- header：改「REDESIGN CURRENT / v12 historical」
- :283-505 v12 Goal/Requirements：整段標 historical snapshot（或拆 POS 基底/NER 已廢）
- :183-201 migration：補主上原話 + 否決自動猜 + 人工 review 成本
- :86-103 A 案：狀態表 `DONE: runner signature` / `TODO: resolver injection`

### T08 prd.md（20 分）
- header：`CURRENT implementation = POS-only`；`TARGET = POS + NER dict_tags`
- :113-159：改「唯一 target contract」+ 缺 parser/prompt/derivation/integration tests
- :171-177 重排願景：貼 master-quotes §10 原話全文
- :385-411 代價警示：只保留現行 POS warning；NER v12 語移 historical block

### glossary-guidelines.md（17 分，最優先）
- §6.1（:424-436）：貼 master-quotes §1/§2/§10 原話 + 譯文錯→標注修正→重譯引爆鏈
- §6.2.1（:481-509）：與 T05/T06 共用同一份 migration 決策表
- Common Mistakes :602：修正 schema_version 衝突（現行結構 B 無此欄，標 historical）

### flow-diagrams.md（19 分）
- 契約 3（:59-80）：嵌 master-quotes §4 verbatim（Why from / -2 / don't guess）+ 官方 API
- 契約 5（:87-101）：嵌 master-quotes §5 兩句 + kind 演進表
- 契約 5.1（:145-180）：共享 migration 高熵表 + 主上反空想裁示
- 契約 6（:183-211）：加 owner/status/驗收矩陣（T04 機制 vs T06 seam vs T09 對接）

## 重寫優先序
glossary-guidelines(17) → T08(20) → T05(21) → meta implement(19) → flow-diagrams(19)
→ T06(23) → meta design(24) → meta prd(29)

## 重寫後複審
重寫完成後派 oracle 依 high-entropy-review-guide §3 複審：抽 3 檔（meta prd / meta
design / 任一 child prd）E1-E6 複評，全部 ≥3 分 = 通過。

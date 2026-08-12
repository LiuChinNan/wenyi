# glossary-llm-loop：prepare-nlp → LLM 修正 POS/NER → corrections.json → translate 閉環（v12）

> **v12 定稿（2026-08-12，主上定案 A）**。前序：v10 實作被 Oracle 裁 NO-GO、
> 主上推翻「ledger+overlay 覆寫 sidecar」整組設計。v12 核心轉變：
> - **sidecar = 只讀 raw**（HanLP baseline，永不覆寫）；
> - **修正只在 corrections.json**（POS+NER 合一，entries 帶 `kind`）；
> - **overlay = 消費端（translate）即時純函數，不落盤**；
> - review-nlp **只寫 corrections.json**，不碰 sidecar、不碰 chapters。
>
> 完整意圖原典（主上原話、C1–C6 約束、v1→v10 偏航軌跡）見
> `research/pos-llm-fix-design.md`（v10 為意圖原典，v12 於 §8 追加）。本檔為
> v12 工作規格，舊 v10 設計標 DEPRECATED 附於 Appendix A（不刪）。

## Goal

建立 POS/NER 標注的 LLM 修正閉環：HanLP 標注（raw，只讀）→ LLM 全書修正
POS / 針對性 refine POS+NER → 修正落 **corrections.json**（唯一 SSOT）→
translate 時 overlay 即時套用 → 譯文更準 → 主上發現錯 → review-nlp 針對性
refine → 重譯，直到收斂。

```
prepare-nlp（HanLP tok/pos/ner → sidecar raw 只讀 → LLM 修正 POS → corrections.json）
  → translate（overlay 即時套用 corrections → translator 吃標注）   # T09 接線
  → 主上 review ZH 譯文 → 發現錯
  → review-nlp（範圍 refine POS/NER，--confidence override，--show-low）
     → 只寫 corrections.json
  → translate 重譯 → 主上再看 → 收斂
```

核心：**LLM 是自動 fixer**（全自動，不逐步問主上）；半自動 = 高 confidence
自動寫 corrections、低 confidence 帶 confidence key 留 corrections，
`review-nlp --show-low` 轉主上檢視（沿 repo glossary conflicts + resolve 既有模式）。

## 價值排序（v12 新增，主上 2026-08-12 原話）

**NLP(60) < LLM auto-fix(80) < 主上續修(100)**。

- HanLP 快、便宜、本地、可隨時重跑——**raw 不是資產，貴的是 LLM（cloud）**。
- NLP 初稿一點都不重要；LLM review 修過才 80 分；**主上續修才是核心（100 分）**。
- **設計目標 = 讓主上續修順暢**：corrections.json 要有像 `glossary resolve`
  的人工裁決介面（`--show-low` 列低信心項 → 主上手改 corrections.json）。

## Background（證據 / 約束）

- **約束 C1–C6**（不可違背，完整原文見 research §0.2）：C1 不信任本地 LLM（須
  cloud provider）/ C2 不信任 HanLP 標注（初始值，須 LLM 覆核）/ C3 主上只
  看 ZH 譯文 / C4 不要 LLM 審 ZH 譯文 / C5 fixer 全自動 / C6 半自動沿 repo
  review/qa 模式（comment + confidence + 低信心轉人工）。
- **C1′（Oracle）**：`refine_tier: strong` 是品質等級，非 provider；cloud 保證
  = 操作前提：`llm.provider` 須為 cloud（deepseek/openai/openrouter/gemini），
  非 ollama/vllm/fake；smoke 實跑真 provider 驗證。
- **repo 既有 code 事實（實證，已讀）**：
  - chapter JSON（`chapters/ch{N}.json`）：`source + target` 同檔同段，meta 可擴充；
    大章 ch6 267KB/542 段。
  - sidecar（`state/<book>/nlp/ch{N}.nlp.json`，runner.py:229-270）：HanLP
    tok/pos/ner + `lexical_evidence`；**無 source key**（source 只在 chapters）。
    `nlp_chapter_is_valid`（runstore.py:314-338）schema_version/source_digest/
    analyzer_id 全匹配才有效——**V1 嚴驗，不遷移**。
  - sidecar 現役角色 = glossary extractor 的源文證據輸入（R-18 錨定）；
    **translator 現在不吃 nlp**（T09 才加）。
  - glossary data cleaning loop（store.py）：extractor 抽詞 → 撞譯法不同 →
    `_log_conflict` 寫 term_conflicts（resolved=0）+ status='conflict' → 主上
    `glossary resolve` → 收斂。**這是 v12 人工裁決介面的參考範本。**
  - SegmentRef.ref = `ch{N}:text{M}:seg{K}`（review_evidence.py:40-57）：
    text_index = text_segments 過濾後序（不連續）、segment_index = chapter JSON
    原始 index。
- **Agent 契約**：`_ask_json(system, user, *, tier, key, default, max_tokens)`
  （base.py:26-35）；stage 自動 = 類名；失敗回退 default 不中斷。
- **CLI 模式**：`prepare(input, nlp: bool)` cli.py:560 → `_prepare_impl`；
  `review(input, chapter)` cli.py:576 → `orch.run_review` L608。
- **測試模式**：test_nlp.py mock pipe 用 `patch.dict(...runner._PIPE_CACHE)`；
  test_cli.py 用 typer CliRunner。

## Requirements

1. **`prepare-nlp` 命令**：HanLP tok/pos/ner → **sidecar raw（只讀，不覆寫）**；
   接著 LLM 全書修正 POS（filter kind=pos）→ 寫 **corrections.json**（高
   confidence 自動、低 confidence 帶 key 留）。**不 overlay 寫回 sidecar**。
2. **`review-nlp` 命令**：範圍 refine POS+NER——`--chapter N` / `--sentence
   ch{N}:text{M}:seg{K}` / `--paragraph P` / `--confidence X`（override）/
   `--show-low`（列 corrections 低 confidence 項）。**只寫 corrections.json，
   不碰 sidecar、不碰 chapters**。
3. **translator 吃標注**：translate 時 `apply_pos_ner_overlay`（sidecar raw +
   corrections）→ 即時套用 → 傳 translator prompt（**純函數，不落盤**）。無
   sidecar → 原路退化。**> 移交 T09**（08-12-translator-nlp-consume）：本任務
   收縮為 corrections.json + prepare-nlp + review-nlp 主體；overlay 即時套用
   的消費端接線由 T09 承擔。
4. **corrections.json 唯一 SSOT**（取代 v10 的 pos.json/ner.json 雙檔）：單一
   檔，POS+NER 合一，entries 帶 `kind`；含 revision/occurrences（雙 key：
   text_index + segment_index，與 SegmentRef 同構）/scope/confidence/comment/
   source/updated_at/**refined（per-chapter refine provenance）**；sidecar 是
   衍生 raw，corrections 是修正真相。T06 從 corrections 生成 dict_tags 投影。
5. **不違背既有契約**：glossary.db 仍是 SSOT；translator 對齊保證（等長數組、
   逐段兜底）不破；無 sidecar 時現行為零退化（測試不破）。
6. **無正文章跳過**：表紙/目次/版權頁等無實質正文章，sidecar 仍產、跳過 LLM
   refine pass（省 token）。

## 技術決策（v12）

- **D1（修正載體）**：**corrections.json**（`state/<book>/nlp/corrections.json`），
  單一檔、POS+NER 合一，entries 帶 `kind ∈ {pos, ner}`；含
  revision/**refined（per-chapter provenance）**/occurrences（雙 key：text_index
  + segment_index，沿 SegmentRef.ref `ch{N}:text{M}:seg{K}`）/scope/confidence/
  comment/source/updated_at。格式供 T06 生成 HanLP dict_tags 投影。（**v12
  關鍵：合一單檔，回應主上「why so many json」**。）
- **D2（sidecar 角色，主上定 A）**：sidecar = **只讀 raw baseline**（HanLP
  runner 寫，V1 schema 不遷移）。**任何修正路徑不得覆寫 sidecar**。overlay 是
  消費端即時純函數（見 D4），結果不落盤。
- **D3（半自動）**：confidence ≥ 門檻自動寫 corrections；< 門檻帶 key 留
  corrections（不套用）；`--show-low` 轉主上檢視。同 repo glossary
  conflicts/resolve 模式。
- **D4（LLM fixer + overlay 純函數）**：`nlp/refine.py` 共用核心
  （prepare/review-nlp 同用），per chapter batch，`_ask_json` 結構驗證，失敗
  回退不中斷；fix 必帶 occurrence 定位（chapter/text_index/segment_index/token
  + from-match 驗證）。**`apply_fixes` 只寫 corrections.json**；
  **`apply_pos_ner_overlay(sidecar, corrections) -> dict` 是純函數**（輸入
  sidecar raw + corrections，回傳套用後的 sidecar 形狀 dict，不寫檔）。
- **D5（Oracle 修正 + v12 修正）**：prepare 只修 POS（review-nlp 才 POS+NER）；
  corrections revision 消 LLM 重跑隨機；真 HanLP + 真 provider smoke；**v12
  刪除 v10 的 overlay 寫回 sidecar（cli.py:608-610）**。

## Acceptance Criteria

- [ ] `prepare-nlp <input>`：HanLP 標注 → **sidecar raw 產出（不覆寫）**；LLM
      修正 POS（filter kind=pos）→ corrections.json 產生（revision/refined/
      occurrences/confidence）；conf ≥ 門檻寫入、低 confidence 留 key；表紙/
      目次等無正文章跳過 LLM pass。
- [ ] `review-nlp <input> --chapter N` / `--sentence ch3:text15:seg17` /
      `--paragraph P` 各能限定範圍 refine POS+NER；`--confidence X` 覆蓋 config
      門檻；`--show-low` 列出 corrections 低 confidence 項；**review-nlp 不修改
      sidecar、不修改 chapters**。
- [ ] corrections.json 為單一 SSOT（POS+NER 合一，entries 帶 kind）；從
      corrections 可確定性重建任一章 overlay 結果（pure fn）。
- [ ] overlay 純函數存在且被 translate 消費端呼叫（T09 接線）；無 sidecar →
      原路退化（既有測試不破）。**> 移交 T09：此 AC 由 T09 驗收。**
- [ ] config.yaml 有 nlp.confidence_upper / refine_tier / refine_batch_size；
      NlpConfig 對應欄位。
- [ ] 真 HanLP + 真 provider smoke 測試存在（Oracle #6）。
- [ ] 全測試套件無回歸（現有 + 新增 test_refine.py / test_corrections.py /
      test_overlay.py 全綠；**test_translator_nlp.py 屬 T09 驗收，T03 不列**）。

## Out of Scope

- HanLP runner 注入通道（tok dict_force + pos/ner dict_tags）——**T06**。
- glossary dump 資產 + HanLP dictionary 注入（舊 v3 方向，已廢棄）。
- HanLP 模型訓練/微調。
- LLM 審 ZH 譯文（主上否決：主上自己看譯文）。
- translator 消費標注的接線與測試——**T09**。

## Notes

- 依賴既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、CLI
  Typer 模式、extractor lexical_evidence（保留間接通道）。
- 無新增 DB schema、無 migrate。
- **v12 相對 v10 的最小差異**：sidecar 從「可被 overlay 覆寫」改為「只讀 raw」；
  pos.json/ner.json 雙檔合一為 corrections.json；overlay 從「落盤重建」改為
  「消費端即時純函數」。其餘（occurrence 雙 key、refined provenance、
  半自動、無正文跳過）繼承 v10 已驗證契約。

---

## Appendix A — DEPRECATED v10 設計（2026-08-12，被推翻）

> Deprecated by v12（主上定案 A + Oracle P0）。保留決策軌跡，不刪。

- v10 產物：`nlp/ledger.py`、`nlp/refine.py`（PosNerRefiner/apply_fixes/
  apply_pos_ner_overlay）、`cli.py` prepare-nlp/review-nlp、`config` 3 欄位、
  prompts、runstore ledger path；測試 test_ledger/test_refine/test_overlay。
- v10 特徵：ledger SSOT（pos.json/ner.json 雙檔）+ **apply_fixes 只寫 ledger +
  overlay 覆寫 sidecar**。
- **被推翻根因（Oracle P0）**：overlay 覆寫唯一 raw baseline → 無法由 ledger
  確定性重建 sidecar；from-match 失效。v12 改 sidecar 只讀 + overlay 即時純
  函數解此。
- 其餘 v10 契約（occurrence 雙 key / refined provenance / 半自動 / 無正文跳過
  / cloud allowlist / --force）在 v12 沿用，見上方 Requirements / 技術決策。

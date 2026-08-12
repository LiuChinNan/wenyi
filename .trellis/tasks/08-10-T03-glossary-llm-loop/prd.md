# glossary-llm-loop：prepare-nlp → LLM 修正 POS/NER → translate 閉環（v9）

> 主上 2026-08-12 定調（v8 定稿，v9 吸收 Oracle 契約修正）：**LLM 修正/回寫
> POS/NER 標注**，translator 直接吃 nlp 標注。閉環六步：
> 1. `prepare-nlp <input>`：HanLP token/POS/NER
> 2. LLM 修正/回寫 POS 標注（POS.json = nlp JSON 側車檔），全書跑，
>    default confidence level upper 在 config.yaml
> 3. `translate` → 主上 review 最終 ZH 譯文發現錯
> 4. `review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
>    [--confidence X] [--show-low]`：review/refine POS/NER（by chapter /
>    by sentence / by paragraph），arg 可 override confidence upper
> 5. 再 `translate` 重譯
> 6. 收斂：譯文正確 / 無新修正
> 詳細設計：`research/pos-llm-fix-design.md`（v9）。
> **Oracle 審查（2026-08-12）**：方向不推翻，落地契約閉合——ledger 唯一
> SSOT（sidecar 投影）、fix 帶 occurrence 定位、prepare 只修 POS、
> confidence 留 ledger 不遷移 sidecar V1 schema、真 HanLP+provider smoke。

## Goal

建立 POS/NER 標注的 LLM 修正閉環：HanLP 標注 → LLM 全書修正 POS →
translator 直接吃修正後標注 → 譯文更準 → 主上發現錯 → review-nlp 針對性
refine → 重譯，直到收斂。

```
prepare-nlp（HanLP tok/pos/ner → sidecar + LLM 修正 POS → ledger pos.json）
  → translate（ledger overlay 確定性重建 → translator 直接吃標注）
  → 主上 review ZH 譯文 → 發現錯
  → review-nlp（範圍 refine POS/NER，--confidence override，--show-low）
  → translate 重譯 → 主上再看 → 收斂
```

核心：**LLM 是自動 fixer**（全自動，不逐步問主上）；半自動 = 高 confidence
自動寫 ledger、低 confidence 帶 confidence key 留 ledger，`review-nlp
--show-low` 轉主上檢視（沿 repo glossary conflicts + resolve 既有模式）。

## Background（證據）

- **HanLP 標注不可信（實測）**：`tests/test_nlp_real.py` 證實 R-18 語料
  斷詞不穩（肉棒→肉+棒、クリトリス→ク/リト/リ/ス）。
- **POS/NER dict_tags 依賴 tok（實測 hanlp 2.1.3）**：`pipe['pos/ctb'].
  dict_tags` / `pipe['ner/msra'].dict_tags` 對 tok 層切好的 token 序列
  longest-prefix-match（runner.py:180-187 取 token_key）；tok 沒切出 → 永不命中。
  注入須成對：tok dict_force + pos/ner dict_tags（屬 T06，本任務不碰 runner）。
- **translator 現況（exp-6 #3）**：translator **不吃** nlp 標注；僅 glossary
  extractor 吃 lexical_evidence 聚合（extractor.py:34-66）。**主上 2026-08-12
  定案：translator 直接吃 nlp 標注**（overlay 後 sidecar 標注進 translator
  prompt）。
- **nlp sidecar（現有）**：`state/<book>/nlp/ch{N}.nlp.json`（runstore.py:200-207）
  schema：`{chapter, source_lang, analyzer_id, schema_version:1, source_digest,
  segments:[{index, tok[], pos[], ner[]}], lexical_evidence}`。冪等校驗
  `nlp_chapter_is_valid`（runstore.py:304-338，**schema 嚴驗 → V1 不遷移**）。
- **Agent 契約**：`_ask_json(system, user, *, tier, key, default, max_tokens)`
  （base.py:26-35）；stage 自動 = 類名（base.py:49）；失敗回退 default 不中斷。
- **CLI 模式**：`prepare(input, nlp: bool)` cli.py:560 → `_prepare_impl` L414 →
  `orch.prepare_for_translation` L441；`review(input, chapter: int|None)` cli.py:576
  → `orch.run_review(input, chapter=chapter)` L608（--chapter typer Option 模式）。
- **translator 呼叫點**：orchestrator.py:2963 `translate_batch(sources,
  glossary_terms=..., style=..., context=..., book_synopsis=..., chapter_digest=...)`
  （`_process_batch` L2945，batch 為 `_pack_contiguous` L2929 連續塊）。
- **tagset**：無完整白名單表；runner 僅 `_NOUN_PREFIX="N"` 前綴判斷
  （runner.py:52-53,68-70）+ key `pos/ctb`/`pos/npcmj`（L182-186）。
- **測試模式**：test_nlp.py mock pipe 用 `patch.dict("...runner._PIPE_CACHE",
  {模型名: _fake_pipe(raw)})`（L137-140）；test_cli.py 用 typer CliRunner。

## Requirements

1. **`prepare-nlp` 命令**：HanLP tok/pos/ner → sidecar（現有 prepare --nlp
   邏輯擴充），接著 **LLM 全書修正 POS（filter kind=pos）** → 寫 ledger
   pos.json（高 confidence 自動，低 confidence 帶 key 留 ledger）→ overlay
   確定性重建 sidecar。
2. **`review-nlp` 命令**：範圍 refine POS+NER——`--chapter N`（章）/
   `--sentence S`（segment，`ch{N}-text{M}`）/ `--paragraph P`（段聚合）/
   `--confidence X`（override config 門檻）/ `--show-low`（列 ledger 低
   confidence 項）。
3. **translator 直接吃 nlp 標注**：overlay 後 sidecar 標注進 translator
   prompt（$nlp_annotations 區塊 + system 規則）；無 sidecar → 原路退化。
   **> 已移交 T09（08-12-translator-nlp-consume，2026-08-12 主上定案 A）**：
   本任務收縮為 ledger + prepare-nlp + review-nlp 主體；translator 消費
   標注為獨立交付單元，見 T09 prd/design/implement。
4. **ledger 唯一 SSOT**：pos.json/ner.json 帶 revision/occurrences/
   confidence/provenance；sidecar 是衍生投影（確定性重建，V1 schema 不遷移）；
   T06 從 ledger 生成 dict_tags 投影。
5. **不違背既有契約**：glossary.db 仍是 SSOT；translator 對齊保證（等長
   數組、逐段兜底）不破；無 sidecar 時現行為零退化（測試不破）。

## 技術決策

- **D1（修正載體）**：correction ledger（`state/<book>/nlp/pos.json` /
  `ner.json`），含 revision/occurrences/scope/confidence/comment/source/
  updated_at；格式供 T06 生成 HanLP dict_tags 投影。
- **D2（生效通道，主上定案 B）**：translator 直接吃 nlp 標注——
  overlay 函式從 ledger 確定性重建 sidecar segments 的 pos/ner 欄位 →
  orchestrator 翻譯時載入 sidecar 傳 translator。
- **D3（半自動）**：confidence ≥ config 門檻自動寫 ledger；< 門檻帶 key 留
  ledger（不套用）；`--show-low` 轉主上檢視。同 repo glossary
  conflicts/resolve 模式。
- **D4（LLM fixer）**：`trans_novel/nlp/refine.py` 共用核心（prepare /
  review-nlp 同用），per chapter batch，`_ask_json` 結構驗證，失敗回退不中斷；
  fix 必帶 occurrence 定位（chapter/segment/token + from-match 驗證）。
- **D5（Oracle 修正）**：prepare 只修 POS（review-nlp 才 POS+NER）；
  ledger revision 消 LLM 重跑隨機；真 HanLP + 真 provider smoke。

## Acceptance Criteria

- [ ] `prepare-nlp <input>`：HanLP 標注 + LLM 修正 POS（filter kind=pos）→
      ledger pos.json 產生（revision/occurrences/confidence），conf ≥ 門檻
      overlay 確定性重建 sidecar。
- [ ] `review-nlp <input> --chapter N` / `--sentence ch3-text17` /
      `--paragraph P` 各能限定範圍 refine POS+NER；`--confidence X` 覆蓋
      config 門檻；`--show-low` 列出 ledger 低 confidence 項。
- [ ] translator prompt 含 $nlp_annotations 區塊；orchestrator 翻譯時載入
      sidecar 標注傳 translator；無 sidecar → 原路退化（既有測試不破）。
      **> 移交 T09：此 AC 由 T09 驗收（08-12-translator-nlp-consume），
      T03 不重複驗收。**
- [ ] config.yaml 有 nlp.confidence_upper / refine_tier / refine_batch_size；
      NlpConfig 對應欄位。
- [ ] 真 HanLP + 真 provider smoke 測試存在（Oracle #6）。
- [ ] 全測試套件無回歸（479+ 現有 + 新增 test_refine.py / test_ledger.py /
      test_overlay.py 全綠；**test_translator_nlp.py 屬 T09 驗收，T03 不列**）。

## Out of Scope

- HanLP runner 注入通道（tok dict_force + pos/ner dict_tags）——**T06**。
- glossary dump 資產 + HanLP dictionary 注入（舊 v3 方向，已廢棄，見
  research/pos-llm-fix-design.md §0 版本軌跡）。
- HanLP 模型訓練/微調。
- LLM 審 ZH 譯文（主上否決：主上自己看譯文）。

## Notes

- 依賴既有：nlp sidecar（runstore）、Agent 基類、translator 對齊保證、
  CLI Typer 模式、extractor lexical_evidence（保留間接通道）。
- 無新增 DB schema、無 migrate。

---

## Appendix A — DEPRECATED 舊方向（v3，2026-08-10，已廢棄）

> Deprecated by v4-v9（2026-08-11/12）。保留決策軌跡，不刪。完整版本
> 軌跡見 `research/pos-llm-fix-design.md` §0。舊方向 = glossary data
> cleaning loop（人工 refine → dump 全域資產 → HanLP dict 注入），與
> v8/v9（LLM 修正 POS/NER 標注 + translator 直接吃）**方向不同**。

- 舊 Goal：glossary.db 資料清理閉環——人工 refine → dump
  `assets/glossary/{lang}.json` → `hanlp.load(dictionary=資產)` 反哺斷詞。
- 舊決策：D1 C 通道（dictionary 注入）、D2 `{source: null}` 資產格式、
  D3 `glossary dump` 命令、D4 人工 refine 流程。
- 廢棄原因：主上規格重述（2026-08-12）——修正標注（非 glossary 資產）、
  LLM 自動 fixer（非人工 refine 為主）、translator 直接吃 nlp（非 dict
  注入通道）。dump/dict 注入邏輯若有價值，屬 T06 範圍，不在本任務。
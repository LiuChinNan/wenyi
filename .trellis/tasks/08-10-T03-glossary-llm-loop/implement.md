# Implement — LLM 修正 POS/NER 閉環（v9）

> 對應 prd：同目錄 `prd.md`；design：同目錄 `design.md`（v9 定稿）。
> 執行順序即下列清單；每步完成跑對應測試。

## 執行清單

1. **`trans_novel/nlp/ledger.py`**（新，correction ledger SSOT）
   - `load_ledger(path) -> dict`（缺檔 → `{"schema_version":1, "revision":0,
     "entries":[]}`）。
   - `upsert_entry(ledger, entry)`：revision+1；同 target+occurrence 衝突 →
     confidence 高者勝、低者記 comment（同 store.py upsert_term 模式；
     occurrence/chapter/segment/token 定位 key）。
   - `list_low_confidence(ledger, threshold)`（--show-low 用）。
   - `to_dict_tags_projection(ledger) -> dict[str, str]`（T06 投影：
     word→tag 純映射，scope=global 條目）。
   - `write_ledger(path, ledger)`（write_json_atomic 慣例）。
   - 測試 `tests/test_ledger.py`：空 ledger / upsert revision / 衝突裁定 /
     low-conf 過濾 / 投影（global 入、local 不入）。

2. **`trans_novel/nlp/refine.py`**（新，LLM 修正核心）
   - `class PosNerRefiner(Agent)`：
     `refine_chapter(chapter_data, kinds: list[str], confidence_upper)
     -> list[dict]`
     —— 建議 `[{"kind": pos|ner, "target", "from", "to", "occurrences":
     [{"chapter","segment","token"}], "scope", "comment", "confidence"}]`；
     `_ask_json(tier=config.nlp.refine_tier, key="fixes")`；結構驗證
     （kind ∈ kinds、to/comment/confidence/occurrences 必填、scope ∈
     {global,local}、confidence ∈ [0,1]，沿 reviewer.py:96-131
     ReviewOutputError 模式）；失敗回退空清單。
   - `apply_fixes(segments, fixes, ledger_pos, ledger_ner, confidence_upper)
     -> (applied, low_conf)`：conf ≥ 門檻 → upsert ledger + overlay；
     conf < 門檻 → 留 ledger 帶 key 不套用；from-match 驗證（現標注 == from
     才套用，防錯位，Oracle #3）。
   - `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner) -> dict`：從
     ledger **確定性重建** segments pos/ner 欄位（sidecar=投影，不寫
     confidence，V1 schema 不遷移，Oracle #1/#5）。
   - prompts：`prompts.py` 加 `NER_POS_REFINE_SYSTEM/USER` Template +
     `_DEFAULTS` 兩 key（沿 prompts.py:33-73,503-537，langprofile 注入
     src_label）；tagset 白名單提示（CTB/npcmj）；要求 occurrence 定位。
   - 測試 `tests/test_refine.py`（mock _ask_json 回傳固定建議）：
     高/低 confidence 分流、衝突勝出、結構錯回退空、occurrence 套用、
     kinds filter（pos-only vs pos+ner）。

3. **`trans_novel/cli.py` — `prepare-nlp` / `review-nlp` 命令**
   - `prepare_nlp(input, confidence: float|None = None)`：`_prepare_impl`
     HanLP sidecar 完成後 → 逐章 `refine_chapter(kinds=["pos"])` →
     `apply_fixes`（confidence 缺省取 config.nlp.confidence_upper）。
   - `review_nlp(input, chapter: int|None = None, sentence: str|None = None,
     paragraph: int|None = None, confidence: float|None = None,
     show_low: bool = False)`：
     - 範圍：--chapter / --sentence `ch{N}-text{M}` / --paragraph（章內
       text_segments 連續塊，沿 _pack_contiguous L2929；可組合）；
       sentence 解析沿 review_loop.py:751 segment.ref 格式；
     - --confidence X override；--show-low 掃 ledger 列 conf < 門檻項；
     - 流程：載入範圍 chapters → refine（kinds=["pos","ner"]）→
       apply_fixes → 印 diff（from → to + confidence + comment +
       occurrence）。
   - 沿 review 命令 typer Option 模式（cli.py:576-608）。
   - 測試 `tests/test_cli.py` 擴：兩命令 invoke 路徑（mock refine store）。

4. **`trans_novel/assemble/translator.py` + `prompts.py`**
   > **> 已移交 T09（08-12-translator-nlp-consume，2026-08-12 主上定案 A）**：
   > 本步驟由 T09 承擔（T09 implement 步驟 1-3）。保留決策軌跡，T03 不實作。

   - `Translator._call_batch` 加 `nlp_annotations: list[dict] | None = None`：
  **> 歷史設計標註：`list[dict]` 已由 T09 design §2.2 定案改為 `str | None`
  （render 後字串）；T03 不再定義此 API，現行契約以 T09 為準。**
     user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文
     譯文】前）；None → 區塊省略（空字串占位）。
   - `prompts.py`：`TRANSLATOR_SYSTEM` 加規則（NLP 標注是理解輔助，語境
     衝突以語境為準）；`TRANSLATOR_USER` 加區塊；`_DEFAULTS` 加
     `nlp_annotations` 預設空。
   - 標注壓縮格式：`0: ペニス/NR` 每段一行，無 ner 省略。
   - 測試 `tests/test_translator_nlp.py`：mock _ask_json 驗證 prompt 含
     nlp 區塊；None 不進區塊；既有 translator 測試不破。

5. **`trans_novel/pipeline/orchestrator.py`**
   > **> 已移交 T09（08-12-translator-nlp-consume，2026-08-12 主上定案 A）**：
   > 本步驟由 T09 承擔（T09 implement 步驟 4）。保留決策軌跡，T03 不實作。

   - `_process_batch`（L2945, translate_batch L2963）：翻譯前
     `runstore.load_nlp_chapter(ci)` → `apply_pos_ner_overlay`（讀
     ledger pos.json/ner.json）→ 傳 translator `nlp_annotations=`；無
     sidecar → None（原路退化）。
   - 測試：現有 orchestrator/translator 測試不破（無 sidecar 情境）。

6. **`trans_novel/config.py` + `config.yaml`**
   - `NlpConfig` 擴：`confidence_upper: float = 0.9`、
     `refine_tier: Tier = "strong"`、`refine_batch_size: int = 20`。
   - `config.yaml` nlp 區塊加三 key（對照現有 token_mtl/token_eos/models）。
   - 測試：現有 config 測試不破（預設值）。

7. **`tests/test_nlp_real.py` 擴充（真 smoke，Oracle #6）**
   - 真 HanLP：小樣本源文跑 prepare-nlp → sidecar 產出（現有模式）。
   - 真 provider：mock LLM 改真 LLM 一輪 refine 冒煙（可選 flag/skip，
     需 API key；無 key 則 skip，不破 CI）。

## 驗收命令

```bash
uv run pytest tests/ -q                                    # 全套件（479 現有 + 新增）
uv run pytest tests/test_ledger.py tests/test_refine.py tests/test_overlay.py -q
uv run pytest tests/test_cli.py tests/test_nlp.py -q
uv run ruff check trans_novel/nlp/ledger.py trans_novel/nlp/refine.py trans_novel/cli.py trans_novel/config.py
```

> 註：translator/orchestrator/annotations 的測試與 lint 屬 T09
> （08-12-translator-nlp-consume）驗收範圍，T03 不重複。

## Review Gates

- 每步完成跑對應測試（上列清單內嵌）。
- 步驟 3 完成後：`trellis-check` 審跨層（ledger/refine/cli/config）。
- 完成後：全套件綠才算完成；**translator 消費標注整合驗證 → T09 Gate C**
  （T03 overlay 完成後由 T09 驗收，見 T09 implement.md）。

## Rollback

- 步驟 1-3 失敗：只動新 ledger.py/refine.py + CLI，`prepare` 舊命令不動
  （prepare-nlp 是新增命令，不覆蓋 prepare）。
- 步驟 6 失敗：NlpConfig 預設值回退。
- **translator/orchestrator 接線回滾 → T09 Rollback**（`nlp_annotations=`
  不傳即恢復現行為；T03 不持有此責任）。
- 全程無 DB schema 變更、無 migrate、無破壞性操作。
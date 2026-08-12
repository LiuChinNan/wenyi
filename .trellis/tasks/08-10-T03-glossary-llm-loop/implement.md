# Implement — LLM 修正 POS/NER 閉環（v12，sidecar 只讀 + corrections.json 合一）

> 對應 prd：同目錄 `prd.md`（v12）；design：同目錄 `design.md`（v12 定稿）。
> 執行順序即下列清單；每步完成跑對應測試。**v12 三硬改**：① 不 overlay 寫回
> sidecar（刪 cli.py:608-610）；② pos.json/ner.json → corrections.json 單檔；
> ③ overlay 為純函數不落盤。

## 執行清單

1. **`trans_novel/nlp/ledger.py`**（改：corrections 載體）
    - `load_corrections(path) -> dict`（缺檔 → `{"schema_version":1,
      "revision":0, "refined":{}, "entries":[]}`）。
    - `upsert_entry(corrections, entry)`：revision+1；同 target+kind+occurrence
      衝突 → confidence 高者勝、低者記 comment（occurrence key = chapter+kind+
      text_index+segment_index+token；同 store.py upsert_term 模式）。
    - `mark_refined`/`is_refined`（v10：per-chapter refine provenance，冪等判斷）。
    - `list_low_confidence(corrections, threshold)`（--show-low 用）。
    - `to_dict_tags_projection(corrections) -> dict[str, str]`（T06 投影：
      word→tag 純映射，僅 scope=global 入）。
    - `write_corrections(path, corrections)`（write_json_atomic 慣例）。
    - **移除 v10 `applied: bool` 偏差**（handoff §3）。
    - 測試 `tests/test_corrections.py`（**取代 test_ledger.py**）：空 / upsert
      revision / 衝突裁定 / low-conf 過濾 / refined 標記與查詢 / 投影（global 入、
      local 不入）/ 單檔合一（pos+ner 同檔靠 kind）。

2. **`trans_novel/nlp/refine.py`**（新，LLM 修正核心）
    - `class PosNerRefiner(Agent)`：`refine_chapter(chapter_data, kinds:
      list[str], confidence_upper) -> list[dict]`——建議
      `[{"kind": pos|ner, "target", "from", "to", "occurrences":
      [{"chapter","text_index","segment_index","token"}], "scope", "comment",
      "confidence"}]`（occurrence 雙 key，與 SegmentRef 同構）；
      `_ask_json(tier=config.nlp.refine_tier, key="fixes")`；結構驗證
      （kind ∈ kinds、to/comment/confidence/occurrences 必填、scope ∈
      {global,local}、confidence ∈ [0,1]，沿 reviewer.py:96-131
      ReviewOutputError 模式）；失敗回退空清單。
    - `apply_fixes(chapter_segments, fixes, corrections, confidence_upper)
      -> (applied, low_conf)`：conf ≥ 門檻 → upsert corrections（**只寫
      corrections，不動 sidecar**）；conf < 門檻 → 留 corrections 帶 key 不套用；
      from-match 驗證（現標注 == from 才套用，防錯位，Oracle #3；ner from 可
      null）；成功後 `mark_refined(corrections, chapter, kinds)`。
    - `apply_pos_ner_overlay(sidecar: dict, corrections: dict) -> dict`：
      **純函數**（**v12 硬改**）：輸入 sidecar raw + corrections，回傳套用後
      sidecar 形狀 dict（segments pos/ner 欄位被 corrections 覆寫；from-match
      通過才套用）；**不寫檔、不寫 sidecar**。
    - prompts：`prompts.py` 加 `NER_POS_REFINE_SYSTEM/USER` Template + `_DEFAULTS`
      兩 key（沿 prompts.py:33-73,503-537，langprofile 注入 src_label）；
      tagset 白名單（CTB/npcmj）+ **NER 真實標籤空間提示**（B-ORG 對應 msra，
      Oracle P1）；要求 occurrence 定位。
    - 測試 `tests/test_refine.py`（mock _ask_json 回傳固定建議）：高/低
      confidence 分流、衝突勝出、結構錯回退空、occurrence 套用、kinds filter
      （pos-only vs pos+ner）、refined 標記、**NER span 相容驗證**。

3. **`trans_novel/cli.py` — `prepare-nlp` / `review-nlp` 命令**
    - `prepare_nlp(input, confidence: float|None = None)`：`_prepare_impl` HanLP
      sidecar（raw baseline）完成後 → 逐章 `refine_chapter(kinds=["pos"])` →
      `apply_fixes`（confidence 缺省取 config.nlp.confidence_upper）；
      **不 overlay 寫回 sidecar**（**v12 硬改：刪除 v10 cli.py:608-610 的
      `save_nlp_chapter(apply_pos_ner_overlay(...))`**）；
      **無正文章（表紙/目次，無 tok 段）跳過 LLM pass**（v10）。
    - `review_nlp(input, chapter: int|None = None, sentence: str|None = None,
      paragraph: int|None = None, confidence: float|None = None,
      show_low: bool = False)`：
      - 範圍：--chapter / --sentence **`ch{N}:text{M}:seg{K}`**（沿
        review_evidence.py:140 segment_ref / SegmentRef.ref :56）/ --paragraph
        （章內 text_segments 連續塊，沿 _pack_contiguous L2929；可組合）；
      - --confidence X override；--show-low 掃 corrections 列 conf < 門檻項；
      - 流程：載入範圍 chapters → refine（kinds=["pos","ner"]）→ apply_fixes
        → 印 diff（from → to + confidence + comment + occurrence）；
      - **review-nlp 只讀寫 corrections.json，不碰 sidecar、不碰 chapters**（v12）。
    - 沿 review 命令 typer Option 模式（cli.py:576-608）。
    - 測試 `tests/test_cli.py` 擴：兩命令 invoke 路徑（mock refine store）；
      **斷言 review-nlp 不修改 sidecar / chapters**。

4. **`trans_novel/config.py` + `config.yaml`**
    - `NlpConfig` 擴：`confidence_upper: float = 0.9`、
      `refine_tier: Tier = "strong"`、`refine_batch_size: int = 20`。
    - `config.yaml` nlp 區塊加三 key（對照現有 token_mtl/token_eos/models）。
    - **C1′ cloud allowlist（Oracle P1）**：refine 執行前校驗 `llm.provider` 為
      cloud provider（deepseek/openai/openrouter/gemini）；ollama/vllm/fake 跑
      refine 須 `--force` 才允許，否則拒絕並提示。
    - 測試：現有 config 測試不破；cloud allowlist 單元（fake provider 無
      --force 拒絕）。

5. **`trans_novel/assemble/translator.py` + `prompts.py` + orchestrator**
    > **> 已移交 T09（08-12-translator-nlp-consume）：本步驟由 T09 承擔**。
    > 保留決策軌跡，T03 不實作。T09 接線點：orchestrator 翻譯前
    > `load_nlp_chapter` → `apply_pos_ner_overlay(sidecar, corrections)`（即時
    > 純函數）→ 傳 translator `nlp_annotations=`；無 sidecar → None 退化。

6. **`tests/test_nlp_real.py` 擴充（真 smoke，Oracle #6）**
    - 真 HanLP：小樣本源文跑 prepare-nlp → sidecar raw 產出（現有模式）。
    - 真 provider：mock LLM 改真 LLM 一輪 refine 冒煙（需 API key；無 key skip，
      不破 CI）；cloud allowlist 下 fake provider 須 --force。

7. **清理 v10 殘骸**
    - 刪 `tests/test_ledger.py`（由 test_corrections.py 取代）；
    - 確認 `trans_novel/nlp/ledger.py` 不再寫 pos.json/ner.json、無 `applied`；
    - 確認 `cli.py:608-610` overlay 寫回已刪除。

## 驗收命令

```bash
uv run pytest tests/ -q                                    # 全套件（現有 + 新增）
uv run pytest tests/test_corrections.py tests/test_refine.py tests/test_overlay.py -q
uv run pytest tests/test_cli.py tests/test_nlp.py -q
uv run ruff check trans_novel/nlp/ledger.py trans_novel/nlp/refine.py trans_novel/cli.py trans_novel/config.py
```

> 註：translator/orchestrator/annotations 的測試與 lint 屬 T09 驗收範圍，T03
> 不重複。

## Review Gates

- 每步完成跑對應測試（上列清單內嵌）。
- 步驟 3 完成後：`trellis-check` 審跨層（corrections/refine/cli/config）。
- **sidecar 只讀不變式**新增斷言：prepare-nlp / review-nlp 前後 sidecar raw
  位元組不變（hash 比對）；overlay 純函數不寫檔。
- 完成後：全套件綠才算完成；**translator 消費標注整合驗證 → T09 Gate C**。

## Rollback

- 步驟 1-3 失敗：只動新 ledger.py/refine.py + CLI，`prepare` 舊命令不動
  （prepare-nlp 是新增命令，不覆蓋 prepare）。
- 步驟 4 失敗：NlpConfig 預設值回退。
- **translator/orchestrator 接線回滾 → T09 Rollback**（`nlp_annotations=` 不傳
  即恢復現行為；T03 不持有此責任）。
- 全程無 DB schema 變更、無 migrate、無破壞性操作；sidecar 只讀，誤寫可由
  HanLP 重跑再生（raw 非資產）。

# Glossary 抽取端閘門前移：type 白名單+結構拒收+reviewer 反轉

## Goal

解決 glossary 抽取炸量：一本書抽出 1806 條、89% 被 keep，其中大量普通名詞、整句對話、幻覺 type（實測 90+ 種 type 字串，「動作」根本不在代碼或 prompt 清單中）。閘門前移到 extract 端，讓不合格條目一開始就不入庫；同時反轉 reviewer 的 keep 偏置。

證據基線（2026-08-25 dry-run report `state/全人類…_All/glossary_review/20260825_214010.json`）：
- total 1806 / keep 1611 / noise 195
- 固定表達+固定表达 743 條（41%），大量為整句台詞（如「うわーっ、これって結構疲れるんだねえ」）
- 動作家族 ≈230 條，97% keep；type 字串含「動作/動作」「METAPHER」「SETING」「TERIM」等 LLM 自由發明值

## 根因（審查結論，file:line 實證）

1. `trans_novel/glossary/extractor.py:129-184`：唯一過濾是 source/target 字面命中——整句必然命中，形同虛設；無頻率/POS/type 門檻。
2. `trans_novel/glossary/store.py:23-28` 常數 6 值、`trans_novel/agents/prompts.py:781` prompt 列 8 值，兩者不一致且 `store.py:322` 不做白名單強制 → type 幻覺。
3. `orchestrator.py:471` NLP「高频名词」注入抽取 prompt（`extractor.py:61`）→ 誘導抽普通名詞。
4. `prompts.py:965`「拿不准就 keep」+ `cli.py:2797` 漏審預設 keep → 系統性 keep 偏置。

## Requirements

### R1 · type 白名單強制（store 層）
- `store.py` 的 type 收斂為單一 SSOT enum（6 值：人物/术语/称谓/敬称/口癖/固定表达，繁簡以現有常數為準），prompt 與 store 共用同一來源。
- `validate_term_claim` 對 type 強制校驗：不在白名單 → reject（或歸一化到「术语」，取實作中改動最小者，在 design 決策中記錄選擇）。
- prompt 中 8 值清單改為引用同一 enum，刪除代碼外的第二份清單。

### R2 · 抽取端結構性拒收（extractor 層）
- 新增結構閘門，位於 `extractor.py` 入庫前過濾：
  - 整句拒收：source 含句末標點終止（。！？…!?）或長度超過 `_MAX_TERM_LEN=64` 同級閾值 → reject。
  - 符合 glossary store 既有的 SSOT 鍵例外先例（`store.py:296-307` `_MAX_TERM_LEN`），不違反 LLM-OUTPUT-PRESERVATION 原則。
- 具體閾值與判定規則在 design.md 定案；不得靜默截斷，只能整條拒收。

### R3 · reviewer 方向反轉
- `prompts.py:965` 改為「拿不准就 noise」（漏收成本 < 污染 SSOT）。
- `cli.py:2796-2801` 漏審條目預設由 keep 改為 noise（與 R3 同方向），人工白名單（keep=1）仍無條件 keep。

### R4 · glossary 抽取端停用 NLP 注入（v2，用戶裁示）
- `GLOSSARY_EXTRACTOR_USER` 模板移除 `$nlp_annotations` 佔位；`extractor.extract`/`extract_and_store` render 呼叫改傳 `nlp_annotations=""`。NLP 高頻名詞是 over-extraction 誘餌，用戶改以手動 review tokenizer 處理日文抽取。
- `render_nlp_annotations` 函數保留（translator/orchestrator 仍用於翻譯輔助）；其標頭還原為原始「高频名词（源文）」。
- 不動 translator 的 NLP 注入（`prompts.py:129`）。

## Out of Scope

- 不清洗已污染的 glossary.db 歷史資料（另立任務）。
- 不做頻率統計閘門、POS 過濾等更重的 NLP 依賴。
- 不動 orchestrator 的雙重抽取節奏（每批+每章）；若閘門前移後量仍超標再議。

## Acceptance Criteria

可觀測驗收：

1. [ ] `uv run pytest tests/ -k "glossary or extractor or reviewer"` 全綠；type 白名單、結構拒收、漏審預設各有新測試覆蓋（reject case 至少各 1）。
2. [ ] `uv run ruff check trans_novel/` 通過。
3. [ ] 重跑同一本書 dry-run：
   ```
   env API_KEY=xxx uv run trans-novel glossary-review *All.epub
   ```
   預期 total ≤ ~900（原 1806）、keep ≤ ~600（原 1611）；報告中不應出現白名單外 type 字串（腳本斷言：report reviews 全部 type ∈ enum）。
4. [ ] 整句樣本回歸：構造含「うわーっ、これって結構疲れるんだねえ」式整句的 fixture，斷言被結構閘門拒收。
5. [ ] spec 更新：`.trellis/spec/backend/` 補記 type enum SSOT 與結構閘門契約。

## Notes

- 輕量級任務，PRD-only；design 決策點（R1 歸一化 vs reject、R2 閾值、R4 移除 vs 標註）在實作時按「改動最小」原則就地定案並記錄於 commit message 草稿即可，不強制 design.md。

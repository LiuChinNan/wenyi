# LLM prompt redundancy audit 000-050

## Goal

砍 `merged/llm_pairs_*` 內眼可見 block 級冗餘 input/output token, 保翻譯質量不掉。首批聚焦 id 000~050, translator/reviewer/polisher 全審。

## Confirmed facts

- Prompt SSOT: `trans_novel/agents/prompts.py` (1236行); log 鏈 `llm/base.py:complete()` → `runstore.py:556` → `scrips/merge_llm_pairs.py` → `state/<book>/merged/llm_pairs_NNN.jsonl`。[KNOWN, HIGH]
- 000~002 六 calls 全 Analyzer; translator 樣本位於 049:6-7, 050:1-2; reviewer/polisher 在 000~050 內零樣本 (patterns 搜尋無命中)。[COMPUTED from tre-1/tre-2, HIGH]
- 共享重複塊 (Analyzer 樣本內零 variance): 長 persona 首句、全 `第一性原則、對抗性審查、思維鍊推理` triplet、26-type whitelist + TERM 兜底、`ja->zh` target 硬規則、bilingual prose policy、全書 baseline。[KNOWN from exp-1/tre-1, HIGH]
- `_TERM_TYPE_GUIDE` 正文寫「27類型」實列 26 類, 差 1 (prompts.py:481 vs 477)。[KNOWN, HIGH]

## Requirements

- R1 block/stance 級精簡 patch, 非逐詞刪; 每砍一 block 給 diff + stance (刪/合併/下沉)。
- R2 只動單次調用內 dummy/無用 output schema; 跨調用重複 system 塊另列為「跨調用去重」不計入 R2。
- R3 取證先行 3-5 樣本定模式, 再擴到 000~050; 每主張掛 `file:line` 或 char-offset, 無實例=未驗證假設不參與決策。
- R4 translator → reviewer → polisher 逐 type 單發 audit, 一次一 lane。
- R5 研究輸出按 type 分文件聚合 (`research/<stage>-block-map.md`), 必要時建子目錄。

## Constraints (紅線, 不可動)

- C1 翻譯對齊/等長契約: `TRANSLATOR_SYSTEM:105-106` + `TRANSLATOR_USER:150` + reviewer `reviewed_segments/complete` 回執, 不動。
- C2 LLM 輸出保護: 除 glossary SSOT 鍵外不得因長度丟 LLM 資料。
- C3 空想 error 不參與決策: 無實測/無語料實例的風險論述標 `[GUESS]` 不採納。

## Acceptance Criteria

- [ ] `research/translator-block-map.md`, `reviewer-block-map.md`, `polisher-block-map.md` 三份存在, 每份含 block 清單 + 冗餘候選 (stance 級) + 证据錨點。
- [ ] 精簡 patch 以 block diff 呈現 (before/after), 對齊契約相關塊零改動。
- [ ] `design.md` + `implement.md` 存在且通過 review, `implement.jsonl`/`check.jsonl` 各 ≥1 真實條目。
- [ ] 無自動化 bulk parse 污染語料判斷 (手讀抽樣, grep 僅定位)。

## Out of scope

- glossary SSOT 鍵改動; 管線行為重構。
- Word 級逐詞壓縮 (本次只做 block 級)。

## Open questions

- 已決策 (2026-09-04): 選 A — 擴到 051+ 撈 reviewer/polisher 實例, 補 lanes 後重估 R/P, 再定 patch。
- R5 擴充: 研究輸出新增 `research/reviewer-polisher-supplement.md` (051+ 實例錨點 + 與 000-050 結論的差異)。

# Prompt trim patch — DRAFT (in_progress, 決策 A 已執行完)

> 狀態: 草案, 未改任何代碼。決策 A 執行結果: 051~192 僅 translator/glossary/title, reviewer/polisher 零 captures
> (`research/reviewer-polisher-supplement.md`)。R/P 結論維持 SSOT 模板級, 無語料實例不給刪減。
> 證據源: `research/prompt-block-map.md` (analyzer) + `translator/reviewer/polisher-block-map.md` + supplement。
> 標記: `[KNOWN]` 有實例 / `[GUESS]` 待驗證不參與決策。

## Block diff 候選 (stance 級, 非逐詞)

### T1 死定義清理 `[KNOWN, HIGH]` — 維護債, 省 token ≈ 0
- Before: `prompts.py:61-77` 定義 `JA_PRAGMATIC` 全文; `render() 1152-1153` 強制 `ja_pragmatic=""`。
- After: 刪除 61-77 定義, 或註記 `LEGACY: render 強制空, 待啟用` (按最小修改原則推薦後者)。
- Stance: 清理。風險極低, 純死碼。

### T2 計數修正 `[KNOWN, HIGH]` — 正確性, 省 token ≈ 0
- Before: `_TERM_TYPE_GUIDE` 正文「27類型」(`prompts.py:481`), 實列 26 類。
- After: 改為「26類型」(與註釋 477 一致)。
- Stance: 修文。單 token 級, 避免模型被錯誤計數誤導。

### T3 跨調用重複 system 前綴 `[KNOWN per-call static, saving UNVERIFIED]` — 待 goudi 收斂, 本次不動
- Before: persona 首句 + `第一性原則、對抗性審查、思維鍊推理` + PUNCT 27-35 + PRAGMATIC 38-58, 每 translator call 全量 (`translator.py:82-91`, `prompts.py:102-126`)。
- After (選項): (a) 壓成一句 role 宣告; (b) 維持。
- Stance: 待決策。省量明顯但需驗證質量影響, `goudi` 最小可行先行 translator A/B test。`[GUESS]` 不列入本次 patch。

### A1 全書 baseline 每章全量貼 `[KNOWN, HIGH]` — INPUT 側, 允許截斷策略
- Before: genre/rating/voice/narration/pacing/register/dialogue/rhetoric + 角色表, 每章 extraction 全量輸入 (001:1-2, 002:1-3)。
- After (選項): 截斷/引用化 (只貼本章相關角色 + 風格 delta), 非刪除。
- Stance: 策略級, 需質量回歸, 不列入本次無驗證 patch。

### A2 疑似無下游字段 `[GUESS]` — 不動, 待全仓 grep
- `style_guide` (000:1 要求, 001/002 無同名字段)、`type_secondary` (002:1 alias 丟棄)、`style_note` + 六絕對鍵投票 payload 本窗不可見。
- Stance: 全部標未驗證, 不刪。需 code grep 消費點後才可判 dummy。

### R/P 結論 `[KNOWN, HIGH]` — 無 patch
- Reviewer schemas 全字段被消費 (`reviewer.py:110-129`, `review_loop.py:530-632/941-983`, `review_fixer.py:294-347`); polisher `polished/i/text` 全校驗 (`polisher.py:405-514`)。
- 000-050 內零 reviewer/polisher 樣本, 無語料實例支撐任何刪減。
- Stance: 維持。若選 A (擴 051+), 重開對應 lane。

## DO-NOT-TOUCH (C1/C2)
- `TRANSLATOR_SYSTEM:105-106` + `TRANSLATOR_USER:150` 等長契約 + runtime 校驗 (`translator.py:119-124`)。
- Reviewer `reviewed_segments/complete` 順序回執 (`reviewer.py:112-122`); agent/arbiter/fixer verdict schema。
- Polisher `0..n-1` index/topology + style-guide 遵從。
- LLM 輸出保護: 不因長度丟輸出字段 (glossary SSOT 鍵除外)。

## vLLM 實證 (2026-09-04, `.scratch/prompt-audit-poc/poc_vllm_verify.py`)

- 設計: OLD=TRUE `merged/001:1` 原文 (26) vs NEW=單 token 換 27 (現模板寫法); `Qwen3.5-27B`, temp 0.3,
  `reasoning_effort low`, max_tokens 32000 (low 缺省會 thinking 燒盡 content=None; 12000 不夠, 兩 call 皆 length 截斷)。
- 結果 V.0-V.6 全 PASS: 兩 call 皆合法 JSON, 頂層 9 keys 完全一致 — T2 不破壞輸出形狀 `[KNOWN, HIGH]`。
- 對抗性保留: 內容級等價未證立 — logged 真值 (4 chars/5 terms) vs fresh-OLD (5/19) vs fresh-NEW (3/2);
  chars 交集皆 0, terms 交集 3 vs 2, 方差淹沒訊號 (n=1, temp 0.3/0.5 系統差異)。要內容級結論需 n≥3 重跑, 本次不宣稱。
- T1 無需 vLLM: render 強制空, 新舊 runtime prompt 字節一致, TRUE log 已證缺席。

## 落地建議 (A 已執行完)
- A done: 051~192 無 reviewer/polisher captures, R/P 維持 SSOT 模板級。
- B: T1 + T2 進 implement (T2 方向正確: 對齊 TRUE 線上文本 26; 形狀安全已證, 內容級方差與 patch 無關 —
  方差來自 thinking 採樣, 非一 token 差異)。

# Honorific 敬稱處理鏈路勘查（research）

> 任務：08-10-honorific-keepstyle-fix
> 勘查日期：2026-08-10
> 狀態：證據已核實（讀取 code + 實際 state 資料測量）

## 結論摘要

`honorific.strategy: keep_style` 已正確注入翻譯與修訂兩環，但：
1. **keep_style 規則文字過弱**（langprofile.py:33-36）：只舉「先輩→前辈、ちゃん→小X」，其中「ちゃん→小X」本身就是壓平範例；無「不得省略さん/ちゃん」明確禁令。
2. **覆蓋率僅 2/5**：`$lang_guidance` 占位只在 TRANSLATOR_SYSTEM（prompts.py:45）與 REVIEW_FIXER_SYSTEM（prompts.py:220）。REVIEWER_SYSTEM / REVIEW_AGENT_SYSTEM / REVIEW_ARBITER_SYSTEM / POLISHER 系列均無占位。
3. **glossary 凍結壓平**：extractor prompt 規定 target =「本批译文中**实际采用**的译文」（prompts.py:401），glossary 一旦記了 `柊木さん→柊木`，`term_guidance` 逼全書沿用 → 壓平凍結擴散。本任務**不清理**（follow-up）。

## 證據檔案位置

| 檔案 | 角色 |
|---|---|
| `trans_novel/agents/langprofile.py:30-39` | `honorific_rule(strategy)` 唯一文字映射 |
| `trans_novel/agents/langprofile.py:42-51` | `translate_guidance(src, honorific_strategy)` 僅 `src=="ja"` 才含敬稱段 |
| `trans_novel/agents/prompts.py:45` | TRANSLATOR_SYSTEM `$lang_guidance` 占位 |
| `trans_novel/agents/prompts.py:220` | REVIEW_FIXER_SYSTEM `$lang_guidance` 占位 |
| `trans_novel/agents/prompts.py:517-524` | `render()` 預設 `kwargs.setdefault("lang_guidance", translate_guidance(src))` |
| `trans_novel/agents/reviewer.py:62` | REVIEWER_SYSTEM render（無 lang_guidance） |
| `trans_novel/agents/review_loop.py:361, 793` | REVIEW_AGENT_SYSTEM render（無 lang_guidance） |
| `trans_novel/agents/polisher.py:57` | POLISHER_SYSTEM render（無 lang_guidance） |
| `trans_novel/assemble/translator.py:38` | 翻譯注入（有） |
| `trans_novel/agents/review_fixer.py:215-218` | 修訂注入（有） |
| `trans_novel/config.py:171, 223` | `honorific_strategy` 預設 keep_style 與解析 |
| `trans_novel/agents/reviewer.py:346` (orchestrator) | Reviewer 由 config 建立 |

## 覆蓋率缺口（本任務修復點）

render() 的 setdefault 用預設 keep_style —— 若呼叫點不顯式傳 `honorific_strategy`，normalize/drop 策略會失效。因此呼叫點須傳 `lang_guidance=langprofile.translate_guidance(src, self.config.honorific_strategy)`。

涉及呼叫點（需加 lang_guidance 顯式傳遞）：
- `trans_novel/agents/reviewer.py:62`（REVIEWER_SYSTEM）
- `trans_novel/agents/review_loop.py:361, 793`（REVIEW_AGENT_SYSTEM + 仲裁）
- `trans_novel/agents/polisher.py:57`（POLISHER_SYSTEM 等）

## 測量基準（驗收對照）

書：`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下/`
- 源文含敬稱後綴（さん/ちゃん/くん/先輩/先生/様/女史）segment 數：**908**
- 譯文保留敬稱痕跡（小姐/君/同学/前辈/老师/女士等）：**485（53%）**
- 純敬稱稱呼被壓平樣本：`柊木さん→柊木`、`静音さん→静音`、`莉々子ちゃん→莉々子`（glossary 凍結）

## 已剔除的假說

- ~~config.yaml source 錯誤~~：config.yaml 是 global 且當前屬另一本書（zh→zh_TW）；本任務書運行時 `source_lang=ja`（manifest + events.jsonl 證實），keep_style 有注入。非本任務範圍。
- ~~審校意見刪敬稱~~：6 次 review round001 的 issues 中未見明確「刪敬稱」意見；壓平主因是 extractor 快照凍結 + prompt 過弱。

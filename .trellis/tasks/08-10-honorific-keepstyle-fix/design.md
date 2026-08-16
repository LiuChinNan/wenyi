# Design — honorific keep_style 敬稱壓平修復

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （research/honorific-chain.md、HANDOFF_0810_1928.md、HANDOFF_0811_0133.md）為準；
> 待本 task 進入實作時依契約補齊決策軌跡。

## 為什麼（Why）

`honorific.strategy: keep_style` 是全域翻譯策略，語義為「保留敬稱所含的人物關係與語氣」。但實際輸出敬稱保留率僅 53%，且壓平被 glossary 凍結擴散。根因分層（見 research/honorific-chain.md）：

1. **規則文字過弱** — `honorific_rule("keep_style")` 只有兩個含糊範例，無禁止壓平的明確契約。
2. **策略覆蓋率僅 2/5** — 敬稱指引只注入翻譯 + 修訂，審校/仲裁/潤色 3 類 agent 完全看不到，以「已壓平現況」為基準運作，無法糾正壓平、甚至鞏固壓平。

## 要改什麼（What）

最小修復：**強化規則文字 + 把 `$lang_guidance` 占位補進缺漏的 3 類 system prompt + 呼叫點顯式傳 config 策略**。

### 1. 強化 keep_style 規則文字（langprofile.py:33-36）

現況：
```python
"keep_style": (
    "体现敬称所含的人物关系与语气（如 先輩→前辈、ちゃん→小X）；"
    "根据具体人物关系确定"君"等称呼的译法，确定后同一关系全书沿用。"
),
```
問題：`ちゃん→小X` 本身就是壓平範例；無さん/くん/ちゃん/先生/先輩/様/女史 的逐類對應；無「禁止省略」。

改為明確契約（草案，implement 時可再微調措辭，但語義必須包含）：
```python
"keep_style": (
    "源文有敬称时译文必须保留对应敬称，禁止压平为平称："
    "さん→小姐/女士（依人物关系）、くん→君/同学、ちゃん→小X 或保留爱称、"
    "先生→老师/先生、先輩→前辈、様→大人/女士、女史→女士；"
    "同一人物同一关系全书统一，但不同关系（亲昵/正式）可保留差异。"
),
```

### 2. 補 `$lang_guidance` 占位（prompts.py）

缺占位的 system prompt（全部補上，置於與 REVIEW_FIXER_SYSTEM 一致的「源语言相关要点」位置）：
- REVIEWER_SYSTEM（:74）
- REVIEW_AGENT_SYSTEM（:122）
- REVIEW_ARBITER_SYSTEM（:176）
- POLISHER_SYSTEM（:262）
- POLISHER_EXPAND_SYSTEM（:282）
- POLISHER_DRILL_SYSTEM（:315）

`render()` 已有 `kwargs.setdefault("lang_guidance", translate_guidance(src))`（prompts.py:523），模板有占位即自動填值。

### 3. 呼叫點顯式傳 config 策略

`render()` 的 setdefault 用**預設 keep_style**，不讀 config —— normalize/drop 用戶會拿到錯誤指引。呼叫點須顯式傳 `lang_guidance=langprofile.translate_guidance(src, self.config.honorific_strategy)`：
- `agents/reviewer.py:62`（REVIEWER_SYSTEM）
- `agents/review_loop.py:361, 793`（REVIEW_AGENT_SYSTEM / 仲裁）
- `agents/polisher.py:57`（POLISHER 系列）

（review_loop.py 已持 `self.config`；reviewer.py / polisher.py 由 orchestrator 以 config 建立，`src` 已有 —— 實作時確認 config 存取路徑。）

### 不做（Out of scope）

- 不動 glossary.db schema、不清理既有壓平凍結條目、不遷移 state
- 不改 extractor「快照實際譯文」行為
- 不改 normalize / drop 文字（回歸檢查）
- 不改 config.yaml（屬另一本書）

## 資料流

```
config.honorific_strategy
  └─ langprofile.translate_guidance(src, strategy)
       └─ prompts.render(...) → $lang_guidance
            ├─ TRANSLATOR_SYSTEM      ✅（已有）
            ├─ REVIEW_FIXER_SYSTEM    ✅（已有）
            ├─ REVIEWER_SYSTEM        ➕ 本任務
            ├─ REVIEW_AGENT_SYSTEM    ➕ 本任務
            ├─ REVIEW_ARBITER_SYSTEM  ➕ 本任務
            ├─ POLISHER_*_SYSTEM      ➕ 本任務
```

## 風險與回滾

- **風險**：審校 prompt 變長可能增加 token 或誤報。緩解：占位僅一行「源语言相关要点」段，與 fixer 既有結構一致。
- **回滾**：全部變更集中在 langprofile.py + prompts.py + 3 個 agent 檔，單一 revert 即可。

## 驗收（可觀測）

見 prd.md Acceptance Criteria；驗證路徑：
1. 單元/直接驗證：`python3 -c` 呼叫 `honorific_rule("keep_style")` 檢查文字；render REVIEWER_SYSTEM 檢查 `$lang_guidance` 展開。
2. 行為驗證：對樣本章（ch2 或 ch3）跑 `trans_novel review --chapter N`，量測敬稱保留率 ≥90%（現 53%）。
3. 回歸：render 檢查 normalize/drop 文字不變。

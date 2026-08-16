# Implement — honorific keep_style 敬稱壓平修復

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （research/honorific-chain.md、HANDOFF_0810_1928.md、HANDOFF_0811_0133.md）為準；
> 待本 task 進入實作時依契約補齊決策軌跡。

> 執行前必讀：`research/honorific-chain.md`（證據鏈）、`design.md`（設計）。

## 前置

- [ ] 確認 active task：`python3 ./.trellis/scripts/task.py current`
- [ ] 確認可讀到：`trans_novel/agents/langprofile.py`、`trans_novel/agents/prompts.py`、`trans_novel/agents/reviewer.py`、`trans_novel/agents/review_loop.py`、`trans_novel/agents/polisher.py`

## 實作步驟（依序）

### Step 1：強化 keep_style 文字 — `trans_novel/agents/langprofile.py:33-36`

改 `honorific_rule("keep_style")` 文字，語義必須包含：
- 源文有敬稱 → 譯文必須保留對應敬稱，禁止壓平為平稱
- 逐類對應：さん/くん/ちゃん/先生/先輩/様/女史
- 同一人物同一關係全書統一；不同關係可保留差異

注意：`normalize` / `drop` 文字**不得改動**。

### Step 2：補 `$lang_guidance` 占位 — `trans_novel/agents/prompts.py`

以下 system prompt 模板加「源语言相关要点：`$lang_guidance`」（可參考 REVIEW_FIXER_SYSTEM :219-220 的寫法，但須貼合各 prompt 的編號/語境）：
1. REVIEWER_SYSTEM（:74）— 建議加在問題類型清單前/後，作為審校基準之一
2. REVIEW_AGENT_SYSTEM（:122）— 加在核驗基準段
3. REVIEW_ARBITER_SYSTEM（:176）— 加在仲裁基準段
4. POLISHER_SYSTEM（:262）
5. POLISHER_EXPAND_SYSTEM（:282）
6. POLISHER_DRILL_SYSTEM（:315）

確保模板含 `$lang_guidance` 字樣（string.Template 展開）。

### Step 3：呼叫點顯式傳 config 策略

每個 render 呼叫加 `lang_guidance=langprofile.translate_guidance(<src>, self.config.honorific_strategy)`：
- `trans_novel/agents/reviewer.py:62` — `prompts.render("reviewer_system", ...)`
- `trans_novel/agents/review_loop.py:361, 793` — review_agent_system / arbiter 對應 render
- `trans_novel/agents/polisher.py:57` — `prompts.render(system_name, ...)`

實作注意：
- review_loop.py 已持 `self.config`（:85-90, 288-292, 692-696）
- reviewer.py / polisher.py 由 orchestrator 以 config 建立；若無 `self.config`，補構造函數存 config（最小改動）
- `src` 用現有 `self.src` 或 `self.config.source_lang`，與既有 render 一致
- 確認 `langprofile` 已 import（review_loop.py 需確認；無則加 import）

### Step 4：驗證

直接驗證（快）：
```bash
python3 -c "
from trans_novel.agents import langprofile, prompts
print(langprofile.honorific_rule('keep_style'))
s = prompts.render('reviewer_system', src='ja', tgt='zh')
assert '敬称' in s, 'REVIEWER_SYSTEM 未注入敬稱指引'
assert '\$lang_guidance' not in s, '模板占位未展開'
for name in ('reviewer_system','review_agent_system','review_arbiter_system',
             'polisher_system','polisher_expand_system','polisher_drill_system'):
    s = prompts.render(name, src='ja', tgt='zh')
    assert '敬称' in s, f'{name} 未注入'
print('OK: 全部 system prompt 已注入敬稱指引')
"
```

行為驗證（慢，需 LLM；僅驗收階段跑一次）：
```bash
# 對樣本章重跑審校（不修改正式正文，只產生建議）
python3 -m trans_novel review "〈本書 epub 路徑〉" --chapter 2
# 之後量測該章審校後 shadow 譯文的敬稱保留率（對照 research 中的 53% 基準）
```

單元測試：若 repo 有對應 test 檔（tests/），跑相關測試確認無回歸：
```bash
python3 -m pytest tests/ -k "langprofile or prompts or reviewer or polisher" -q
```

### Step 5：lint / type-check

```bash
ruff check trans_novel/agents/langprofile.py trans_novel/agents/prompts.py trans_novel/agents/reviewer.py trans_novel/agents/review_loop.py trans_novel/agents/polisher.py
python3 -m mypy trans_novel/agents/ 2>/dev/null || true
```

## 驗收標準（對照 prd.md）

- [ ] `honorific_rule("keep_style")` 含禁止壓平契約 + 逐類對應
- [ ] 6 個缺漏 system prompt 全部含展開後的敬稱指引
- [ ] normalize/drop 文字未變
- [ ] 樣本章重跑審校後敬稱保留率 ≥ 90%（現 53%）
- [ ] lint 乾淨

## 回滾

變更集中在 5 個檔案；`git checkout -- <檔案>` 即可整體回滾（先保存現況/確認 dirty 範圍）。

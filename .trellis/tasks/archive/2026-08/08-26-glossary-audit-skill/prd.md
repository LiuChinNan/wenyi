# glossary-audit 審計技能（純 Python 檢測 + 冪等修復）

## Goal

把 2026-08-26 本書人工複審流程固化為可重用 OpenCode 技能：偵測 glossary SSOT 與譯文的術語級污染，產出報告與冪等修復腳本。全程不調用 LLM（本地弱模型/線上審核環境均適用）。

## Requirements

- 技能位於 `.opencode/skills/glossary-audit/`：`SKILL.md` + `scripts/glossary_audit.py` + `rules.json`
- `rules.json` 為規則資料（per-target-lang）：禁用字符集、字形轉換器名、形狀正則、長度上限；換書換語向只改配置
- 五項檢測：
  1. **source 詞形契約**：句讀標點（。……！？）、長度上限 → 句子誤當術語
  2. **target 形狀契約**：括號註釋、句末標點、長度上限（沿用 store `_MAX_TERM_LEN=64` 口徑）
  3. **target 字形純度**：含源語文字系統殘留（kana/々）或簡繁混雜（zhconv 對照）
  4. **表 vs 譯文比對**：source 命中原文但 target 未命中譯文 → 違例候選
  5. **退化段偵測**：譯文連續重複模式（模型輸出崩壞）
- 輸入：書籍 state 目錄（自動定位 glossary.db、reviews/rounds/*/initial）
- 輸出：markdown 報告 + `repair.py`（冪等 SQL 更新腳本，可 dry-run）
- SKILL.md 明確禁止直接 sqlite UPDATE；修復必須走生成的腳本並經人工批准

## 不做什麼

- 不改 `trans_novel/` pipeline 代碼（屬子任務 write-gate）
- 不調用任何 LLM
- 不做自動修復——只產腳本，人批准後執行

## Acceptance Criteria

- [ ] 對本書實跑：五項檢測全出報告，且涵蓋 manual-term-review-20260826.md 已知全部發現（8 條 SSOT + 195 段与野 + 67 段簡體 + 16 段退化）
- [ ] 生成的 repair.py 以 --dry-run / --apply 兩段式執行，重跑 apply 無副作用（冪等）
- [ ] 8 條 SSOT 錯誤修正後重跑審計：SSOT 形狀/純度檢測零違例
- [ ] 誤報率抽查：詞形/純度檢測人工複核 20 條，誤報 ≤2 條（stop rule：>20% 則收窄規則）

## 驗證指令

```bash
uv run python .opencode/skills/glossary-audit/scripts/glossary_audit.py "<state目錄>" --report out.md
sqlite3 "<book>/glossary.db" "select source,target from glossary where source in ('与野','莉々子','柊木静音','柊木さん','おっぱい','チ×ポ','波多江','セックス')"
```

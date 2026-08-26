---
name: glossary-audit
description: 純 Python（零 LLM）偵測 glossary SSOT 與譯文的術語級污染（字形純度/形狀契約/簡繁混雜/退化段），產出報告與冪等修復腳本。適用於譯文定稿後的術語審計、R-18 小說/日譯繁體中文專案的 glossary 品質把關。
---

# glossary-audit 技能

純 Python 實作，**零 LLM 呼叫**。對書籍 `state/` 目錄掃描 `glossary.db` 與
`reviews/<run>/rounds/*/initial/*.json`，執行五項術語級污染檢測，產出
markdown 報告與**冪等** `repair.py` 修復腳本。

## 檔案結構

```
.opencode/skills/glossary-audit/
├── SKILL.md
├── rules.json                      # 規則資料（per target-lang），換書換語向只改這裡
├── replacements.example.json       # 已知 SSOT 修正替換表範例（來自人工複審）
├── known-issues.example.json       # 已知 SSOT 錯誤清單（報告核對覆蓋用）
└── scripts/
    └── glossary_audit.py           # 主程式
```

## 五項檢測

1. **source 詞形契約** — glossary.source 含句讀標點 / 過長（句子誤當術語）。
2. **target 形狀契約** — glossary.target 含括號註釋 / 句讀標點 / 過長（沿用 store `_MAX_TERM_LEN=64` 口徑）。
3. **target 字形純度** — glossary.target 或譯文含源語殘留（假名/々，`source_script_regex`）或簡繁混雜（`zhconv` 對照 `zh-hant`）。純度檢測只檢查 CJK 漢字（排除 `""→「」` 等標點區域變體），並跳過 `variant_whitelist` 中的共用/變體字（台/臺、床/牀、着/著、里/裡…），避免把區域變體誤判為簡體。
4. **表 vs 譯文比對** — glossary.source 命中原文但 glossary.target 未命中譯文 → 違例候選（如 `与野` 應譯 `與野` 卻簡體殘留）。
5. **退化段偵測** — 譯文連續重複模式（`degen_regex`，模型輸出崩壞）。

## 規則資料（rules.json）

`rules.json` 是**資料不是程式碼**：per `target_lang` 配置禁用字符集、字形轉換器名、
形狀正則、長度上限。預設提供 `zh-TW`（源語 `ja`）。換書換語向只改此檔，不改程式。

## 譯文來源

掃描 `<state>/reviews/<run>/rounds/*/initial/*.json`，從 `request.messages[1]` 以正則
解析 `[n] 原文：…\n    译文：…` 對。無 reviews 時僅審 glossary 本身。段級去重鍵為
`(chapter, chunk_base + n)`，避免同段跨 run 重複計。

**掃描範圍策略**：
- 預設：僅掃**最新** review run（目錄名排序最大）的**最新** round（目錄名排序最大），對應單輪實際譯文量（如本書 ~3373 段），避免跨 run 疊加重複計。
- `--all-runs`：掃描全部 review run / 全部 round（歷史全量）。
- `--review-run <name>`：限定單一 review run 的全部 round。

## ⛔ 禁止事項（硬規則）

**絕對禁止直接對 glossary.db 執行 `sqlite UPDATE`。** 任何修復都必須：

1. 跑審計 → 讀報告
2. **人工**確認替換表（action / source / old_target / new_target 或 main_source / alias_sources）
3. 重跑工具生成 `repair.py`（內嵌 before/after 表）
4. `python repair.py`（預設 dry-run 預覽）→ 確認無誤
5. `python repair.py --apply`（實際寫入，**須主上批准**）

`repair.py` 冪等：重跑 `--apply` 無副作用——先校驗 db 當前 target == old_target 才
UPDATE；若已為 new_target 則跳過；若 old_target 不符（已被改）則 SKIP 報錯請人工介入。
`merge_alias` 動作：alias_sources 已 retired 則跳過；main 的 aliases 已含該 source 則跳過。
`set_aliases` 動作：把 source 的 aliases 設為指定陣列（集合相等則跳過，否則 UPDATE）；
不 retire 任何條目——若需 retire 短形式，請另加一筆 `merge_alias`。

## 替換表格式（--replacements）

JSON 陣列，每條目帶 `action` 欄位（預設 `update_target`）：

```json
[
  {"action": "update_target", "source": "与野莉々子", "old_target": "與野莉々子", "new_target": "與野莉莉子"},
  {"action": "merge_alias", "main_source": "与野莉々子", "alias_sources": ["与野", "莉々子"]},
  {"action": "set_aliases", "source": "柊木静音", "aliases": ["静音"]}
]
```

- **update_target**：db target == old_target 才 UPDATE → new_target；已為 new_target 則
  SKIP；old_target 不符則 SKIP+警告（人工介入）。
- **merge_alias**：把 `alias_sources` 各條目 `status='retired'`（已 retired 則跳過），
  並把這些 source **追加**進 `main_source` 的 `aliases` JSON 陣列（已含則跳過，冪等）。
  dry-run 會顯示將 retire 哪些條目、以及 main 條目 aliases 的最終值。
- **set_aliases**：把 `source` 的 `aliases` 直接設為指定陣列（集合相等、順序不拘則跳過，
  否則 UPDATE）；不 retire 任何條目。dry-run 顯示 `old aliases -> new aliases`。
  適用於需**移除**既有 alias（如 `merge_alias` 的 append-only 無法移除 `柊木さん` 這類
  不想要的 alias）的情境。若同時要 retire 短形式，請另加一筆 `merge_alias`。

## 用法

```bash
# 1) 跑審計 + 產報告 + 產 repair.py（替換表來自人工複審）+ 核對已知問題
uv run python .opencode/skills/glossary-audit/scripts/glossary_audit.py \
  "<state目錄>" \
  --report out.md \
  --repair repair.py \
  --replacements .opencode/skills/glossary-audit/replacements.example.json \
  --known-issues .opencode/skills/glossary-audit/known-issues.example.json

# 2) 預覽修復（dry-run，不寫入）
uv run python repair.py

# 3) 主上批准後實際寫入
uv run python repair.py --apply
```

### 參數

- `state_dir`（位置引數）：書籍 state 目錄（自動定位 `glossary.db`）。
- `--report <path>`：輸出 markdown 報告。
- `--repair <path>`：生成冪等 `repair.py`（**必須**搭配 `--replacements`）。
- `--replacements <json>`：替換表（見上「替換表格式」）。
- `--known-issues <json>`：已知 SSOT 錯誤清單（簡式 `[{source,old_target,new_target},...]`），用於報告「核對覆蓋」章節。
- `--target-lang`：rules.json 語向，預設 `zh-TW`。
- `--review-run <name>`：限定單一 review run 目錄（其全部 round）。
- `--all-runs`：掃描全部 review run / 全部 round（預設僅最新 run 的最新 round）。
- `--seed`：抽查隨機種子（預設 20260826）。

## 驗證（本技能自測）

```bash
uv run ruff check .opencode/skills/glossary-audit/
uv run python .opencode/skills/glossary-audit/scripts/glossary_audit.py \
  "<state目錄>" --report out.md --repair repair.py \
  --replacements .opencode/skills/glossary-audit/replacements.example.json \
  --known-issues .opencode/skills/glossary-audit/known-issues.example.json
# 確認：8 條已知 SSOT 錯誤全在「已知 SSOT 錯誤核對」章節標 ✅/⚠️
# 確認：repair.py dry-run 列出預計 UPDATE / merge_alias 動作，未執行 --apply
```

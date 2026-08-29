# 術語表品質閘門：審計技能 + SSOT 寫入防線

## 背景與證據

2026-08-26 全人類が全裸…書籍複審發現（證據：`state/<book>/reviews/manual-term-review-20260826.md`）：

- glossary SSOT 本身被污染：target 含簡體字（与野、静音）、日文疊字符（莉々子）、括號註釋（大胸（乳首））、整句誤當術語（はあはあ……莉々子……）
- 污染沿三條路徑放大：翻譯 prompt → 審校 prompt → ReviewFixer 強制執行，產生 195 段簡體人名、67 段簡體字、16 段輸出崩壞
- 弱本地模型（27B+NVFP4）審校無效；線上大模型對 R-18 內容可能被審核閹割
- 當次修復靠會話內 ad-hoc 分析 + 手工 SQL——不可重放、無軌跡

## 目標模型（第一性原理）

glossary 是 SSOT。攔截點必須在最上游（寫入時）；逃逸污染由可重複的離線審計迴圈兜底。所有驗證用確定性手段（regex/zhconv/比對），不依賴任何 LLM。

## 工程原則（模型無關）

1. **確定性優先**：腳本能查的不交給模型查
2. **寫入邊界驗證**：閘門在 `store.py` normalize，行為為「隔離待審」非靜默丟棄（符合 LLM 輸出保護原則的 glossary 例外）
3. **規則即資料**：檢測規則做成 per-target-lang 配置，換書/換語向改配置不改代碼

## 子任務地圖

| 子任務 | 交付物 | 可獨立驗收 |
|--------|--------|-----------|
| `08-26-glossary-audit-skill` | `.opencode/skills/glossary-audit/`（SKILL.md + rules 資料 + 純 Python 審計腳本），並實跑本書產出報告+冪等修復腳本，修復 8 條 SSOT 錯誤 | ✅ |
| `08-26-glossary-write-gate` | `store.py` 寫入正規化加閘（隔離待審）＋ extractor prompt 約束（輔助層）＋ `.trellis/spec/backend/` 更新 | ✅ |

依賴順序：audit-skill 先行（其規則集經本書實測後，write-gate 採用同一份規則資料，避免兩處漂移）。

## 跨子任務驗收

- [ ] 本書 8 條 SSOT 錯誤經修復腳本修正，重跑審計零違例
- [ ] 同一份 rules 資料同時被審計腳本與 store 閘門引用（單一事實來源）
- [ ] 全套檢測不調用任何 LLM

# Sub-Agent Reconciliation Guide

> **Purpose**: 子代理回傳的結果字串**不是**工作已完成的證據。改檔任務後必須先對帳工作樹，再談驗證。

---

## The Problem

**子代理（`trellis-implement`、`@fixer` 等）回傳空結果 ≠ 沒有做事。**

真實案例（r18-register-keep session，2026-08-11，handoff 0811_0133 §4）：

- `trellis-implement` 與 `@fixer` 子代理回傳**空的 `<task_result>`**。
- 但檢查工作樹後發現：**它們做的檔案編輯實際存在**（`git status` / `git diff` 可見）。
- 空結果是**回報工件（reporting artifact）**，不是「沒做事」的證據。

**反向案例（同 session）**：

- `trellis-implement` 第二次回傳空結果，這次驗證工作樹**確實零改動**——子代理真的什麼都沒做。
- **2026-08-31 案例（fix-1/fix-2，`@fixer`）**：兩個 fixer 在 Job Board 標記 `completed, reconciled`（**非空狀態**），但目標檔案（`config.yaml` / `docs/configuration.md` / `docs/usage.md` 等）**零改動**——grep 證實 `chapter_analysis_concurrency` 與 v0.4 命令名（prepare-nlp/glossary/canonical）皆不在盤面。orchestrator 依決策表「非空 | 零改動 → 結果字串不可信，以工作樹為準」，直接 inline 補齊全部編輯並 grep 驗證落盤。

⇒ **空結果是歧義的**：可能「改了但沒回報」，也可能「真的沒改」。**唯一可靠的對帳方式 = 檢查實際工作樹**，不能靠結果字串猜。

---

## Wrong Assumption

> 「子代理回傳空結果 → 什麼都沒做 → 重新做一遍 / 跳過驗證。」

後果：

1. **重做**：把已存在的編輯再寫一次 → 重複工作、可能覆蓋子代理的版本、產生無謂 diff。
2. **跳過驗證**：以為沒改動就不驗證 → 子代理實際改壞的檔案無人檢查 → 壞 code 進 commit。

---

## Correct Flow

**任何預期會編輯檔案的子代理任務結束後，先對帳，再驗證：**

```bash
# 1. 對帳：看工作樹實際狀態（不信任結果字串）
git status --porcelain          # 哪些檔案被動過
git diff --stat                 # 改動規模
git diff <target-file>          # 逐檔看實際內容

# 2. 針對目標檔案 grep/read 確認預期變更存在
grep -n "預期新增的符號" trans_novel/xxx.py

# 3. 只有對帳確認後，才進入驗證（lint / pytest / trellis-check）
```

**決策表**：

| 結果字串 | 工作樹實際狀態 | 正確行動 |
|---|---|---|
| 空 | 有改動 | 正常驗證（改動存在，只是沒回報） |
| 空 | 零改動 | 重新派發或 inline 實作 |
| 非空 | 有改動 | 正常驗證 |
| 非空 | 零改動 | 結果字串不可信，以工作樹為準 |

---

## Common Mistakes

- **把空結果當「沒做事」**：先 `git status` 再下結論。
- **把空結果當「有做事」**：空結果也可能真的零改動——同樣要 `git status` 確認。
- **在對帳前就重做或跳過驗證**：對帳是驗證的前置步驟，不是可選項。
- **信任子代理的自我報告（「已完成」「已修改」）**：以 `git diff` 的實際內容為準，報告只當線索。

---

## 核心原則

> **工作樹是真相，結果字串是噪音。** 子代理回報可能因平台/工具鏈問題而失真（空結果、截斷、虛報），但 `git status` / `git diff` 不會騙人。改檔任務的驗證鏈：**對帳工作樹 → 驗證行為 → 才可宣稱完成。**
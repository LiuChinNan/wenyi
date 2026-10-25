# State-Field Re-entry Thinking Guide

> **Purpose**: 每個「狀態欄位」都必須回答「重跑時它會不會被跳過」。這個 repo 已經
> 因為答不出這題，同一個缺陷出現三次（`polished` / `meta.status` / QA 輸入摘要）。

---

## The Problem

Pipeline 是**可續跑**的：使用者會中斷、會重跑同一條命令、會把工作拆成兩支腳本
（`pipe_p1.sh` 粗掃 → `pipe_p2.sh` 精工）。每次重跑都可能燒掉數百萬 token。

狀態欄位（`polished`、`meta.status`、digest 檔）是續跑的工作偵測來源。它們有兩種角色，
而**只有第一種常被實作**：

| 角色 | 問題 | 常見實作 |
|---|---|---|
| **偵測** | 「這段還要處理嗎？」 | ✅ 幾乎都有 |
| **重入** | 「已經處理完的，下次還會被再看一眼嗎？」 | ❌ 常常漏 |

漏掉重入的後果不是報錯，而是**靜默 no-op**：命令回報成功、0 次 LLM、產物沒有任何變化。

---

## 三種失敗形態（本 repo 實證）

### 1. 入口只取 pending → 已完成者永久失去入口

```python
targets = store.pending_chapters()      # status != "done" 才有工作
for ci in targets:
    self.translate_chapter(...)          # 章末潤色遍只活在這裡面
```
章一旦 `done`，`polished=False` 的段再也沒有人處理。
→ 修法：章迴圈後補一次「狀態驅動重入」掃描。

### 2. 狀態依賴的上游沒被更新 → 偵測永遠回「沒事」

```python
def _is_candidate(source, src):
    if src != "ja": return False        # src 停在 "auto" → 全書零候選
```
`apply_language()` 更新了 8 個 agent，漏了第 9 個。偵測函式本身沒錯，輸入是錯的。
→ 修法：把「所有持有 `.src` 的 agent」列成不變式，用**屬性掃描**測試守住，不硬列清單。

### 3. 空跑仍然蓋上「已完成」指紋 → 永久不再重試

```python
attributions = attribute_chapter(...)   # 這次回傳 []（上游壞掉）
ch.meta["dialog_fingerprint"] = fp      # 無條件蓋章
```
下次指紋相符 + 沒有任何 `auto`/`unresolved` 段 → 判定「無事可做」→ 永久 skip。
→ 修法：指紋的輸入必須**包含所有實際決定結果的變數**（含 agent 的 `src`），
這樣上游分岔時指紋必然失配。

---

## Checklist：新增/修改任何狀態欄位時

- [ ] 這個欄位**寫在哪**？`chapters/*.json` 還是獨立 stage 目錄？
- [ ] 誰**讀**它來決定跳過？把它當唯一 SSOT，不要在第二個地方重寫同一 predicate
      （本 repo 曾同時存在 3 份 `polished is False`）。
- [ ] **入口**是誰？入口本身是否只取 pending／only_chapter，導致已完成者沒有第二次機會？
- [ ] 若處理**失敗**（例外、回傳空、上游壞掉），還會蓋上「已完成」印記嗎？
- [ ] 指紋／digest 的輸入是否包含**所有**決定結果的變數（配置、prompt、agent 狀態、
      詞表、上游解析結果）？少一個就會出現「名義完成、實際空跑」。
- [ ] 跳過時**能不能回傳先前的產物**？（例：跳過 QA 就必須回傳上次 issues，否則等於
      「問題消失」的假陰性。）
- [ ] 失敗的記錄是否被排除在「可復用」之外？
- [ ] 這個欄位能寫進該檔案嗎？先確認該檔案的**只讀契約**（例：Review 不得修改
      `chapters/*.json`，QA 在 Review 內被呼叫 → QA 摘要不能落章檔）。

---

## 測試要求：必須有 RED

只加「綠燈」測試不算證據 —— 它可能本來就綠。做法：

1. 寫測試（斷言 `0 請求` / `polished 全 True` / 回傳同一份 issues）。
2. 把修正條件改成 `if False and ...`。
3. 確認測試 **FAIL**。
4. 還原，確認 PASS。

本 repo 已用此法驗證 9 支（見 `backend/polish-pipeline.md` §6、`backend/review-pipeline.md` §QA re-entry §6、
`tests/test_dialog_prefill.py::TestDialogSourceLanguagePropagation`）。

---

## 相關 spec

- `backend/polish-pipeline.md` — `polished` 段級旗標 + 潤色狀態重入
- `backend/review-pipeline.md` — QA re-entry 閘；以及「Review 刻意不跳過」的 Gotcha
- `backend/chapter-bible-reconcile.md` §15.8 — `action_fingerprint` / `dialog_fingerprint` 的輸入組成
- `backend/regional-injection.md` — `apply_language()` 必須覆蓋每一個 Agent 的不變式

---

**Core Principle**: 「跳過」必須能回答三個問題 —— 跳過**什麼**、憑**哪個** digest、
跳過後**交回什麼**。答不出任何一個，就會變成靜默空跑。

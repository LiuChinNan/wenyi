# Design — R-18 seed+regex 詞表抽取（固定 source→target SSOT）

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （HANDOFF_0810_1928.md、HANDOFF_0811_0133.md、test_nlp_real.py 基線）為準；待本
> task 進入實作時依契約補齊決策軌跡。

## Why

glossary 目前是「譯文衍生」的——extractor 只看譯者實際寫了什麼，軟化詞（肉棒→勃挺）被當成真譯法快照凍結（extractor.py:201-245）。本設計以**確定性機制**（seed 詞表 + regex + 詞頻門檻）直接建立 R-18 固定譯法 SSOT：source 錨定、模型無關、可驗證、可重現。NLP（HanLP POS/NER）只服務人名/實體增強，**不是** R-18 身體詞的可靠來源（spike 實測：NER 抽不到身體詞、ja NER 誤標）。

**三層抽象定位**：發現（NLP+regex）/ 確認（seed 固定值/人工）/ 套用（translate/polish/review 共用 glossary）——本任務 = **發現+確認層**。oracle 二輪 verdict：NLP 不得直接寫 glossary（模型猜測不能升格 SSOT），候選必須人工確認才可入庫；本任務的 seed 固定 target 就是「人工確認」的確定性形式。NLP 升格 gate：seed+regex recall <98% 才啟動 NLP 候選發現（未知詞捕手），不反過來當正確性依賴。

## What（可獨立驗證的交付）

1. **Seed 詞表**（`source_lang` 分 zh/ja）：canonical source → 固定 target 映射，人工確認值
2. **Regex 掃描器**：掃源文找 seed 詞出現位置/次數 + 詞頻門檻過濾
3. **ja 變體正規化**：片假/平假/遮蔽符號（チ×ポ/チンポ/ちんぽ）→ canonical source
4. **寫入 glossary.db**：命中且達門檻 → `GlossaryStore.upsert_term`（canonical source 為 PK，變體放 aliases）

## Not Doing

- ❌ 不從譯文學 target（不重複 extractor 陷阱）
- ❌ 不依賴 HanLP/POS/NER 做 R-18 偵測（模型無關是核心承諾）
- ❌ 不訓練/微調模型、不遷移既有 state
- ❌ 不做 LLM glossary refine（r18-register-keep 已交付）

## 資料流

```
[seed 詞表 zh/ja] ──> [regex 掃描源文] ──> [詞頻門檻] ──> [glossary.db upsert]
                        │
                        └── ja: 變體正規化（チ×ポ → チンポ canonical）
```

## 契約

### 1. Seed 詞表（新：`trans_novel/glossary/seed_r18.py` 或資料檔）

```python
# 結構：source_lang -> [(canonical_source, target, type, aliases), ...]
SEED_R18: dict[str, list[SeedTerm]] = {
    "zh": [
        SeedTerm(source="肉棒", target="肉棒", type=TYPE_TERM, aliases=[]),
        SeedTerm(source="乳峰", target="乳峰", type=TYPE_TERM, aliases=["乳峰"]),
        # 龜頭、陰唇、臀溝 ...
    ],
    "ja": [
        SeedTerm(source="クリトリス", target="阴蒂", aliases=["クリトリス"]),
        SeedTerm(source="チンポ", target="阴茎", aliases=["チ×ポ", "ちんぽ"]),
        SeedTerm(source="おっぱい", target="双乳", aliases=["おっぱい"]),
        # 乳首、陰茎 ...
    ],
}
```

- canonical source 存 glossary PK；aliases 只供比對不存 PK（避免 oracle 指出的 storage/matcher identity 分歧）
- 詞表以「源語言 + R-18 語域」條件式套用，非全域

### 2. Regex 掃描器（新：`trans_novel/glossary/seed_scanner.py`）

```python
def scan_source(source_text: str, lang: str, threshold: int = 2) -> list[Match]:
    # 對每個 seed term（含 aliases）做正規化比對
    # 回傳 [{term, canonical, count, positions}]
    # 詞頻 < threshold 的邊緣詞不進 glossary
```

- zh 直接比對；ja 先變體正規化（NFKC + 遮蔽符號 `×`/`＊` 展開）
- 詞頻門檻（建議 ≥2）防單次出現誤入

### 3. 寫入（`GlossaryStore.upsert_term` 沿用）

- 命中且達門檻 → `upsert_term`（canonical source → fixed target）
- 已有不同 target → 走既有 conflict 機制（人工裁決，不靜默覆寫）
- 沿用事務：`BEGIN IMMEDIATE` + commit/rollback（store.py:280-334）

### 4. 觸發點

- 選項 A：`prepare --nlp` 完成後自動跑（與 nlp JSON 並存）
- 選項 B：獨立子命令 `glossary seed`（明確、可控、可重跑）
- **建議 B**：獨立命令，避免與 r18-register-keep 的 `prepare --nlp` 耦合；之後可再加自動化

## 相容性 / 回滾

- seed 詞表新增為資料（可刪）；掃描器為新模組；`glossary seed` 為新子命令
- 寫入 glossary.db 沿用既有 upsert/conflict 機制，可被 `glossary resolve` 人工覆寫
- 不變更既有 extractor 快照行為

## 驗收（對應 prd Acceptance）

| 驗收 | 驗證 |
|---|---|
| zh seed 入庫 | 那些年跑 `glossary seed` → glossary.db 含 肉棒/乳峰/龜頭/陰唇/臀溝（source→target 固定） |
| ja seed + 變體 | 全裸書跑 `glossary seed` → クリトリス→阴蒂、チンポ→阴茎（チ×ポ/ちんぽ 命中同一 canonical） |
| review 糾正 | 對 ch2 跑 review → 軟化譯文被拉回固定譯法（terminology issue） |
| 詞頻門檻 | 僅出現 1 次的詞不入 glossary |
| 非 R-18 書 | 含蓄文風書不受影響（條件式套用） |
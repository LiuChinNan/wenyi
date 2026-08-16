# Implement — R-18 seed+regex 詞表抽取

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （HANDOFF_0810_1928.md、HANDOFF_0811_0133.md、test_nlp_real.py 基線）為準；待本
> task 進入實作時依契約補齊決策軌跡。

> 依 design.md 執行。每個階段有獨立驗收；完成後跑 lint + type-check。

## Phase 1：Seed 詞表資料

**檔案**：新增 `trans_novel/glossary/seed_r18.py`

1. `SeedTerm`（frozen dataclass：source/target/type/aliases）+ `SEED_R18: dict[str, list[SeedTerm]]`
2. zh 詞表：肉棒、乳峰、龜頭、陰唇、臀溝 等（source→target 固定，人工確認值）
3. ja 詞表：クリトリス→阴蒂、チンポ→阴茎（aliases チ×ポ/ちんぽ）、おっぱい→双乳、乳首→乳头、陰茎
4. `__all__` 宣告

**驗收**：`from trans_novel.glossary.seed_r18 import SEED_R18` → 兩語言詞表非空、canonical source 唯一。

## Phase 2：Regex 掃描器

**檔案**：新增 `trans_novel/glossary/seed_scanner.py`

1. `normalize_for_match(text, lang)`：ja 做 NFKC + 遮蔽符號（×/＊）展開；zh 直接
2. `scan_source(source_text, lang, threshold=2) -> list[ScanHit]`：對每個 seed term（canonical + aliases）正規化比對，回傳 `{term, canonical, count}`；count < threshold 過濾
3. 只回傳達門檻的命中（詞頻 ≥2）

**驗收**：單元測試——zh「肉棒」命中、ja「チ×ポ」命中 canonical チンポ、單次出現詞被 threshold 過濾。

## Phase 3：`glossary seed` 子命令

**檔案**：`trans_novel/cli.py` + `trans_novel/glossary/seed_scanner.py`

1. CLI `glossary seed [--input <book>] [--lang zh|ja] [--threshold N] [--yes]`：
   - `--input` 定位 state 目錄（`_runstore_for` 模式）；缺省用 cwd 書
   - 掃全部章節源文 → 聚合命中 → 顯示將寫入清單 → 確認（或 `--yes`）
   - `GlossaryStore.upsert_term` 寫入（沿用 conflict 機制）；印 inserted/conflict/unchanged
2. 事件 log `glossary_seed_completed`（terms、inserted、conflicts）

**驗收**：那些年 + 全裸書各跑一次 → glossary.db 更新、conflict 機制正常。

## Phase 4：全量檢查

1. `uv run ruff check trans_novel tests`
2. `uv run ruff format --check trans_novel tests`
3. `uv run pytest -q` 全綠
4. 端到端：那些年 `glossary seed` → glossary.db 含 R-18 詞；全裸書 `glossary seed` → クリトリス/チンポ 入庫且變體命中同一 canonical

## Review Gates

- Phase 1-2 完成 → 先驗 scanner 單元測試再進 Phase 3
- Phase 4 前每次修改跑 lint + pytest
- 最後由 trellis-check 對 spec 檢查

## Rollback

- 全部新增檔案可刪；`glossary seed` 寫入的詞條可 `glossary resolve` 人工覆寫或刪除
- 不變更既有 extractor 快照行為、不遷移 state

## 依存

- 建議在 r18-register-keep 驗收後實作（或並行：本任務只寫 glossary.db seed 詞條，無寫入衝突）
- 不依賴 HanLP/`prepare --nlp`（模型無關）
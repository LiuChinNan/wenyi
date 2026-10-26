# Design — review-apply 搶救通道（salvage）

## 1. 邊界

```
trans_novel/pipeline/review_salvage.py   （新檔，純讀 + 純轉換，零 LLM 零 IO 副作用）
    └─ 輸入：run_dir（書）、review_id、review_started_at
    └─ 輸出：SalvageCatalog{changes[], conflicts, invalid, dismissed_seen}

trans_novel/pipeline/review_apply.py     （唯一落盤入口，契約不變）
    ├─ _build_candidate  → 讀 salvage 目錄計 salvageable_count（僅 changes 空時）
    ├─ _list_candidates  → (viable, salvageable, excluded)
    ├─ run()             → 顯式性規則（--salvage / 選號 / --all）決定 presented 清單
    └─ _merge_results    → 搶救候選展開成 changes（review_result="salvaged"）+ 理由池

trans_novel/cli.py                       （--salvage 選項 + 搶救區顯示 + 成功文案）
```

`review_salvage.py` 不 import `review_apply`（避免循環），回傳純 dict/資料類；
`review_apply` 單向依賴它。架構邊界測試不受影響（同屬 pipeline 層）。

## 2. 資料來源與優先序

```python
def load_catalog(run_dir, review_id, started_at) -> SalvageCatalog:
    rounds_final = <review>/rounds/final/initial_issues.json   # ① 仲裁後聚合（優先）
    chunks       = <review>/chunks/*.json                      # ② 逐 chunk 原始
    dismissed    = <review>/rounds/final/dismissed_issues.json # ③ 剔除集（權威）
                 ∪ 各 chunk 的 dismissed
```

- ① 非空 → 只用 ①（已含仲裁結果，品質最高）。
- ① 缺/空 → 用 ②（`initial_issues` ∪ `issues`，依 `(chapter, index, detail)` 去重）。
- ③ 一律剔除，比對鍵：`candidate_id`（優先）或 `(chapter, index, detail)`。
  依據：`dismissed_issues.json` 是真書唯一存在的檔案層級（`chunks` 的 `dismissed`
  恆為 `[]`，實測 3 筆記錄），故以檔案為準、chunk 內為補。
- 全部缺檔 / JSON 壞 / 非 list → 回空 catalog（`salvageable_count == 0`）。

## 3. issue → change 轉換

```python
for issue in issues:
    ci, idx, sug = issue["chapter"], issue["index"], issue["suggestion"]
    # 型別守門（同 _select_changes 口徑）
    if not int(ci) or bool / not int(idx) or bool: invalid += 1; continue
    if not isinstance(sug, str) or not sug.strip(): invalid += 1; continue
    key = (ci, idx)
    prev = picked.get(key)
    if prev and prev["suggested_target"] != sug:
        conflicts += 1                      # 同位置不同建議：只留一個
        if issue["review_round"] < prev["review_round"]: continue
    picked[key] = {
        "chapter": ci, "index": idx,
        "base_target": None,                # 舊格式路徑 → _SnapshotChain 回推
        "suggested_target": sug,
        "review_result": "salvaged",
        "issue_keys": [candidate_id or f"salvage:{ci}:{idx}"],
        "review_started_at": started_at,    # 供快照鏈 cutoff（每源各自）
        "issue": {type, detail, suggestion} # 理由池來源（不落盤）
    }
```

- `index` = `enumerate(text_segments)` 位置（與 `changes[].index` 同契約；
  issues 由 `chunk_base` 在 `text_segments` 上產生）。越界/章不存在 → 交由
  `run()` 既有結構性 `ValueError`（fail-loud，非靜默）。
- `conflicts` 只計「同位置不同建議」，同建議重複不收。

## 4. 顯式性（R4）

`run()` 的呈現清單：

| 入口 | 一般來源 | 搶救來源（changes 空，salvageable>0） |
|---|---|---|
| 交互菜單（`select_reviews`） | 列 | **列**（尾標 `[搶救 N 條]`，選號即同意） |
| `--all` / API 無回呼 | 列 | 僅 `salvage=True` 時列；否則 excluded 理由附「加 --salvage 纳入」 |
| `--review-id` | 直通 | 需 `salvage=True`；否則 `ValueError` 明示可搶救數 |

`presented = viable + (salvageable if salvage else [])`（交互菜單時 `salvage` 視為
True 用於呈現，但 `--all` 不吃這個寬鬆）。實作以兩個布林區分：
`allow_salvage`（是否納入）與 `interactive`（菜單呈現）。

## 5. 與既有閘的關係（R5/R7）

- 逐段三態閘零改動：`current == suggested` → 冪等；`current == base_target` → 套用；
  其餘 stale。搶救行 `base_target=None` → 走 `_SnapshotChain(started_at=該源
  review 的 started_at)`——「該源審校後沒有 apply 碰過這段」即回推 base=現值 → 可套。
- `STATUS_DONE` 前置閘、鎖內複核、快照 before/after、`applied[]` 形狀全不變；
  唯一差異是 `applied[].review_result == "salvaged"`（可追溯）。
- `changes` 非空的來源**永不**搶救（不疊加，避免同源雙份建議）。

## 6. 理由池（四要素不缺）

`_merge_results` 對搶救候選：把每行的 `issue` 以 `issue_keys[0]`（candidate_id）
索引進該候選的 pool → 既有的 `reasons[]` join 邏輯直接生效
（`type/detail/suggestion`），CLI 顯示不新增格式。

## 7. 計數與文案

- `summary.salvaged_count` = **實際寫入**的搶救行數（applied 中 `review_result=="salvaged"`）。
- `summary.salvage_conflict_count` = 來源內同位置衝突數（catalog 合計）。
- CLI 成功文案追加：`，含抢救建议 N 条（未经 fix 阶段）`（僅 N>0）。
- 空集 ValueError 訊息沿用三態 + 若候選含搶救來源，附「（含抢救 N 条）」。

## 8. 風險與取捨

| 風險 | 處置 |
|---|---|
| 搶救建議未經 fix 階段（可能與其他段不協調） | 顯式 opt-in + 文案明示 + `review_result="salvaged"` 可追溯 |
| 同一段多條建議互斥 | 取最高 `review_round`，衝突計數（不做 LLM 合併） |
| 仲裁駁回的建議復活 | `dismissed` 一律剔除（candidate_id 優先鍵） |
| 位置語義分歧（空白源文段） | 沿用 `text_segments` 位置；越界 fail-loud 交既有閘 |
| 舊記錄無 `started_at` | `_SnapshotChain` 已保守 stale（既有行為） |
| chunk 檔案多（百級） | 只在 `changes` 空時掃；`_build_candidate` 每源一次，結果進 `ReviewCandidate` |

## 9. 驗收指令

```bash
uv run pytest tests/test_review_apply.py tests/test_review_salvage.py -q
uv run pytest tests/ -q          # 只許既有 2 個 test_glimmer_zhtw_smoke 環境失敗
uv run ruff check trans_novel/ tests/
# 真書（failed 記錄 101 條殘料）
STRATA_API_KEY=local uv run trans-novel review-apply \
  "[鵠] 全裸が合法のセックス大国に来たのに、日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話.epub" \
  --review-id review-20261025-155503-220690 --salvage --chapter 2
```

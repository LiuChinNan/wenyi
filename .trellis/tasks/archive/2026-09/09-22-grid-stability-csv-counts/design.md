# Design：行穩定 + CSV batch counts + 待審默認過濾

## 邊界與契約

- Count SSOT = `glossary_candidates.csv.grep_count`（export 已倒序）；occurrence endpoint
  不再是列表 count provider（僅行動區單詞用途保留）。
- 前端禁逐詞 grep fan-out（刪 `useGrepCounts`）；禁 CSV 解析/鍵規範化/grep 回退——全後端做。
- Wire：`grep_counts_available: boolean` + `grep_counts: Record<source, int>` 同現；
  `false` 配 `{}`；`true` 缺 key = unknown（`—`），`0` = 已知零。CSV-only key 不進 response。
- 不變量：network/count/dirty/selection 不可重排；只有用戶 filter/sort intent 或 row 失配可改 membership/order。
- 確認語義用 live `keep`（`unconfirmed = ok && keep=false`），不用 `verdict`；默認 `status=ok` + `confirmation=unconfirmed`。

## 後端（`speech_web.py` + 測試）

- `build_glossary_payload` 每次 list load 讀一次 CSV（`term` exact match live `source`），附 batch record + flag；CSV 缺失 → `false/{}`；不改 export/CSV 格式、不加排序參數。
- 後端測試：`tests/test_speech_web.py` 補有 CSV（值等 CSV）、無 CSV（`false/{}` + 前端 gray 路徑由前端測）、key 缺失（unknown 非零）、CSV-only key 不洩漏。

## 前端

```text
useGlossaryReview
  filters += confirmation: "unconfirmed" | "confirmed" | "all"  (default "unconfirmed"; status default "ok")
  loadList += request sequence guard；僅最新 filter request 寫 terms/revision/error；暴露 appliedListEpoch
  list payload += grepCounts: Record<string,number> | null (null = unavailable)

TermReviewWorkbench
  state += frozenSourceOrder: string[]
  userChangeFilter/Sort -> 新 epoch -> payload 到達用當前 sort/filter materialize 冻结一次
  refresh -> retained 保相對序，newly eligible 追加末尾；adopt 致選中行離開 -> 選舊序列下一 retained，滾到它
  count 到達：只填 cell 值，永不重排

TermToolPanel: 狀態 ok / 確認 待審 / 判定 all / 搜索 / 排序（grep_count 倒序默認）；unavailable 時 count 列 gray + tooltip `trans-novel glossary export <input>`（header 與 — cell 皆有）
EditableTermGrid: count 右對齊 tabular-nums；資料格只讀值。
```

## UML

### 序列圖：filter intent → 冻结一次

```mermaid
sequenceDiagram
    actor R as 審校者
    participant TP as TermToolPanel
    participant WB as Workbench
    participant HK as useGlossaryReview
    participant BE as 後端 list API

    R->>TP: 改 filter/sort（顯式意圖）
    TP->>WB: userChangeFilter/Sort → 新 viewEpoch
    WB->>HK: loadList(filter, epoch)
    HK->>BE: GET /api/v1/glossary（單批，含 CSV counts）
    BE-->>HK: terms + grep_counts + available + revision
    HK->>WB: 僅當 epoch 為最新才寫入
    WB->>WB: materialize frozenSourceOrder 一次
    Note over WB: 後續 refresh/count 只填值；<br/> retained 保序、新匹配追加末尾
```

### 序列圖：連點穩定性

```mermaid
sequenceDiagram
    actor R as 審校者
    participant EG as EditableTermGrid
    participant WB as Workbench
    R->>EG: 連點首個未確認行 ×10
    EG->>WB: selectSource(source) ×10
    Note over WB: 僅 selection 變；<br/>frozenSourceOrder 不動；<br/>無 occurrence GET（count 已隨 list 到）
```

## Trade-off

| 方案 | 結論 |
|---|---|
| 漸進 fan-out + 防抖排序 | 否決：延遲跳動仍在 + N 個 grep |
| fan-out + 冻结 | 否決：止跳但違 CSV SSOT + 照樣貴 |
| CSV batch + 每次 refresh 重排 | 否決：refresh 仍可移行 |
| **CSV batch + frozen view sequence** | **採用**：count 到達不再是排序事件 |

## 驗收映射

- 連點 10 次零跳動 + network 一 list 零 count-GET → 序列圖二 + proof gates。
- 無 CSV gray + 精確 tooltip → acceptance critical（finding #4）。
- 默認 ok + 待審；confirmed 一鍵切回 → confirmation 語義。
- 波多江 2239 不得寫入驗收（未獨立證實）；count 斷言一律以當前 CSV 實測值為準。

## 開放→決策

- 6（sort pending 組合）、7（CSV key 規範化）REJECT（[GUESS]，無實例）。
- CSV stale/live drift：標 snapshot，不做 live refresh（finding #5）。

# Implement：CSV batch + frozen order + 待審默認（兩階段）

> prompt 模板不寫單元測試；確定性邏輯（排序冻结、計數語義、sequence guard）照常寫測試。
> 後端改動走 backend spec（ruff + pytest）；前端 vitest + tsc。

## Phase 1 — contract vertical slice

- [x] 1. 後端：`build_glossary_payload` 讀一次 CSV → `grep_counts_available` + `grep_counts`
      （exact match CSV term → live source；CSV-only key 不進；無 CSV → `false/{}`）。
      不改 export/CSV、不加排序參數。
- [x] 2. 後端測試：有 CSV（值等當前 CSV 實測）、無 CSV（`false/{}`）、key 缺失（unknown 非零）、
      CSV-only key 不洩漏。`pytest tests/test_speech_web.py -q` 全綠 + `ruff` 乾淨。
- [x] 3. 前端：刪 `useGrepCounts` 及 count 觸發的 occurrence GET（行動區單詞用途保留）；
      `confirmation` filter（默認 `ok + unconfirmed`，與 verdict 獨立）；count 列
      unavailable 時 gray + tooltip `trans-novel glossary export <input>`。
- [x] 4. 前端驗證：`vitest run`（frontend cwd）+ `tsc --noEmit` 全綠。

## Phase 2 — order stability

- [x] 1. hook：filter-response sequence guard + applied list epoch。
- [x] 2. Workbench：`frozenSourceOrder`（intent 到達 materialize 一次；refresh 保 retained
      相對序、新匹配追加末尾）；adopt 致行離開 → 鄰居轉移選擇。
- [x] 3. 測試：連點 10 次零跳動；unconfirmed→confirmed→unconfirmed 各一次有意重排、
      其後無重排；network 一 list 零 count-GET。

## 驗證命令

```bash
uv run ruff check trans_novel/speech_web.py
uv run pytest tests/test_speech_web.py -q
./node_modules/.bin/vitest run
./node_modules/.bin/tsc --noEmit   # workdir frontend/
```

## 回滾點

- 任一驗收失敗 → 停下一 Phase；先回漸進解析禁用（count 列全 `—`），不帶病疊加冻结。
- 波多江 2239 不得寫入斷言；count 一律以當前 CSV 實測值為準。

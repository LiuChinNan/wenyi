# Implement plan: quote-span 有序 2-item conjunction（首 proof）

> CURRENT：規劃草稿；未授權實作；使用者審閱 + `task.py start` 後才可動工。本輪 orchestrator inline，不派子代理。

## Why / target / non-goals

- **Why**：人工審校 10 段約 1 段有建議；decisive cue 稀疏，習慣 n-gram 填充物多。目標是把輕小說引號內 hint（開頭反應、精確自稱、句末語氣組合）變成可溯源有序 conjunction，提升 `none/ambiguous → suggested` 的可用覆蓋。
- **Target**：per-book 通用 builder + 同一 quote-span 有序 2-item + strict overlay 唯讀晉升；每條規則附 `chN:segment` + file:line anchors + 全域/章 roster 碰撞。
- **Not doing**：無序全集 Apriori、高階 itemset、統計 confidence、LLM/HanLP、持久模型、自動寫入、跨書遷移、長 benchmark、大標註運動、next-segment 納入授權（第二擴張）。

## Ordered implementation

### 1. 凍結快照與基線（唯讀）

- 以現行 `RunStore` + `_roster_for_chapter` 取 21 章 chapters；記錄 manifest/analysis/events/chapters bytes+SHA256；`STATE_UNTOUCHED` 必須 True。
- 以現行 `build_speaker_suggestions` 取四態基線（本輪：402/384/29/1448）；同一記憶體快照作後續比較唯一分母。
- 驗證：`uv run python .trellis/tasks/09-25-apriori-coverage/research/probe_quote_span_ordered_inline.py` fixtures PASS。

### 2. Quote-span 抽取（純函數）

- NFKC 空間抽 `「.*?」` / `『.*?』` spans；保留 raw 原字形作展示。
- 沿用 `is_direct_quote` 整段 + nested『』不授權；多組 spans 以 `(span_index, offset)` 保序。
- 候選位置語義：opening 錨起始、ending 錨結尾（含 `。！？!?/.../~/〜/～` + `」`）、inner 錨 span 內；control（きゃ/キャ）永不晉升。
- 邊界測試：`「ちょっと待って」` 不命中 `final_っ`；`「待って……っ！」` 命中；`きゃく/キャベツ` 精確歸屬 control；敘述句無 span 命中；order-reversal 不同 key。

### 3. 有序 pair 挖掘（純函數，experimental 閾值）

- 同一段 spans 內按位置排序取有序對 `(a before b)`；同名去重；重疊 span 不計第二票；僅同一 quote-span 共現建 anchor。
- 全域先驗唯一，再同一 speaker `≥2 distinct anchors`（experimental constant，非批准契約）；全域碰撞另計，不靜默刪除；chapter roster 只在輸出層過濾。
- 去重等價 detector 嵌套（如 `@end_だろう+ん……` vs `@end_だろう+@opening_ん_ellipsis` 同 anchors 視為一份證據，不加總強度）。

### 4. Strict overlay（唯讀晉升）

- 只動 baseline 非 suggested；pair speaker 須與既有 decisive 證據一致，否則 abstain；多 pair 衝突 abstain。
- 輸出 `suggested` 附 matched 有序 pair + 雙 anchors + colliding；`ambiguous/weak/none` 語義不動；`weak` 顯示契約不動。
- 遷移矩陣 + per-speaker 增益/丟失表必報；禁止總數掩蓋單 speaker 偏態（本輪 promoted 15 全波多江為警訊實例）。

### 5. 驗證（proportionate）

- `uv run ruff check <changed files>` 全綠；`uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` 全綠；新增測試僅覆蓋確定性邏輯（span 抽取、位置語義、有序 key、全域唯一、overlay abstain），prompt 模板不新增專門單元測試（調度硬約束）。
- 同一指紋重跑 probe：fixtures PASS + `STATE_UNTOUCHED=True` + 遷移矩陣可重現。
- API 唯讀：chapter JSON/events.jsonl/manifest/analysis hash 前後一致；GET 成本同路徑比較，不立新的硬性效能門檻。
- UI 若動：建議卡唯讀渲染，apply 走既有 assign + revision-checked `speaker-batch`；loading 不 dirty；經 `@designer`（授權後另派單 lane，串行）。

### 6. 後續擴張（不在首 proof）

- next-segment 非對話開頭 hint：窗口僅同章 `+1` 且無引號段開頭，標 `next_seg` 位置；僅 supporting；衝突 abstain；裸名匹配已量測（增益≈0、4 例全指旁觀者）故不採用，後續只考慮「人名 + 發話動詞」框架的第二探針。
- habitual n-gram 去留：首 proof 不動；若有序 pair 證偽再議約束或替換。

## Risks / rollback

- 有序 key 膨脹 → 以 min-2 + 全域唯一 + strict overlay 壓制；證偽即停該家族。
- 增益偏態 → per-speaker 對帳；集中單 speaker 即停。
- 跨段洩漏 → 隔離為第二擴張，首 proof 不碰。
- Rollback：建議投影隱藏/移除即回滾；無 state 遷移，無需清理。

## Approval and skill routing

1. 使用者審閱 `prd.md` + `design.md` + `implement.md`（本批），確認首 proof 形狀與 stop 規則。
2. 另行授權後才 `task.py start`；`implement.jsonl`/`check.jsonl` 屆時補真實 spec/research 條目（現 seed `_example` 不算 ready）。
3. 授權後用 `implement` 技能實作，`code-review` + Trellis `trellis-check` 審查；UI 互動另派 `@designer` 單 lane 串行。一次只派一個 agent。

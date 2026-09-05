# Design — 統掃合併試點（離線 3 章）

## 邊界

- 試點不動管線：手造統掃 prompt，離線跑 3 章（ch3 長 41515 字 > ch14 中 23686 字 > ch2 短 15299 字），對照現狀 digest+analyzer 產出。
- 範圍：`Synopsizer.digest_chapter`（`synopsis.py:22`）+ `Analyzer.analyze_chapter`（`analyzer.py:714`）合一；dialog、glossary、book 級 reduce（canonical/vote_merge/`book_synopsis`）不碰。
- Glossary 另軌：D4 已定，翻譯後同章批合併，不在本次 design 內。

## 契約

- 統掃輸入 = analyzer 現狀輸入（`source[:8000]` + book_brief + known_context，`analyzer.py:737-744`），system = analyzer system（含 `INLINE_ANNOTATION_RULE` 前綴）+ digest 指令段。
- 統掃輸出單 JSON：`{digest, characters, terms, style_note, tone, narration, pacing, register, dialogue_style, rhetoric}`；digest 即現狀 `source_digest`（≤200 字中文）。
- tier：cheap（analyzer 主體；digest 原 fast，升檔成本記入對照表）。
- 後處理：digest 寫入時走現狀 `max_tokens=600` 等價截斷語義（取前 200 字）；其餘欄位走 `normalize_chapter_evidence` 同一准入閘。

## Tradeoffs

- 1-req 全包（含 dialog）拒：dialog 需 bible 先行（`understanding.py:484`），時序死結；且候選段與全文同窗輸入翻倍。
- tier 選 cheap 不選 fast：輸出主體為 analyzer JSON，fast 檔質量風險 > 省費收益；試點對照表驗證。
- known_context 原樣傳（不截）：試點目標為等價性，截斷為後續優化（max user 65959 ch 實測已記 prd）。

## 回退形（試點若證需拆）

- 統掃失敗/截斷 → 同一輸入拆兩請（digest fast + analyzer cheap）即現狀；試點腳本保留拆跑對照支。
- 管線遷移時（非本次）：`action_fingerprint`（`understanding.py:82`）消息重構 + 狀態機沿用，digest-only 快捷改為統掃-only。

## 通過門

- 3/3 解析成功；characters/terms 召回 ≥ 現狀 90%；digest 非空且 ≤200 字；任一截斷即 falsify（退回 D2 拆形 + dialog 收斂案）。

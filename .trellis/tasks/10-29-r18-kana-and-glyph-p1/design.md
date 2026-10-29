# Design: r18 P1

## 邊界

`agents/prompts.py`（female/director 條款一句）、`agents/editor_notes.py`（生成後偵測）、
`postprocess/glyph.py`（保護區收斂）、測試三檔、spec 兩檔。不動 validate 三閘、不動渲染。

## 契約

1. **glyph 保護區收斂**（`purify_zh_glyphs`）：
   - 現行：含假名的 CJK 連續段整段跳過。
   - 新：同一段內**逐字**判斷——落在 `_JP_AMBIGUOUS`（繁簡同形且日文常用：会/売/台/発/経/
     実/変/図/総/戦/徳/歩/毎/絵/芸/鉄/縁/浜/県/竜/桜/塩/広/沢/黒/髪/豊…）者跳過；
     其餘漢字照 zhconv 轉。
   - 風險：日文自造詞中的簡體專用字（如「体」）會被轉成「體」→ 但 `体` 不在 zhconv 表內
     （實測），天然安全；`実` 在歧義表內 → 跳過（維持現行）。
2. **kana / 旁白偵測**（`editor_notes.generate_batch` 三閘之後）：
   - `_KANA_RE = [\u3040-\u30ff]+`；kind ∈ {r18_supplement, r18_director_supplement} 時
     對 `note.text` 偵測，命中發 `editor_note_kana_residue`（chapter? agent 無章號 →
     index/kind/kana_count）。
   - `_NARRATION_RE = 此處是|本註|需補寫`；僅 director → `editor_note_narration_residue`。
   - **不修改、不丟棄 text**（llm-output-preservation）。
3. **prompt 硬句**：female 目標語言段補「連呻吟、語尾、稱呼都不得出現假名；引號內一律
   照譯文逐字搬，譯文沒有就寫中文」。

## 取捨

| 取捨 | 選擇 | 理由 |
|---|---|---|
| 假名偵測後自動改寫 vs 只發事件 | 只發事件 | 自動改寫會毀語氣且難驗；契約層已要求，事件供全書掃描與 prompt 迭代 |
| 保護區收斂用逐字白名單 vs 詞典 | 逐字歧義表 | 需保護的只有「繁簡同形且日文常用」的字；白名單可測、可審 |
| 是否回填 190 條 | 否 | 需重跑生成（成本）；本任務先把新產出修對 |

## 回滾

純函式＋事件；回滾＝revert。

## 風險

- 保護區收斂若誤轉日文漢詞（如「売却」在歧義表內 → 安全）；漏列歧義字會改壞日文引文 →
  以既有 3 條保護測試＋新增案例鎖。
- 事件量：全書重跑時可能每章多筆 → 只記錄不中斷。

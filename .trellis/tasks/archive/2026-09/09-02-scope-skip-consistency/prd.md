# 統一 no-content 章判定 + digest 回填 + prepare 報數修正

## Why（為什麼做）

2026-09-02 流程審查結論：三條 lane 各自為政的 no-content 跳過規則 + digest 回填缺口。

- **F1 閾值不一致**：書級三章風格取樣 `sample_text` 用 `len(text) > 200` 過濾
  （preparation.py:306）；章級分析用 `_is_meta_chapter`（總字數 <1000 或前 3 段
  命中出版字段，understanding.py:1729-1750，自稱 SSOT「所有消費者只讀此結果」）。
  200–999 字偽敘事章可進風格取樣、卻被章級分析判 meta 排除。兩處無 SSOT。
- **F2 digest 永不回填**：build() 路徑 wave 末落盤 digest 僅在 truthy 時寫
  （understanding.py:443-444 `if digest:`），`chapter_analysis` 無條件寫；
  `digest_chapter` LLM 失敗回退 `""`（synopsis.py:34 + Agent 契約）。結果：
  digest 失敗的章 → analysis 已存 → 下次 prepare/translate/understand 命中
  「analysis 六鍵齊全 → continue」（understanding.py:299-303 與 options 路徑
  :319-323）→ digest 永不重試，該章從 book_synopsis 靜默消失。
- **F3 報數假象**：CLI prepare 輸出 `预扫 {d}/{N} 章`（cli.py:592-594），分母
  含 meta 章；build() 路徑 meta 章永不產 digest → 有 meta 章的書永遠到不了 N/N。

## Requirements（要改什麼）

### F1：sample_text 改用 `_is_meta_chapter` SSOT

- `PreparationService.sample_text`（preparation.py:291-333）的章過濾從
  `len(t) > 200` 改為 `_is_meta_chapter` 判定（meta 章不入樣）。
- 全書皆 meta 時回退為「不排除」（對齊 `_map_chapter_evidence._all_meta`
  兜底語義，understanding.py:274-283）。
- `_is_meta_chapter` 判定邏輯本身不動，只複用（preparation.py 已 import
  understanding 模組，preparation.py:43，依賴方向合法）。
- 取樣點語義不變：開頭/中部/結尾取樣位置作用在過濾後章序列；短書 dedup、
  2800 字窗口、全 meta fallback 拼接行為保持。

### F2：digest 缺失章回填（不重跑分析）

- `_map_chapter_evidence` 的冪等 skip 條件（options=None 路徑 :299-303、
  options 路徑 :319-323）擴充：analysis 齊全但 `source_digest` 空的章，
  重新入 todo 並標記 digest-only。
- wave 內 digest-only 章**只補 digest，不重跑 `analyze_chapter` /
  `analyze_chapter_once`**——不得破壞「證據不變重跑 → 零 LLM、analysis.json
  逐位元不變」冪等契約（見 spec chapter-bible-reconcile.md）。
- 補上的 digest 正常落盤並參與 book_synopsis 組裝。

### F3：CLI prepare 報數對齊實際語義

- cli.py `_prepare_impl` 報數分母改為「可 digest 的敘事章數」（排除
  `_is_meta_chapter` 章），與 F1/F2 後 build() 實際行為一致；meta 章數可
  附註說明。CLI 不重複實作判定——複用 `_is_meta_chapter`。

## 不做什麼（Not）

- 不改 digest prompt / tier / max_tokens（synopsis.py 不動）。
- 不改 `_is_meta_chapter` 判定邏輯本身（閾值 1000 / 出版字段簽名不動）。
- 不改 legacy fallback 路徑（`understanding_fn=None`，preparation.py:360-416）
  的行為——保持現狀。
- 不動 fingerprint / 狀態機 / canonical / vote-merge 邏輯。
- 不處理 F4（全 meta 書 fallback 取樣邊角，無實證案例，不參與決策）。

## Acceptance Criteria（怎麼驗收）

1. **F1 單元測試**：構造含 200–999 字偽敘事章的 Document → `sample_text`
   不選該章；全書皆 meta 章 → 回退不排除（仍有樣本輸出）。
2. **F2 單元測試**：構造 `chapter_analysis` 六鍵齊全但 `source_digest` 空的章
   → 重跑 build() → 該章只產生 1 次 digest LLM 呼叫（0 次 analyze 呼叫）、
   digest 落盤；既有 digest 完整的章仍 0 請求；analysis.json 對既有證據
   逐位元不變。
3. **F3 驗收**：含 meta 章的書，CLI prepare 輸出分母 = 敘事章數（不再出現
   永遠 <N/N 的假象）。
4. **回歸**：`uv run pytest` 全綠；`uv run ruff check .` 綠；既有
   `test_evidence_merge.py` 等理解層測試不改斷言仍通過。

## Notes

- 輕量任務：PRD-only。F2 的「digest-only 不重跑分析」為本 PRD 新增約束，
  防止實作時把回填章送回完整 analyze 波次破壞冪等契約。
- 審查證據來源：2026-09-02 session 對話（file:line 全部實讀核對）。

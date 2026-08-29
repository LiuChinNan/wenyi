# 術語抽取源頭重構：source 原形禁展開 + target 中文閘門

## 為什麼做（Why）

實證診斷（2026-08-26，書籍《全人類が全裸で…》glossary.db + review-20260826-015632）：

1. **source 被展開**：`リモコン → target テレビリモコン`。extractor 把日文簡稱擴寫成全形存入 target，譯者收到「固定譯法＝テレビリモコン」只能自行翻成「電視遙控器」，reviewer 再把正確譯文標成 terminology 違例——因果倒置。
2. **target 非台灣繁體中文**：1806 條中 112 條 status=conflict；大量 target 為純假名（ノートパソコン→ノートパソコン）或「中文（假名註解）」格式（部室→部室（サークル室）、シャープペンシル→原子筆（シャープペンシル），後者還是錯譯：自動筆≠原子筆）。
3. **根因在抽取層**（非 reviewer、非譯者）：
   - `GLOSSARY_EXTRACTOR_SYSTEM`（prompts.py:763-782）與 analyzer terms 欄位無「source 必須字面原形、禁展開簡稱」約束；
   - `source_matches_text`（store.py:146-158）CJK 走子串匹配，擴寫形式只要章源文某處字面存在即過閘；
   - `upsert_term` 以 source 字串為 PK，擴寫條目與原形成不同 PK，不觸發衝突偵測。

## 要改什麼（What）

範圍（用戶已選 A）＝**抽取 prompt 重構 + 代碼閘門**：

1. `trans_novel/agents/prompts.py`：
   - `GLOSSARY_EXTRACTOR_SYSTEM` source 欄位加約束：必須為章源文【字面出現】的單一原形 token；禁展開簡稱/縮寫、禁加前綴修飾、禁括號/斜杠拼接別稱。
   - 同步補 analyzer 的 terms source 欄位（prompts.py:477 附近）同款禁令。
   - target 欄位加約束：必須為台灣繁體中文慣用譯法；僅白名單類型可保留日文。
2. 代碼閘門（deterministic，不依賴 LLM 自律）：
   - 新增 target 假名檢查：target 含片假名/平假名字符時，若 term type 不在白名單則拒收。
   - 白名單常量集中定義（store.py 或 prompts.py 擇一，見 design.md）。

## 不做什麼（Non-goals）

- 存量 glossary.db 112 條 conflict 清洗（另行處理）。
- reviewer / arbiter prompt 修改（表修好後 terminology 誤報自然消失）。
- `JA_PRAGMATIC` 注入決策（獨立議題）。
- superstring-PK 合併語義（同 source 變體歸併）——防禦縱深第二層，本任務先不做，design.md 記錄為 deferred。
- LLM 輸出保護原則不受影響：新閘門僅拒收「結構性錯誤條目」（假名 target），不對描述性欄位設長度上限。

## 驗收標準（Acceptance Criteria，可觀測）

- [ ] 單元測試：構造 extractor 輸出 `{"source":"リモコン","target":"テレビリモコン","type":"物品"}` → 閘門拒收；`{"type":"術語"}` 且白名單含「術語」時 → 允許保留日文 target。
- [ ] 單元測試：analyzer/glossary extractor prompt 文本包含「字面」「禁展開」類約束關鍵句（防止 prompt 回歸被誤刪）。
- [ ] `uv run pytest` 全綠；`uv run ruff check trans_novel` 全綠。
- [ ] 對既有 glossary.db 抽樣跑新閘門函數（唯讀腳本或測試 fixture）：112 條 conflict 中含假名 target 的條目會被判拒收（列印統計即可，不入庫）。

## 約束

- 最小化修改：只動上述檔案與新增測試。
- 全中文 docstring/註釋，識別符英文（`.trellis/spec/backend/index.md`）。
- 遵守 LLM 輸出保護原則：不得因長度丟棄 LLM 回傳資料；閘門只做結構性拒收。

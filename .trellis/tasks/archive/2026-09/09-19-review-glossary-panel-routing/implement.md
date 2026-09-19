# Implement：Review Workbench 執行計畫

> 複雜任務。一次一刀，串行；每刀 `trellis-implement` → `trellis-check`。prompt 模板零改動——禁為 prompt 新增單元測試（調度硬約束）；確定性邏輯照常寫測試。

## 切片（依序，後刀依賴前刀）

### 刀1：CLI `web` 頂層化 + spec 同步
- `cli.py`：頂層 `web` 命令（複用 `start_speech_web` 邏輯 + `_runstore_for` + 無 asset 指引）；刪 `speech_app.command("web")`（Q4 breaking）；全倉搜 `speech web` 引用（文檔/腳本）同步改。
- 同步 `.trellis/spec/backend/speech-web.md`：§2 簽名 `trans-novel web`；§1 scope 補 glossary 寫入（否則新規違 spec）。
- 驗：`uv run trans-novel web --help` 有、`speech web` 無；`uv run ruff check .`；相關 pytest 綠。

### 刀2：後端 glossary 讀端點
- `speech_web.py`：`GET /api/v1/glossary?status=&search=`（`all_terms` + `review_term_verdict` + keep；GET 零副作用，沿 §3 roster 契約）；`GET /api/v1/glossary/{term}/occurrences`（`grep_term`，`ch:seg:occ` 冒號契約）。
- 測試：`tests/test_speech_web.py` 加 glossary GET（list 形、verdict 附帶、GET 無 event、未知 `/api/*` 仍 404 非 SPA）。
- 驗：pytest 綠；ruff 綠。

### 刀3：後端 glossary 寫端點（看→定→鋪）
- `POST /api/v1/glossary/fix`（單詞 `fix_all` 語義：validate→upsert+keep=1+canonical+選集 NER；非法整批 400 零寫入）；`POST /api/v1/glossary/nlp-fix-apply`（`import_pack` 回放，5-tuple 計數回傳）；`glossary_revision = max(updated_at)`，不符 409 零寫入（沿 `:161`）。鎖：handler 不預持 run 鎖（fcntl 不可重入，rerender 腿內鎖；見 design.md §2.2）。
- 測試：fix 落庫三處（db+canonical+NER）、非法行原子拒絕、no_db 行 claim、409 stale、事件欄位（`provenance=human, channel=web`）。
- 驗：pytest 綠；ruff 綠。

### 刀4：後端 refine chat 兩步（研）
- `POST /api/v1/glossary/refine/research`（只讀 proposal，零寫庫）→ `POST .../refine/apply`（proposal id + confirm 才 `upsert`）。conflicts 只讀顯示。
- 測試：fake LLM 走 `refiner` 通路；research 零寫庫斷言；apply 未 confirm 拒絕。
- 驗：pytest 綠。

### 刀5：前端 shell（路由 + toolbar + 守衛）
- `App` 加 `route` state；新 `Toolbar`（兩分支按鈕 + 書名；對標 vendor `SidebarItem` active 形，不抄書架區）；`handleRouteChange` dirty 跨路由守衛（沿 `App.tsx:64`）。
- 測試：`App.test.tsx` 加路由切換、dirty 守衛、預設 dialog。
- 驗：`pnpm --dir frontend test` 綠。

### 刀6：前端 glossary grid（定）
- term grid：book-scoped；source/target/type(enum: `TERM_TYPE_PRIMARY_ORDER`)/subtype/gender(enum)/extra 可編輯 → dirty；verdict/keep/status 唯讀；接刀3 fix 端點；save-all/undo 沿 `SaveBar` 形。
- 測試：編輯產 dirty、type 白名單外拒、save 調 fix、409 留草稿。
- 驗：frontend tests 綠。

### 刀7：前端 grep scroller + 選集 apply（鋪）
- scroller 跑 occurrences 端點；`ch:seg:occ` 行多選（沿 `print_occurrences` 渲染；選號語義對標 `parse_selection`，前端用 checkbox 集）；apply 調 nlp-fix-apply，回傳計數顯示。
- 測試：選集送 idx、計數渲染、空選 disabled。
- 驗：frontend tests 綠。

### 刀8：前端 refine chat（研）
- 單詞模式 chat：optimistic draft + proposal 卡 + confirm 才調 apply（對標 vendor `chat-draft.ts` + proposal cards，不引新依賴）。
- 測試：research 不寫庫（mock api 斷言未調 apply）、confirm 調 apply。
- 驗：frontend tests 綠；`pnpm --dir frontend build` 過；wheel 含 `web_static/index.html`。

## 回滾點

- 刀1：恢復 `speech_app.command("web")`（單檔）。
- 刀2-4：glossary 分支整段刪（dialog 零碰）。
- 刀5-8：`route` 預設 dialog + Toolbar flag 關。

## Review gates（進下一刀前）

- `uv run ruff check .` 全綠；`uv run pytest` 全綠；frontend `pnpm test` 綠（刀5起）。
- 跨層：payload 加欄必 `types.ts` 對齊（09-18 事故）；dialog 寫入鎖內全驗證單次落盤，glossary 寫入沿 CLI 語義（design.md §2.2）。

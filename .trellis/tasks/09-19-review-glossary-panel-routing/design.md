# Design：Review Workbench（dialog + glossary 雙面板）

## 1. 架構與邊界

- 前端 `frontend/src/`：`App` 加 `route: "dialog" | "glossary"` state（Q3：不引 react-router；vendor 對標 `useHashRoute` App-state 路由，`studio/src/App.tsx:56`）。**state 單向同步 `#/dialog | #/glossary` hash（vendor `use-hash-route.ts:109-115` 形：setRoute 即時改 state + 寫 hash；回退/前進鍵及分享連結可進對面板；非 `HASH_PAGES` 概念不引入，僅兩 hash）。**新 `Toolbar` 左側欄（對標 `Sidebar.tsx:93` sections + `SidebarItem:804` active/badge；只做兩項 + 書名，不抄書架/歷史區）。新 `useGlossaryReview` hook 與 `useSpeechReview` 並列，各管各 slice，共用僅 shell（header、error、dirty 守衛）。
- 後端 `trans_novel/speech_web.py`（檔名 v1 不動，最小 diff）：`SpeechWebHandler.do_GET/do_POST` 加 glossary 分支（落點 `:305` 404 分支前）。dialog 3 端點零改動。寫入複用 `apply_speaker_batch:146` 契約形：鎖內重讀 + 全量校驗 + 單次落盤 + `log_event` + revision 409。
- CLI `trans_novel/cli.py`：`speech web`（`:2687`）升頂層 `web` 命令；舊子命令刪除（Q4 breaking，無 alias）。`start_speech_web:350` 複用（仍綁 127.0.0.1 + 先 bind 後開瀏覽器）。
- 複用、不重造：`review_term_verdict:store.py:201`（deterministic keep/noise）、`fix_all:review_loop.py:55`（7 參 manual fix）、`import_pack:fix_io.py:147`（同書回放）、`grep_term:nlp/grep.py:32` + `parse_selection:grep.py:135`（選號 SSOT）、`refiner.research/apply:refiner.py:46/:79`（單詞 refine）。

## 2. 資料流與契約

### 2.1 Glossary 讀（book-scoped，DB SSOT）

- `GET /api/v1/glossary?status=&search=` → `all_terms()`（retired 仍返回供檢視，見 glossary-guidelines:1543；注入側本就過濾）+ 每條 `review_term_verdict` verdict/reason + `keep`。CSV（`export_candidates:export.py:294` 15 欄）不做讀源，僅 `grep_count/no_db` 對照欄可附（export 快照語義，標 stale 風險）。
- `GET /api/v1/glossary/{term}/occurrences?skip_reviewed=` → `grep_term`（`Occurrence{chapter,segment,occurrence,surface,snippet}:grep.py:21`）；索引統一 `ch:seg:occ` 冒號（flow-diagrams 2026-09-11 契約；`--idx` 兼容舊 `ch/seg/occ`）。
- 無副作用讀：沿 speech-web.md §3 roster 契約——GET 禁寫 events/state。

### 2.2 Glossary 寫（additive 端點，dialog 契約平行）

- `POST /api/v1/glossary/fix`：body `{term, target?, type?, subtype?, gender?, extra?, alias_to?, note?, idx?: ["ch:seg:occ"], revision}`。語義 = 單詞版 `fix_all`：`validate_term_claim(writer="manual")` → `upsert_term` + `set_keep(1)` + canonical 更新 + 選集 NER 重套（`_write_selected_occurrences`）+ rerender。單行非法 → 整批 400 零寫入（沿 speaker-batch 原子性）。
- `POST /api/v1/glossary/nlp-fix-apply`：body `{rows: [14 欄 CANDIDATE_FIELDNAMES:fix_io.py:37], revision}`。語義 = `import_pack` 同書回放（normal：upsert+keep+idx 重套；no_db：claim/NER；DB-backed-wins collision；回傳 5-tuple 計數）。可編輯欄 source/target/type/subtype/gender/extra 經此路寫回（normal 路徑寫 `GlossaryTerm` + `set_keep`，extra/alias_to 走 NER：`fix_io.py:227-267`）。
- `POST /api/v1/glossary/refine` 兩步（vendor `extractProposedAction/formatProposedAction:agent-input.ts:294/:325` 模式）：① `research` → 回 proposal（不寫庫）；② `apply`（帶 proposal id + 人工 confirm）→ `upsert` 落庫。conflict 僅讀 `term_conflicts`，仲裁不進首版。
- revision：glossary 無 chapter revision；`GET list` 回 `glossary_revision` = 全庫 `max(updated_at)`（或規範 hash）；寫請求 revision 不符 → 409 `{status:"stale"}` 零寫入（沿 `:161`）。
- 鎖紀律（實測修正 2026-09-19）：handler **不預持** run 鎖——`RunStore.lock` 係 fcntl 不可重入（`runstore.py:88-97`），而 `_apply_nlp_rerun` → `apply_manual_ner` 內部自取鎖（`nlp/apply.py:55`），預持必死鎖。DB/JSON/manual-dict/csv 各腿沿 CLI 語義（`fix_all:review_loop.py:55-251`、`_write_selected_occurrences:431-610` 皆無預持；僅 rerender 腿內鎖）。與 `apply_speaker_batch` 全鎖內原子不同，此為既有 CLI 語義對齊，非降級。

### 2.3 前端切片

- `Toolbar`：兩分支按鈕（dialog/glossary）+ 書名；切換走 `handleRouteChange`（dirty 非空跨路由守衛，沿 `App.tsx:64` 文案模式）。
- Glossary 面板三塊：① term grid（book-scoped list；可編輯欄 inline 編輯 → dirty；verdict/keep/status 唯讀顯示；type/gender enum 下拉沿 `TERM_TYPE_PRIMARY_ORDER:store.py:26` 白名單）；② grep scroller（`--grep source` 命中 `ch:seg:occ` 行，多選 → dirty idx 集；沿 `print_occurrences:util.py:226` 渲染）；③ refine chat（單詞模式；optimistic draft + proposed-action confirm 卡，對標 `chat-draft.ts` + `ChatPage` proposal cards；confirm 才調 apply）。
- 保存欄複用 `SaveBar` 形：dirty 計數 + undo + save-all（glossary save-all 按行調 fix / 整包調 nlp-fix-apply）。

## 3. 相容與遷移

- Breaking（Q4）：`speech web` 刪除；文檔/腳本引用同步改；`speech-web.md` §2 簽名行改 `trans-novel web <source-file>`，§1 scope 補 glossary 寫入（原「只改章节段落 meta」已不成立，否則新規與 spec 衝突）。
- 舊 3 端點行為不變；`web_static/` 路徑不變；構建不入庫契約不變（speech-web.md §2）。
- `glossary import` DEPRECATED shim（`cli.py:2807`）不動；web 寫回走 `import_pack`（現行 SSOT），不經 shim。

## 4. 取捨

- App-state 路由 vs react-router：state 勝（零依賴、現 `main.tsx:8` 無 router；deep-link 需求出現才加 hash 路由，vendor `use-hash-route.ts` 現成）。
- DB SSOT vs CSV 寫源：DB 勝（CSV 無寫回路、匯出即 stale；CSV 僅 audit 對照 + nlp-fix 包往返格式）。
- refine-first vs merge齊上：refine 勝（兩條 LLM 寫路並行驗收翻倍；merge 首版唯讀 conflicts）。
- 模組檔名 `speech_web.py` v1 保留（改命令不改檔；改名僅省一個 import + 測試引用，跟隨重命名留 follow-up）。

## 5. 回滾

- 命令改名回滾：恢復 `speech_app.command("web")` + 刪頂層 `web`（單檔 `cli.py`）。
- 端點 additive：glossary 分支整段刪即回單面板；dialog 零觸碰。
- 前端：`route` 預設 `"dialog"`，Toolbar 隱藏開關可 feature-flag 回單視圖。

# Oracle 本地 diff 審查（ora-1，2026-09-20；唯讀，未寫檔，由 orchestrator 落盤）

未寫入檔案：唯讀角色限制。建議保存至 `.trellis/tasks/09-20-ipad-ui/research/oracle-review-local-diff.md`。

## 結論

**有 2 項 minor，均應保留修正。** 無本地 API、bind、靜態路徑或持久化語義變更。

### 1. 桌面章節選單違反「≥1280 零視覺回歸」

- **位置**：`frontend/src/App.tsx:386`
- **嚴重度**：minor
- **證據**：[KNOWN][HIGH] 舊版 class 無字級；新版為 `text-[16px] xl:text-sm`。`frontend/tailwind.config.js:4-16` 未覆寫預設字級，`xl:text-sm` 在 ≥1280 變成 14px。PRD `R5` 明定 ≥1280 視覺零回歸。
- **問題**：桌面 ≥1280 唯一明確被縮小控件字級。與目標相反。
- **處置**：**KEEP**。刪除 `xl:text-sm`，保留 `text-[16px]`。一行、零架構成本，直接恢復 R5。
- **真實語料／重現**：不需 corpus。屬靜態 CSS 契約；驗收時由 orchestrator 截圖比較桌面 ≥1280。

### 2. 桌面分支沒有測試覆蓋

- **位置**：`frontend/src/App.tsx:25-38, 476-480`；`frontend/src/App.test.tsx`
- **嚴重度**：minor
- **證據**：[KNOWN][HIGH] `useIsDesktop()` 在缺 `matchMedia` 時固定回傳 `false`。前端唯一 `matchMedia` 引用在此 hook；測試沒有 mock 或 setup。故現有測試只走抽屜分支，未執行桌面右欄單一 `CharacterInspector` 分支。
- **問題**：本次加入 JS 響應式渲染，核心「任意時刻單一 inspector」目標只在 mobile/jsdom 路徑被間接覆蓋；桌面路徑無回歸守衛。
- **處置**：**KEEP**。增加一個受控 `matchMedia({matches:true})` 測試：桌面右欄 inspector 存在、抽屜不存在、DOM 僅一個 inspector。成本低，直接覆蓋本次新增決策；不需抽象或新 fallback。
- **真實語料／重現**：不需 corpus。屬可控 deterministic UI fixture。

## 安全／契約檢查

- [KNOWN][HIGH] Local diff 僅改 `.gitignore`、task design、`frontend/index.html`、`App.tsx`、`index.css`；未改 API、state、SQLite、host/port 或靜態檔處理。
- [KNOWN][HIGH] 已落地 bind lane 仍符合 web contract：預設 `127.0.0.1`，非 loopback 不自動開瀏覽器，`0.0.0.0` 才列 LAN/Tailscale URL 與無鑑權警告：`trans_novel/cli.py:1442-1470`。靜態檔限制在 `static_dir`：`trans_novel/speech_web.py:426-435`。
- [KNOWN][HIGH] `frontend/index.html:5-6` 加入 `viewport-fit=cover`、theme color；`.gitignore:25-26` 正確只豁免此 source HTML。
- [KNOWN][HIGH] 未執行 typecheck、tests、Safari 截圖；驗證 owner 為 orchestrator。

## Senior 複審（orchestrator，2026-09-20；按主上 guideline 過濾）

- Finding 1（`xl:text-sm` 違反 R5）：**ACCEPT**。靜態代碼事實，R5 白紙黑字，一行刪除零成本。實例：`App.tsx` 章節 select（code evidence，非 corpus 類問題）。
- Finding 2（補 matchMedia mock 測試）：**REJECT（too edge）**。jsdom 測不到真媒體查詢，mock 測的是 mock；桌面分支渲染同一 component、tsc + 51 綠已覆蓋；為守衛而加的測試日後跟隨改動即成負擔。違反「減少開銷」guideline。
- 實語料檢索（`state/全人類…/All/**`）：兩 finding 皆 UI 靜態契約類，無 corpus 實例可對；按 AGENTS.md，Finding 2 背後的「桌面分支或壞」風險無真實案例 → 不參與決策（= REJECT 的另一理由）。
- 決策：不修任何碼（主上：STOP 等 review）。Finding 1 的一行刪除等主上點頭後與 iPad lane commit 同批。

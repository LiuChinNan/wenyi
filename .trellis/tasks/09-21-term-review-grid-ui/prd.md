# Term review grid UI refactor spec

## Goal

1000 词规模下可用：术语审校主入口由 prev/current/next 卡片流改為可編輯 grid；
occurrence 面板改為 source+target 對照表並補全選能力；佈局給三塊固定視口預算。
先定頁面 spec（含 UML），不寫實現碼。

## Requirements

1. Terms toolpanel：搜尋 + status/verdict 篩選 + source/type/gender 排序（升/降顯式）+
   `已顯示 n / 總 n` + dirty 計數 + 全部保存/撤銷/刷新。刪除首/末/上一詞/下一詞導航；
   「下一處改動」改為「定位下一條草稿」（滾動並激活對應表格行）。
2. Terms editable grid：原生 `<table>` 語義；列組 = 固定識別（source sticky-left + dirty 標記）｜
   高速編輯（target、type、subtype、gender）｜ nlp-fix 擴展輸入（extra、alias_to、canonical、
   keep 唯讀、no_db checkbox 勾選送 `"1"` 未勾送 `""`［後端 `fix_io.py:171,188` 以 `== "1"` 判定］；
   reading 全頁唯讀顯示、不進任何寫路徑；note 可編輯，經 fix/dirty 路徑更新
   ［後端 `fix_all` 接受 note，`speech_web.py:612`；`fix` 請求無 reading 欄位］）｜
   審校證據（verdict、reason、status、aliases、note、first_chapter/provenance，可橫滾）。
   Grid 高度 ≤30vh（推薦 28–30vh），單一 scroller 同時 `overflow-x:auto + overflow-y:auto`；
   thead sticky-top、source sticky-left；行 key、selection、dirty lookup、scroll target 一律 `source`。
3. Occurrence panel（NlpFixAction + OccurrenceGrid）：高度 25–30vh（推薦 27vh），獨立 HV scroller，
   sticky header。列 = 選擇框、`ch:seg:occ`、source text（surface + source snippet）、
   target text（首期顯示明確 `—` 不可用標記，不前端拼造——`grep_term` 與
   `build_glossary_occurrences` 只回 source 側 6 欄［`grep.py:22-29`、`speech_web.py:190-213`］；
   Phase 2 前端經既有 chapter API 以 (chapter, segment) 解析 target 文並緩存，零後端改動）、
   狀態/結果。按鈕 = 全選當前結果（n）/ 取消全選 / 應用到已選（n）+ 表頭 checkbox（含 indeterminate）；
   選集 key = `source + occurrence.index`，切 source 必清空，不跨術語保留，不與 Grid 選行共用 Set。
4. Glossary refine action：維持 research（唯讀）→ proposal → 顯式 confirm 語義；proposal 隨
   source/revision 失效；衝突唯讀；no_suggestion 為正常空態。首期不改語義、不自動寫回 grid。
5. 狀態所有權：`useGlossaryReview` 唯一持有 terms/dirty 合併/revision/saving/stale/全局錯誤；
   `TermReviewWorkbench` 持有 `selectedSource + sort + actionTab` 純視圖狀態；
   effective row = `serverRow + dirty[source]` 一次派生，Grid 不存字段副本；
   單一 `mutationBlocked = stale || saving` 門禁所有寫按鈕（含 nlp-fix/refine/adopt）；
   任一寫路徑遇 409 必報 Hook 置 stale、保留 dirty、停止其他寫入。
6. 排序僅前端（不再議）：客戶端排序（當前服務端返回集 + 本地 verdict 過濾），
   默認 `{field: grep_count, direction: desc}`；count 經既有 occurrences API 前端漸進解析
   （6 路並發、按 source 緩存、篩選變化 Abort 丟棄，待定顯示 `—` 按 -1 下沉）；二級固定 source，
   空值穩定歸後；排序僅重排派生 rows，不重建 dirty、不以 index 識行；不開後端排序參數。
7. 技術：Phase 1 不引新依賴（原生 table + CSS sticky + 客戶端排序）；
   超 200 可見行或實測輸入延遲超預算才引入 `@tanstack/react-virtual`（React 18 相容已確認）。
8. RWD 三檔（web app best practice，不壓縮桌面工作台）：
   phone（<768px：術語表為主視圖橫滾表，選行後經 bottom sheet / 二級 tab 進 NLP Fix、研議；
   表格與行動區不同時爭奪一屏兩個縱向滾動面）｜ iPad（768–1024px：觸控目標 ≥44px、
   無 hover 才可見資訊、長文本點行詳情展開、工作台改行動區 tabs 一次一項、grid 預算不變）｜
   desktop（≥1024px：完整三塊工作台）。斷點走既有 `useIsDesktop` matchMedia 模式延伸。

## Non-goals（首期不做）

- 多術語批量字段編輯、整表複製/粘貼、列拖拽/列持久化、服務端排序、完整 ARIA grid 鍵盤模型。
- 前端拼造 occurrence target；逐字段三方衝突合併；refine proposal 自動寫回 grid。
- reading 進任何寫路徑（全頁唯讀顯示）；後端排序參數（排序僅前端）。
- TermFocus 主入口保留：prev/current/next 卡片、swipe、全局左右鍵導航退出主流程。

## Acceptance Criteria

- [ ] `design.md` 含：語義部件圖、佈局高度預算表、組件契約（props/state/events）、
      狀態所有權表、UML（組件圖 + 序列圖 + 佈局圖）三圖齊備。
- [ ] 排序後當前 source 仍選中且 dirty 數不變；「編輯→按 type/gender 排序→保存」保持同一 source patch。
- [ ] Occurrence target 無數據時顯示明確 `—`；全選/取消全選與 apply 計數一致（`selected.size ≤ visibleRows.length`）。
- [ ] 409 後草稿可見、保存被阻止並提供刷新路徑；`mutationBlocked` 覆蓋 nlp-fix/refine/adopt。
- [ ] no_db checkbox 映射：勾選送 `"1"`、未勾送 `""`；note 在 grid 可編輯並經 fix 路徑更新；
      reading 全頁唯讀、不進寫路徑。
- [ ] iPad（768–1024px）：觸控目標 ≥44px、無 hover 依賴、行動區 tabs 一次一項、grid 預算不變。
- [ ] 開放問題已由 code/output 解決並記入 `design.md` 決策記錄（Q1：不問人）。
- [ ] 開放問題（occurrence target 字段、`no_db` 語義、排序範圍、桌面最小寬高）已記錄並指派確認方。

## Notes

- 研究輸入：`research/ui-brainstorm-designer.md`（佈局/部件最佳實踐）、
  `research/arch-review-oracle.md`（所有權/對抗審查/分階段判定）、
  `research/grid-tech-librarian.md`（原生斷裂點/TanStack 時機/全選模式/API 缺口）。
- 現有 dirty 按 term 合併、`prev` 為首次快照（`useGlossaryReview.ts:54-76`）；409 留草稿基線已存在。

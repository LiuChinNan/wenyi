# Design：Term review grid 工作台

## 邊界與契約

- 本頁只做 glossary 審校工作台；dialog 審查、分頁/服务端排序、虛擬化引入在首期之外。
- 身份鍵：全頁唯一行身份 = `source`（排序/篩選只重排派生 rows，不重建 dirty）。
- 寫一致性：所有寫入（fix / nlp-fix-apply / refine-apply / adopt）共用
  `mutationBlocked = stale || saving`；任一寫路徑遇 409 → Hook 置 stale、保留 dirty。
- Occurrence target 首期為顯式不可用（`—`），不偽造；Phase 2 前端經既有 chapter API
  以 (chapter, segment) 解析 target 文並緩存，零後端改動。
- `no_db` = Nlp Fix 作用域 checkbox（勾選送 `"1"`、未勾送 `""`，後端以 `== "1"` 判定）；
  不進 grid 欄、不進 `GlossaryDirtyOp`/`GlossaryFixRequest`/全部保存（`/glossary/fix` 無此參數，
  誤接會靜默失效——oracle review 實證）；
  `reading` 全頁唯讀顯示、不進任何寫路徑；`note` 經 fix/dirty 路徑可編輯。
- 排序僅前端，不開後端參數。

## 語義部件圖

```text
TermReviewWorkbench                      ← 持有 selectedSource / sort / actionTab（純視圖）
├─ TermToolPanel                         ← 篩選、排序、進度、dirty/save、刷新（全局寫入口）
├─ EditableTermGrid                      ← 術語表；當前行 → selectedSource（≤30vh HV scroller）
└─ TermActionPanel (attached)            ← 始終服務 selectedSource，不單獨導航
   ├─ NlpFixAction
   │  ├─ FixFieldSummary                 ← 當前行有效編輯值 + 本次覆蓋字段
   │  │                                    （target/type/subtype/gender/extra/alias_to/canonical/keep/no_db[checkbox]；
   │  │                                     reading 唯讀不進寫路徑；note 經 fix 路徑編輯）
   │  └─ OccurrenceGrid                  ← 選集、source/target、批量 apply（25–30vh HV scroller）
   └─ GlossaryRefineAction               ← research → proposal → explicit confirm；衝突唯讀
```

`attached` = 行動區上下文來自表格當前行；不與表格共享滾動容器或複選選擇集。

## 佈局高度預算（桌面工作台）

| 區域 | 高度預算 | 滾動 |
|---|---|---|
| 工具條 + 全局狀態 | 內容高，約 8–12% | 工作台頂部 sticky（全頁唯一全局 sticky） |
| EditableTermGrid | ≤30vh（推薦 28–30vh） | 獨立 HV scroller；thead sticky-top、source sticky-left |
| OccurrenceGrid | 25–30vh（推薦 27vh） | 獨立 HV scroller；sticky header |
| RefineAction | 剩餘（建議 ≥20vh） | 自身內容縱滾；不反擠前兩表 |

不變量：頁面至多一個外層恢復/導航滾動；每數據表各一個獨立 HV scroller；
任一 scroller 內不放第二個可捕獲滾輪的縱向 scroller。可用高度不足時行動區切 tab
（`NLP Fix (n)` / `研議`），一次只顯示一項——空間策略，不改變數據狀態。

### RWD 三檔

- desktop（≥1024px）：完整三塊工作台（上表即預算表）。
- iPad（768–1024px）：grid 全寬主視圖 + 行動區 tabs 一次一項；觸控目標 ≥44px；
  無 hover 才可見資訊（長文本點行詳情展開）；grid 高度預算不變。
  斷點走既有 `useIsDesktop` matchMedia 模式延伸（`App.tsx:25-39`）。
- phone（<768px）：術語表為主視圖橫滾表，選行後經 bottom sheet / 二級 tab 進
  NLP Fix、研議；表格與行動區不同時爭奪一屏兩個縱向滾動面。

## 組件契約（props / state / events）

```text
TermReviewWorkbench
  props: terms, filters, dirty, revision, saving, stale, error
  state: selectedSource, sort{field: grep_count|source|type|gender, direction}, actionTab,
         gridScrollAnchor, occurrenceSelection
  contract supplement: default sort = {field: grep_count, direction: desc}; counts resolved
         frontend-side (6 concurrent, cached by source, aborted on filter change; pending = -1)
  events: selectSource(source), changeSort(sort), editTerm(source, patch),
          locateDirty(source), saveAll(), refresh(), selectAction(tab)

TermToolPanel
  props: filters, sort, visibleCount, totalCount, dirtyCount, saving, stale
  events: changeFilter(patch), changeSort(sort), locateNextDirty(), saveAll(), undoAll(), refresh()

EditableTermGrid
  props: rows{serverRow + effectiveDirtyPatch}[], selectedSource, sort, loading, error
  events: selectRow(source), editCell(source, field, value), undoRow(source), scrollAnchor(source)
  contract: rows keyed by source; sorted view never owns draft state;
            selected source survives sorting/filtering when visible

TermActionPanel
  props: source|null, effectiveFields, revision, stale, actionTab
  events: applyNlpFix(result), applyRefine(result), selectAction(tab)
  contract: no source => instruction empty state; stale => all mutating actions blocked

NlpFixAction
  props: source, effectiveFixFields, revision, stale
  state: occurrences, loadState, selectedOccurrenceIndexes, applyState, result
  events: selectAll(), deselectAll(), toggleOccurrence(index), applySelected(rows, revision)
  contract: selection key = source + occurrence.index; resets on source change;
            apply sends only selected rows

OccurrenceGrid
  props: occurrences, selectedIndexes, loading, error, targetAvailability, targetByIndex?
  events: toggle(index), selectAll(), deselectAll(), retry()
  contract: one HV scroller; target cell renders data, resolved segment target (Phase 2,
            cached by chapter:segment), or explicit unavailable marker (`—`, Phase 1)

GlossaryRefineAction
  props: source, revision, stale
  state: researchState, proposal|null, conflicts, applyState
  events: research(source), confirmProposal(proposal, revision), retryConflicts()
  contract: research is read-only; only confirmation mutates;
            proposal expires on source/revision change
```

## 狀態所有權

| 狀態/行為 | 唯一 owner | 消費者 | 規則 |
|---|---|---|---|
| terms、服务端 filters、dirty 合併、revision、saving、stale、全局錯誤 | `useGlossaryReview` | 全頁 | Hook 是唯一讀寫/API 一致性邊界 |
| `selectedSource` | Workbench（可由 App 保持，不下沉 hook） | Grid、Action、定位草稿 | 排序不改變它；篩選移走則清空並令 Action 空態 |
| `sort` | Workbench | ToolPanel、Grid | 純客戶端視圖派生；二級固定 source；不寫 hook/API |
| effective row | Workbench 派生函數 | Grid、Action | `serverRow + dirty[source]`；Grid 不存字段副本 |
| Grid 焦點/scroll anchor | EditableTermGrid | 無 | UI 臨時狀態；以 source 定位，不外洩 |
| occurrence 列表/加載/結果/選集 | NlpFixAction | OccurrenceGrid 受控展示 | 不與 Grid 選行共用 Set |
| refine proposal/research/apply/conflicts | GlossaryRefineAction | 自身 | 不自動寫進 dirty |

## UML

### 組件圖

```mermaid
flowchart TB
    WB["TermReviewWorkbench<br/>selectedSource / sort / actionTab"]
    TP["TermToolPanel<br/>filter+sort+save/undo/refresh"]
    EG["EditableTermGrid<br/>rows keyed by source<br/>≤30vh HV"]
    AP["TermActionPanel<br/>serves selectedSource"]
    NF["NlpFixAction<br/>fields + occurrences + selection"]
    OG["OccurrenceGrid<br/>select-all + apply(n)<br/>25-30vh HV"]
    GR["GlossaryRefineAction<br/>research→proposal→confirm"]
    HK["useGlossaryReview<br/>terms/dirty/revision/stale"]

    WB --> TP
    WB --> EG
    WB --> AP
    AP --> NF
    NF --> OG
    AP --> GR
    HK <-->|"terms/dirty/revision<br/>saveAll/adopt/markStale"| WB
    EG -->|"selectRow(source)<br/>editCell→addDirty"| WB
    TP -->|"changeSort/changeFilter<br/>saveAll/undoAll/refresh"| WB
```

### 序列圖：選行 → 編輯 → 排序 → 保存

```mermaid
sequenceDiagram
    actor R as 審校者
    participant EG as EditableTermGrid
    participant WB as Workbench
    participant HK as useGlossaryReview
    participant BE as 後端 fix API

    R->>EG: selectRow(source)
    EG->>WB: selectSource(source)
    WB->>WB: 派生 effective row；Action 區載入 occurrences
    R->>EG: editCell(source, target, 值)
    EG->>WB: editTerm(source, patch)
    WB->>HK: addDirty({term: source, ...})
    R->>WB: changeSort({field: type, direction: asc})
    WB->>WB: 重排派生 rows；selectedSource 與 dirty 保持不變
    R->>WB: saveAll()
    WB->>HK: saveAll()（逐詞 fix，成功後重拉同步 revision）
    HK->>BE: POST fix × n（攜 revision）
    BE-->>HK: 200 applied / 409 stale
    alt 409
        HK->>WB: stale=true，保留 dirty，mutationBlocked 全開
    else 全部成功
        HK->>WB: dirty 清空，新 revision
    end
```

### 序列圖：occurrence 全選應用（含 stale 門禁）

```mermaid
sequenceDiagram
    actor R as 審校者
    participant OG as OccurrenceGrid
    participant NF as NlpFixAction
    participant HK as useGlossaryReview
    participant BE as 後端 nlp-fix-apply

    NF->>BE: GET occurrences(source)
    BE-->>NF: OccurrenceRow[]（無 target）
    R->>OG: 全選當前結果（n）
    OG->>NF: selectAll() → selected = 全部 visible index
    R->>OG: 應用到已選（n）
    alt mutationBlocked（stale/saving）
        NF->>R: 按鈕禁用，不發請求
    else 可寫
        NF->>BE: POST nlp-fix-apply(rows=NlpFixRow[], revision)
        BE-->>NF: 5 計數結果
        alt 409
            NF->>HK: markStale()，保留選集語義並提示刷新
        else applied
            NF->>R: 結果摘要；清空選集；onApplied → refresh terms
        end
    end
```

### 佈局圖（視口預算）

```mermaid
flowchart TB
    subgraph VP["視口工作台（受控高度）"]
        direction TB
        T["TermToolPanel<br/>內容高 ≈8–12%"]
        G["EditableTermGrid<br/>≤30vh · HV scroller"]
        O["OccurrenceGrid<br/>25–30vh · HV scroller"]
        F["GlossaryRefineAction<br/>剩餘 ≥20vh · 自身縱滾"]
    end
    T --- G --- O --- F
```

窄高備援：`O + F` 合併為 tab（`NLP Fix (n)` / `研議`），`G` 預算不變。

## Trade-off 記錄

| 方案 | 結論 |
|---|---|
| 保守路徑（保留 TermFocus + 旁邊塞小表） | 否決：1000 詞仍繞單詞卡，行動區與表爭選擇權 |
| 乾淨目標（工具條 + 主表 + 下方雙行動區，移除主入口卡片） | 推薦終態 |
| 分階段乾淨路徑（先主表 + 保留舊 Action，再換 occurrence 表） | **落地採用**：風險分段、可驗證 1000 行掃描 |

技術選型：Phase 1 原生 `<table>` + CSS sticky + 客戶端排序（零新依賴）；
`@tanstack/react-virtual` 僅在量測超閾值（>200 可見行或輸入延遲超預算）後引入；
純 div grid 因失表格語義否決（除非完整 ARIA grid）。

## 驗收映射

- 排序保選中/dirty → 序列圖一 + 所有權表（source 身份）。
- Occurrence `—` + 計數一致 → 序列圖二 + 不變量 `selected.size ≤ visibleRows.length`。
- 409 門禁 → `mutationBlocked` 覆蓋四條寫路徑；refresh 後草稿標「待復核」，不靜默覆蓋。

## 決策記錄（Q1：由 code/output 定案，不問人）

1. Occurrence target：`grep_term` 與 `build_glossary_occurrences` 只回 source 側 6 欄
   ［`grep.py:22-29`、`speech_web.py:190-213`］→ Phase 1 顯示 `—`；Phase 2 前端經既有
   chapter API 以 (chapter, segment) 解析 target 文並緩存，零後端改動。
2. `no_db` = checkbox（勾選送 `"1"`、未勾送 `""`，後端以 `== "1"` 判定
   ［`fix_io.py:171,188`］）；`reading` 全頁唯讀、不進任何寫路徑（`fix` 請求無 reading 欄位）；
   `note` 經 fix/dirty 路徑可編輯（後端 `fix_all` 接受 note［`speech_web.py:612`］）。
3. Web app best practice：原生 `<table>` 語義 + 單一 HV scroller per pane + sticky header/first-col。
4. RWD 三檔：desktop 完整工作台；iPad tabs + ≥44px 觸控 + 無 hover 依賴；phone 主視圖 + sheet。
   最小寬高不定死，以 fluid + tabs 備援覆蓋（Q1：不斷點問人）。
5. 排序僅前端：當前 GET 僅 status/search，無排序參數；不開後端排序契約。
6. 待定（進實現時再驗）：409 後 refresh 並列復核流程的必要性（基線 = 重拉保 dirty）。
7. 佈局定案：action panel 與 grid 同寬——workbench 垂直堆疊（toolpanel → grid → 全寬 action），
   取消窄側欄（`TermReviewWorkbench.tsx:97-131`）；切詞舊異步設 `active` 門禁，
   text/select 未改 blur 不寫 dirty，`isGlossaryTypeValid` 歸 `types.ts`。

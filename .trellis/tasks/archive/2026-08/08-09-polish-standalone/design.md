# Design — Standalone polish workflow command

## 1. 高階框架：revision-bound stage（Oracle 裁決）

問題不在「缺獨立 polish 命令」，而在：**正文修改、review 證據、執行紀錄沒有被當成同一條可驗證的生命週期**。

- `translate` / `polish` = **mutation stage**：修改目前正文（`chapters/`）。
- `review` / `qa` = **evaluation stage**：對「某個正文版本」求值，證據是版本綁定的。
- `report` / `assemble` = **projection stage**：把某個版本投射成產出。
- CLI 命令只是入口；stage 之間的契約是 **content digest**，不是「執行順序」。

因此本任務實作的是：**polish 作為 mutation stage 的正式化**（目前 review 已綁 digest，polish 卻裸寫正文），加上 review 的章級工作項，讓「改字 → 證據過期 → 重生成」成為系統契約。

```
translate（純翻譯，無 inline polish）→ review（全書）
  → [polish --chapter N [--mode polish|expand|drill] → review --chapter N] 循環
  → review（全書終審）→ qa
```

## 2. 核心不變量（決策 A：同拓撲）

expand/drill **不新增、不刪除、不拆分段**。只改段內 `target` 文字；段內多段用 `\n` 分隔（assemble 已支援渲染 `<br>`，`writer.py:480-487`）。

- 段數、`segment.index`、`anchor`、`kind`、`source`、`resource_href`、`meta` 全不變。
- 因此 **不需要新段 ID、不需要稀疏編號、不需要回填契約**。三個 P0 全部消失。
- 稀疏編號（N*10000 + binary search 空隙，5 輪可用）**只寫入本設計 §7 作為未來結構編輯的編號標準**，本期不實作、不影響 ingest。

## 3. 架構與邊界

### 3.1 新命令 `polish`（`cli.py`）

鏡像 `review` 骨架（`_require_input_file → _load_config → _runstore_for → store.exists() → 執行 → 摘要`）：

```
polish <input> --chapter N [--mode polish|expand|drill]
```

- `--mode` 預設 `polish`；`--chapter` 必填（章級是與 review 循環的基本單位）。
- 驗證 `manifest.chapters[N].status == STATUS_DONE`（未翻譯完成不可 polish）。
- 呼叫 `Orchestrator.run_polish(input, chapter=N, mode=...)`。
- 錯誤 → 依 §5 上拋，stage failed，正文未寫。

### 3.2 Orchestrator 方法 `run_polish`

```
run_polish(self, input_path, *, chapter: int, mode: str = "polish") -> PolishOutcome
```

流程（`store.lock()` 內）：
1. `store.load_chapter(chapter)`；確認 `chapter.status == done`。
2. 快照 before：整章 `to_dict()` 寫入 `PolishRunStore.before/`（原子）。
3. 依 mode 選 prompt 指令（見 §3.4），對 `chapter.text_segments` 的 `target` 文本批次調用 agent。
4. **等長校驗**（三 mode 共用，沿用 `polisher.py` 現有校驗）：長度不符 → 拋錯（不覆寫）。
5. LLM 結構化錯誤 → 拋錯（`PolisherError`）；任何異常 → run 標 failed、`result.json` 寫 `error`。
6. 成功 → 覆寫 `store.save_chapter(chapter)`；after 快照 + 章 digest + 全書 digest 落盤。
7. 回傳 `PolishOutcome(run_dir, result, usage)`。

### 3.2 新 `PolishRunStore`（`pipeline/polish_run.py`）

```
state/<book>/polishes/polish-<ts>/
├── before/chapter.json       # 覆寫前整章（回滾源）
├── after/chapter.json        # 覆寫後整章
├── result.json               # status / terminated / summary / error / digests
├── events.jsonl              # 結構化事件
└── usage.json                # token 增量
```

**不鏡像 `ReviewRunStore` 全文**。先抽共用基底：

- 若抽取「stage 共用」不破壞 review 測試 → `runstore.py` 加輕量 `StageRun` 基底（目錄命名、原子 JSON、events、usage、result status 骨架），`ReviewRunStore` 與 `PolishRunStore` 共用。
- **stop rule**：若 StageRun 抽取讓 review 測試/現有產物格式變動 → 停止泛化；`PolishRunStore` 獨立小實作（複用 `runstore._write_json` / `log_event` 模式），review 一行不動。**本任務 review 產物格式不變是硬邊界**（`review_id`、`rounds/`、`result.json` 欄位、`load_latest_review_result` 相容）。

### 3.3 `agents/polisher.py` 擴充

```python
def polish(self, targets, *, glossary_terms, style) -> list[str]   # 既有：等長
def expand(self, targets, *, glossary_terms, style) -> list[str]   # 等長；沿參數方向加概念，段內 \n 分段
def drill(self, targets, *, glossary_terms, style) -> list[str]    # 等長；剃刀式收緊，不刪段
```

- 三方法同一等長 JSON 契約（現有 `polish()` 校驗複用）。
- 差異只在 prompt 指令（`prompts.py` 新模板 `expand_*` / `drill_*`，或單一模板帶 mode）。
- 失敗 → `PolisherError(ValueError)` 子類 + snake_case code（`.trellis/spec/backend/error-handling.md:163-166`），**不靜默原樣返回**。

### 3.4 `review --chapter N`（`cli.py` + `orchestrator.run_review`）

- `review` 加 `--chapter N` option。
- `run_review` 加 `chapter: int | None`：
  - **工作項**：只把該章段打包成 chunk 送審（`_pack_contiguous` 只餵 chapter N 的段）。
  - **證據索引仍全書**：`BookEvidenceIndex` 建構不變（`review_evidence.py:77+`，跨章術語/上下文照常）— Oracle P1 裁決：章級 review 不縮小證據。
  - 需要該章 `status == done`（與現行全書 gate 相容）。
- **雙 digest**（`review_run.py` start/finish 加參數，欄位新增不破壞舊欄位）：
  - `subject_content_digest`：該章 payload digest（新 helper `_chapter_content_digest(chapter)`）。
  - `context_content_digest`：全書 payload digest（= 現有 `_review_content_digest`，保留欄位名相容）。
- 舊 review 讀取：`load_latest_review_result()` 不變；freshness 由 digest 比較判斷（見 §5）。

### 3.5 ~~移除 inline polish（硬刪，無 shim）~~ → LEGACY（2026-08-09 反轉）

> **Deprecated by**：用戶 2026-08-09 要求 `pipeline.polish: true` 仍觸發 translate 批內潤色。
> 復原為可選：`config.py` 加回 `pipeline.polish: bool = False`（預設關）、`cli.py` 加回 `--polish/--no-polish` flag、`_process_batch()` 加回 inline 分支（改用 strict `rewrite("polish", ...)` 契約，失敗上拋不靜默）。

原表（保留決策軌跡）：

| 位置 | 動作 |
|---|---|
| `config.py` `pipeline.polish` 欄位 | 刪欄位 + 預設 |
| `cli.py:294` `config.pipeline.polish = polish`、`--polish/--no-polish` flag（:477 附近） | 刪 |
| `orchestrator.py:2834-2837` inline 分支 | 刪 |
| `orchestrator.py:567` `"polish": self.config.pipeline.polish` | 刪 |
| `orchestrator.py:1444` `polished=...` | 刪 |
| `orchestrator.py:370/423` `Polisher` 成員 | 保留（run_polish 用） |

不保留 deprecated shim — 無外部相容契約，依任務規則直接刪（prd 決策軌跡）。

## 3. 資料流與契約

### 3.1 覆寫正文

- 只改 `segments[].target`（`chapter.text_segments` 的 `target` 欄位）。
- `save_chapter` 原子寫入（`runstore.py:202`）；消費端零改動。
- `\n` 保留在 target 內；assemble 渲染 `<br>`（`writer.py:480-487`）— 無新機制。

### 3.2 快照 / digest / 回滾

- before 即回滾源（state/ gitignored → 快照是唯一回滾）。
- digest 用現有 `_review_content_digest` 模式（`orchestrator.py:183-203`，含 chapter/text_index/segment.index/anchor/kind/source/target）：
  - `after` run 記錄：`chapter_digest`（該章）+ `book_digest`（全書）。
  - review 記錄：`subject_content_digest`（章）+ `context_content_digest`（書）。
- 回滾操作：`before/chapter.json` 寫回 `store.save_chapter`。

## 5. Digest freshness（prd req 6）

- polish 後章 digest 變 → 舊 review 的 `subject_content_digest` 不匹配 → **stale 可偵測**。
- 實作：`RunStore` 加 `chapter_digest(ci)` helper（重複 `_review_content_digest` 單章邏輯，避免 import orchestrator）；CLI `review` 執行前（及 `polish` 摘要）可印「上次 review 已過期」提示。**不做自動失效/刪除**（只讀求值物，保留歷史）。

## 6. 相容性 / 遷移

- **不遷移既有 3 書 state**：同拓撲方案不動任何段/index/anchor → 零遷移。
- review 產物格式不變（欄位新增，舊欄位保留）。
- `docs/pipeline.md`、`docs/usage.md`、`README.md`、`docs/zh/configuration.md` 更新管線圖與 CLI（含 `--polish` flag 移除說明）。

## 7. 未來標準：稀疏編號（本期不實作，另開任務）

當「結構編輯」（真增/刪/拆分段）被需要時：

- 每個源段有**獨立身份** `segment_id`（UUID），`index` 只當**順序**欄位，不當身份 — 修復 Oracle P0「index 雙重承載」。
- 順序用 `N*10000` + binary search 空隙插入（10000↔20000 間插 15000；再插 12500…），可支援約 13 次插入/空隙，5 輪 expand/drill 綽綽有餘；耗盡時重排順序欄位（身份不變）。
- 新段需 source-block 模型 + 回填契約（`_replace_block_content` 只認既有 anchor，`writer.py:941-968`）。
- `split_long_segments()`（`segmenter.py:69-107`）重編連續 index 的行為需與順序欄位解耦。
- 本任務**不建立**任何此機制的程式碼；僅留此標準供未來任務引用。

## 8. 重要權衡

| 決策 | 代價 | 理由 |
|---|---|---|
| 同拓（`\n` 分段） | expand 不能真拆段；`<br>` 非真正段落 | 段 ID/回填/證據全不動；assemble 已支援 |
| 等長契約三 mode 共用 | expand 表現力受段內限制 | 消滅可變段數 P0；contract 單一 |
| ~~硬刪 inline polish~~（LEGACY） | 既有 state 無法重現舊行為 | 2026-08-09 反轉：改為可選保留（`pipeline.polish` 預設關），inline 與 standalone 並存 |
| review 證據全書 + 工作項章 | 章 review 仍載全書證據 | Oracle P1 裁決；術語一致性不破 |
| StageRun 有條件共用 | review 產物格式為硬邊界 | 避免為架構美破壞可驗證產物 |
| digest 標 stale 不自動刪 | 舊 review 佔空間 | 只讀求值保留歷史 |

## 9. 操作 / 回滾

- **回滾**：`polish-<ts>/before/chapter.json` 寫回 → 章回滾；重跑產生新 `polish-<ts>`。
- **無損**：任何錯誤在覆寫前拋出；正文只在全部校驗通過後寫。
- **冪等**：`--chapter` 限定單章；重跑 = 新 run 目錄 + 再次覆寫（基於最新正文）。

## 10. 不做（out of scope）

- 不建三個獨立命令（單命令三 mode）。
- 不做結構編輯 / 稀疏編號實作（§7 僅標準）。
- 不做多版本切換（「目前生效」固定 chapters/）。
- 不遷移既有書。
- 不改 review 產物格式 / rounds 協定。
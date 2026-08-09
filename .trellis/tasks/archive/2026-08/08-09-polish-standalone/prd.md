# Standalone polish workflow command

## Goal

把內嵌在 `translate` 批次內的潤色步驟拆成獨立的章節級 CLI 命令 `polish`（mutation stage），支援三種模式（polish / expand / drill），與 `review --chapter` 組成可反覆執行的章節精修工作流。核心不變量：**段拓撲不變**（段數、段 ID、source、anchor 全不動），expand/drill 只改段內文字。

## Background / 已確認事實（repo 實證）

- 基本單位是段落（segment），已有唯一 ID：`anchor`（`tn{res}_{idx}`，ingest 時生成）+ review 證據 `SegmentRef.ref = chN:textN:segN`。
- 現行 polisher（`agents/polisher.py`）：等長 JSON 陣列契約。唯一呼叫點 `orchestrator.py:2837`（`_translate_batch` inline）。
- `ALL_STEPS = translate/review/qa/report/assemble`（`orchestrator.py:564-567`）— polish 不是獨立階段。
- `review`（`cli.py:527`）：全書、只讀、`ReviewRunStore` 產出 `state/<book>/reviews/review-<ts>/`（issues+changes、rounds/、events.jsonl、shadow_targets）。**已記錄 `reviewed_content_digest`**（`review_run.py:204-260`）但消費端不驗證正文是否仍匹配。
- `qa`（`cli.py:749`）、`report`、`assemble` 共用骨架：`_require_input_file → _load_config → _runstore_for → store.exists() → 執行 → 摘要`。
- **`\n` → `<br>` 機制已存在**：assemble 把 target 文字中的 `\n` 渲染為 XHTML `<br>`（`writer.py:480-487` `_append_text_with_breaks`）。→ expand 段內多段不需要新機制。
- `_replace_block_content` 只替換既有 anchor 塊（`writer.py:941-968`），拒絕不存在的 anchor — 新增段會破壞回填。
- `segmenter.split_long_segments()` 每次都重編連續 index（`segmenter.py:69-107`）— 稀疏 index 方案會被摧毀。
- 協定錯誤規範：Agent 結構化輸出錯誤 → `ValueError` 子類 + snake_case 錯誤碼（`.trellis/spec/backend/error-handling.md:163-166`）。
- state/ gitignored — 無 git 回滾。

## 目標管線（用戶定義）

```
translate（純翻譯，無 inline polish）→ review（全書）
  → [polish --chapter N [--mode polish|expand|drill] → review --chapter N] 循環
  → review（全書終審）→ qa
```

- `polish` 是唯一寫回正文的階段；`review`/`qa` 只讀。
- 每章 polish 後緊接 `review --chapter N` 重生成證據。

## Requirements

1. 獨立 CLI 命令 `polish`，章節級 `--chapter N`、`--mode`（預設 `polish`）。
2. 三 mode，**同拓撲**（段數/段/index/anchor/source 全不變，只改 `target` 文字）：
   - `polish`（預設）：等長文學性潤色（現有行為）。
   - `expand`：沿「目標參數方向」（style/glossary/tone）加概念與細節；段內新段以 `\n` 分隔（assemble 渲染為 `<br>`），**不新增段**。
   - `drill`：剃刀式砍冗餘/過度概念；段內文字收緊，**不刪段**。
3. LLM 失敗 → 明確錯誤上拋（`ValueError` 子類 + snake_case code），**不靜默原樣返回當成功**；stage run 標 failed，不寫正文。
4. ~~移除 `translate` inline polish~~ → **已反轉（LEGACY，2026-08-09 用戶要求）**：保留 `pipeline.polish` config（預設關）+ `--polish/--no-polish` flag + `_process_batch()` 分支，改用 strict `rewrite()` 契約；章節級精修仍以獨立 `polish` 命令為主。
5. `review --chapter N`：工作項限該章；**證據索引保留全書**（跨章術語/上下文）；record 存雙 digest（subject=章 digest，context=全書 digest）。
6. 以 content digest 判定 review freshness：正文被 polish 改過 → 舊 review 的 subject_digest 不匹配 → 標示 stale。

## Acceptance Criteria

- [ ] `polish <book> --chapter 3`（預設 mode polish）等長潤色並寫回；before/after 快照落盤。
- [ ] `polish --chapter 3 --mode expand` 段內加詳（`\n` 分隔多段），段數/index/anchor/source 不變；assemble 輸出 `<br>` 分頁。
- [ ] `polish --chapter 3 --mode drill` 段內收緊，不刪段。
- [ ] LLM 失敗 → 明確錯誤、stage failed、正文未寫。
- [ ] `review --chapter 3`：只報該章 issue，證據仍含全書；record 含 subject/context digest。
- [ ] polish 後舊 review 的 subject_digest ≠ 目前章 digest（stale 可偵測）。
- [ ] `translate` 預設不內聯潤色（`pipeline.polish: false`）；`pipeline.polish: true` 或 `--polish` 觸發 inline 潤色（strict 契約，失敗上拋不靜默）。
- [ ] `pytest -q` 全綠；CLI help 完整；EPUB assemble smoke test 通過。
- [ ] docs（README / docs/pipeline.md / docs/usage.md / docs/zh/configuration.md）更新。

## 已決定（決策軌跡）

- **寫入：方案 C** — 覆寫 `chapters/chN.json`（消費端零改動），覆寫前 before 快照到 `state/<book>/polishes/polish-<ts>/before/`，記錄 after + digest。state/ gitignored → 快照即回滾。
- **同拓撲 + `\n` 多段（決策 A）** — expand/drill 段內建新段內容（`\n` 分隔，assemble 渲染 `<br>`），**不新增/刪除 Segment**。段數、index、anchor、source 全不變。
- **稀疏編號為未來標準（本期不實作）** — N*10000 + binary search 空隙插入（5 輪可用）寫入設計作為「未來結構編輯任務」的段編號標準；屆時用獨立 `segment_id`（UUID）+ 順序欄位，不重用 `index` 當身份。本期同拓撲不需要新段 ID。
- **`review --chapter` 納入本任務** — 工作項限該章，證據索引保留全書，record 存雙 digest（subject=章 / context=全書）。
- **~~刪 inline polish~~（LEGACY）** — 2026-08-09 反轉：保留為可選（`pipeline.polish` 預設關、`--polish/--no-polish` flag），inline 與 standalone 並存；inline 用 strict 契約。
- **錯誤上拋**（不靜默 fallback 成功）— 依 error-handling spec。

## Out of Scope

- 結構編輯（真新增/刪除/拆分段）— 需 source-block 模型 + 新回填契約，另開任務；稀疏編號標準將作為其基礎。
- 多版本切換（「目前生效」固定 chapters/）。
- 既有 3 書 state 遷移。
- UUID-per-segment（同拓撲不需要；未來結構編輯時另設）。
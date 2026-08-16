# Implement — JA NER 修正架構 A2（迴圈 1-10）

> **版本狀態**：A2 現行契約（2026-08-16 主上四連裁示定案 + 本 session P0/P1a 裁示）。
> SSOT = `prd.md` + `design.md` + 本檔 + `HANDOFF_0816_1041.md` + `HANDOFF_0816_1241.md`。
> 執行順序 = 依賴序；每步有驗證命令；review gates 標明。主上原話 verbatim 以
> master-quotes.md / HANDOFF 為準（一字不改含錯拼）。
>
> **執行狀態（2026-08-16 本 session 更新）**：Step 1-8 已由 trellis-implement
> （tre-1/tre-2）實作完成並通過全量驗證（ruff 全綠、pytest 845 passed 1 skipped、
> diff --check clean）；Step 9（spec 更新）改為**高熵寫作契約重寫**（主上裁示：
> 「You'r previous update are useless and let other AI session always misleaded. you
> bad always. …你應該改寫並擴展我的 context，變成 high entropy context」）；Step 10
> （commit）待主上確認。

## 前置

- [x] 前一 session RD-7 commit 狀態確認：RD-7 已 commit（bae5fb1）；`git_commit_msg_1/2`
      為 T08 舊 session 殘留草稿（對應 commit 28bd192/6b6081f 已在 git log）——未追蹤
      殘留，不納入本 task commit

## 執行順序

### Step 1：refine.py regex 放寬 + 變體掃描擴充（含 occurrence 收集）— ✅ tre-2 完成
- `_BMESO_TAG_RE`（refine.py:37）放寬：支援 `S-PERSON:FEMALE`（`TYPE:SUBTYPE`）、
  `BODY`（純字母自由 label）——主上最後一問 verbatim：「Can I mark NER as PERSON:FEMALE?
  / Can I mark NER as BODY (not MSRA tag?)」（HANDOFF_0816_1041.md:84-88）
- `scan_shared_context_ngrams` 擴充：「以 surface 為錨」模式——`--to 羽根田` 時，掃全書
  所有含該 surface 字串的出現，依錨語境側收集**錯切型態**（實際 token 序列）+ **occurrence
  清單**（主上裁示 B verbatim：「B. occurrence 記錄範圍 = 全書錯切出現 to make me review
  also」——每出現的 chapter/segment/該段第 k 次出現）
- 新增測試：自由 label、變體掃描（羽根/田 vs 羽根/田/先/生のこ vs 羽根/田先生…… 多型態都收）、
  occurrence 序號正確
- 驗證：`uv run ruff check trans_novel/nlp/refine.py` + 相關 pytest ✅

### Step 2：fix-nlp CLI 重造（--idx/--to/--tag/--list-new）— ✅ tre-2 完成
- `cli.py` `fix_nlp`：
  - `--idx <ch>/<stance>/<tokN>` 取代 `--chapter/--stance/--term/--token-index`
  - ner 通道：`--to <surface> --tag <label>` → 變體掃描 + occurrence 收集 → 逐型態
    dict_tags key → manual dict ner 段（`tokens/tags/surface/label/occurrences`，
    主上裁示 A/B）→ csv
  - tok/pos 通道：`--tok --split` / `--pos --tag`（zh/en；ja 報「已移除」——主上 A2-4
    verbatim：「fix-nlp --tok/--pos remove」）
  - `--list-new`：entities_noreview + nouns_noreview 待辦（console + csv，含全書錯切
    出現 reviewed=false 行）
- 移除 NER 自動推導 tok/pos 段（cli.py:1108-1121）
- 新增測試：--idx 解析、--to 變體掃描、occurrence 收集、--list-new、ja tok/pos 報錯、zh 分流
- 驗證：`uv run pytest tests/test_cli.py` ✅

### Step 3：reviewed 判定工具（nlp.json 形狀不變，主上裁示 A 案）— ✅ tre-2 完成
- `nlp/ledger.py`：reviewed 判定工具函式——依 manual dict `occurrences`
  （chapter/segment/occurrence 序號）比對 sidecar ner 條目 → 標 reviewed/noreview
  （**不寫回 nlp.json**；真書實錘 ner 條目 100% list 形狀，不新增欄位——主上裁示
  verbatim：「OK, a」）
- consumer（lexicon 拆分、--list-new）讀取時呼叫判定工具
- 新增測試：occurrences 命中 → reviewed；未命中 → noreview；多次重標結果一致
  （SSOT 在 manual dict）
- 驗證：`uv run pytest tests/test_nlp_digest.py` 相關 ✅

### Step 4：prepare-nlp --apply 增量 — ✅ tre-2 完成
- `cli.py` `prepare_nlp` 加 `--apply` flag：增量重標（只重標 manual dict 影響的章）
- 增量判定（主上 2026-08-16 補充 verbatim：「by grep term over orig text」）：
  manual dict 的 `--to`/`--term` surface 在**原始正文**（`chapters/*.json` source）
  grep → 命中章才重標；未命中章跳過
- 新增測試：--apply 只重標命中章、未變章跳過
- 驗證：`uv run pytest tests/test_cli.py` ✅

### Step 5：apply-nlp 新命令（source replace 渲染）— ✅ tre-2 完成
- `cli.py` 新命令 `apply-nlp <book> [--chapter N]`（主上 C3：「手動 + 提供 --chapter 選項
  (default all chapter)」）
- `ingest/models.py`：`Segment` 加 `source_annotated: str | None = None` + round-trip 測試
- `pipeline/runstore.py`：chapter.json Segment 層級 `source_annotated` 欄位讀寫
- 邏輯（主上裁示 2026-08-16 四連，verbatim 見 prd.md「渲染規則四連裁示」）：
  讀 manual dict reviewed 條目（有 occurrences）→ 每 occurrence → tokens-join length
  定位（tokens N-gram 匹配 → 累計 offset → 驗證 `src[off:off+len(surface)]==surface`）
  → 包完整 free label `<LABEL>surface</LABEL>`（裁示 A）→ 組裝 source_annotated；
  **abs_off 降序（由後往前）組裝**（主上指正：「Notice that, one stance may have more
  than one NER; fix one NER will cause secord NER's place to swifted」——ch10 seg56
  實錘同段 3 NER 逆向不偏移）；長 surface 優先；同段不足 k 次出現 → 跳過該 occurrence
- 新增測試：inline 正確（型態 1-4 真書案例）、完整 free label（`<PERSON:FEMALE>`）、
  非實體原樣、--chapter 單章、source 不被覆寫、occurrence 不足跳過、**同段多 NER 逆向
  組裝不偏移（ch10 seg56 三 NER 案例）**、Segment round-trip
- 驗證：`uv run pytest tests/test_cli.py` + 手動真書跑 ✅

### Step 6：lexicon 拆分 + extractor prompt 改造 — ✅ tre-2 完成
- `nlp/runner.py` `aggregate_chapter`：lexical_evidence 拆四組
  （entities/nouns × reviewed/noreview）——主上 A2-3 verbatim：「keep extractor 高频
  名词（tok+pos 聚合）for me review, prompt 只留 REVIEWED NER」
- `glossary/extractor.py` `render_nlp_annotations`：只吃 `*_reviewed`
- `pipeline/orchestrator.py` `_load_lexical_evidence`：讀四組、注入只 reviewed
- 向後相容：舊 lexical_evidence（兩組）→ 相容讀取；無 source_annotated 舊 chapter 不注入
- 新增測試：四組拆分、舊兩組相容、extractor 只吃 reviewed
- 驗證：`uv run pytest` ✅

### Step 7：analyzer_id 確認（ja）— ✅ tre-2 完成
- 確認現況 ch2 analyzer_id = 純 MTL（實錘）→ ja 維持即「orig stance + NER」語意
- zh/en 五態不動
- 無 code 改動則跳過

### Step 8：整合驗證（最後 2.2 全量）— ✅ tre-2 完成
- `uv run ruff check .` 全綠 ✅
- `uv run pytest` 全綠（845 passed 1 skipped）✅
- 真書手動走主上迴圈 1-10（prd Acceptance Criteria 全項）
- 跨層：sidecar↔chapter.json↔extractor 資料流契約檢查
- **本 session 追加（oracle 審查後 Orchestrator workflow 收斂，主上批准）**：
  `_run_nlp_annotate` 簽名統一、刪 `_resume_nlp_annotate` 內聯、`apply_nlp_annotate`
  收斂完整 workflow（ner-only 行為不變）；tre-2 check 修正 `runner.py:687` chapter-list
  契約 + `orchestrator.py:808` SimpleNamespace 殘留

### Step 9：spec 更新（Phase 3.3）— ✅ 已完成（高熵寫作契約重寫）
- flow-diagrams.md / glossary-guidelines.md：A2 案、--idx/--to/--list-new、
  prepare-nlp --apply、apply-nlp、lexicon 四組、reviewed 派生 SSOT、analyzer_id
- **高熵寫作契約（主上 verbatim 內嵌）**——主上裁示 verbatim（master-quotes §15）：
  「to use 第一性原則、對抗性審查，`geju` + `goudi` + `to_spec` 以及
  `.opencode/skills/*` proper skills + global proper skills 來更新 all SPECs and
  DESIGN / PRD of tasks, including all child tasks and meta task's DESIGN / PRD」；
  「update diff 通過語言認知學的團隊成員 review，沒有把我在 context 對話中的意圖，
  太過精減，變成 low entropy text。你應該改寫並擴展我的 context，變成 high entropy
  context」
- 本 session 已重寫：本 task 三檔（prd/design/implement）+ flow-diagrams.md 兩段
  已知限制（P0/P1a，含本 session 裁示）+ glossary-guidelines.md 引用段

### Step 10：commit（Phase 3.4）— ⏸ 待主上確認
- 準備 commit message → `./git_commit_msg` → 主上確認後執行（不可 push）
- 已準備：`git_commit_msg_3`（code commit 草稿）+ `git_commit_msg_4`（spec commit 草稿）
  ——因 spec 改為高熵重寫，commit 內容以最終 diff 為準，草稿需更新後再呈主上

## 回滾點

- Step 2 前：fix-nlp 現況可回（git stash）
- Step 5 前：chapter.json 無 source_annotated 欄位（相容）
- Step 6 前：extractor 舊 prompt 行為可回
- 每步跑 pytest，紅 → 回上一步

## 驗收對應

| 驗收 | 執行步 | 狀態 |
|---|---|---|
| --idx 三通道語法 | Step 2 | ✅ tre-2 |
| --to 變體掃描 + 自由 label | Step 1+2 | ✅ tre-2 |
| reviewed 派生不丟失 | Step 3 | ✅ tre-2 |
| prepare-nlp --apply 增量 | Step 4 | ✅ tre-2 |
| apply-nlp + source_annotated | Step 5 | ✅ tre-2 |
| lexicon 四組 + extractor 只吃 reviewed | Step 6 | ✅ tre-2 |
| analyzer_id（ja 純 MTL）| Step 7 | ✅ tre-2 |
| ruff/pytest 全綠 | Step 8 | ✅ tre-2（845 passed 1 skipped）|
| spec 高熵重寫（verbatim 內嵌）| Step 9 | ✅ 本 session |
| commit（主上確認後）| Step 10 | ⏸ 待確認 |
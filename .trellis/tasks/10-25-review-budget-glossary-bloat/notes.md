# 實作報告：review/polish 請求總帳對齊

> 任務 `10-25-review-budget-glossary-bloat`，執行日 2026-10-25。
> 對應 `implement.md` I1–I6c / V0–V7。**未 commit**（等主上確認 commit message）。

## 1. 完成狀態

| 項 | 狀態 | 內容 |
|---|---|---|
| I1 | ✅ | `Reviewer.build_messages`（`agents/reviewer.py`）；`review_result` 改呼叫它，trace/校驗不動 |
| I2 | ✅ | `review_chapter` ledger-aware 折半（`pipeline/review_workflow.py`）+ 3 個新事件 + 預算不可行前置 fail-loud |
| I3 | ✅ | `_review_chapter_characters`（複用 `char_index.select_chapter_characters` SSOT），每章子集往下傳 |
| I4 | ✅ | `review_once` 以 `GlossaryStore.terms_in` 取塊內命中子集 |
| I5 | ✅ | `Polisher.build_messages` + `_split_pieces_by_budget`（逐子批折半 + 術語命中子集） |
| I6 | ✅ | spec 四檔修訂（見 §5） |
| I6b | ✅ | `research/glossary_audit.py` + `research/glossary-audit.md`（唯讀，未改 DB） |
| I6c | ✅ | 本檔 |
| V1–V5 | ✅ | 見 §3 |
| V6（端到端） | ✅ **已實跑 ch2** | 見 §6（真實 Strata 推論，round 1 完成；round 2 進行中由主上喊停） |

## 2. 實作偏離（design 寫的 vs 實際）

1. **polisher 的改動位置**：design §5 寫「`translation.run_chapter_polish_pass` 過濾 + 折半」，
   實作改在 **`agents/polisher.py::rewrite`** 內。理由：真正的請求粒度是
   `_pack_by_budget`（`max_chars_per_batch * 2/3`）切出的子批，pipeline 層的切法不會影響
   實際請求；改在這層同時覆蓋 `translate --polish`、`run_polish` CLI、`expand`/`drill`。
   `translation.py` **零改動**（diff 可證）。
2. **事件名**：design 寫重用 `review_chunk_split`；實作改用 **`review_budget_split`**。
   理由：`review_chunk_split` 已被「JSON 畸形拆半」佔用（`review_adaptive`，欄位
   `start_index/count/left_count/right_count/reason`），同名不同義會污染事件語義。
3. **角色子集事件來源**：`review_round` 沒有 `store`，故 `_review_chapter_characters`
   收 `log_event` callable（傳 `debug.log_event`），維持 agents 不反向依賴 pipeline。
4. **折半位置**：`review_chapter` 先用既有 `pack_contiguous`（5,400 源文字元）粗分，
   再逐塊折半 → 小章（ch0/ch1）塊數與呼叫數不變。

## 3. 驗證輸出（真實執行）

```
uv run pytest tests/test_review_agent.py tests/test_review_polish.py tests/test_polisher_modes.py -q
  → 126 passed, 6 subtests passed
uv run pytest tests/ -k "review or char_index" -q
  → 221 passed, 1866 deselected
uv run pytest tests/test_review_budget.py -q
  → 8 passed
uv run pytest -q
  → 2081 passed, 12 skipped, 2 failed
      失敗僅 tests/test_glimmer_zhtw_smoke.py::test_glimmer_outputs_zhtw /
      test_strata_outputs_zhtw_from_ja，原因 = 本 shell 未設 STRATA_API_KEY（與本次改動無關）
uv run ruff check trans_novel tests
  → All checks passed
```

## 4. 修前／修後（用專案內同一渲染函式與真實 state 重算）

### 4.1 review（全書 37 章，`config.yaml` ledger=100,000，budget=95,904）

| 指標 | 修前 | 修後 |
|---|---|---|
| 審校塊數 | 121（源文 5,400 chars/塊） | **385**（3.18×） |
| 最大塊 est | **148,690**（ch2 首塊，實跑報 148,025） | **95,855** |
| 超帳塊數 | 35/37 章至少一塊超帳（僅 ch0/ch1 過） | **0** |
| 首塊 glossary 條目（ch2） | 1,117 條 / 130,022 chars | 命中子集（塊級） |
| 角色語用檔 | 書級 81 名（15,663 chars） | 章級子集（ch2 = 15 名） |

驗證方式：以真實 `ReviewService.review_chapter` + 真實 `Reviewer` + 真實
`config.yaml`/`chapters/*.json`/`glossary.db`/`regional_reference.db` 跑全書，
再對實送 `messages` 逐筆算 `estimate_messages_tokens`。

### 4.2 polish（全書）

| 指標 | 修前 | 修後 |
|---|---|---|
| 超帳子批數 | **643** | **0** |
| 最大子批 est | **175,923** | **89,000** |
| ch2 首子批 est | 119,061 | ≤ 89,000 |
| 子批總數 | — | 653 |

### 4.3 LEGACY（`llm.max_tokens` 未配置）

- review：塊邊界 = `pack_contiguous` 原結果、術語章級整池、角色書級全量 → prompt byte 等價。
- polish：`_split_pieces_by_budget` 回單一子批、術語不裁剪 → byte 等價。
- 由 `test_legacy_keeps_pack_contiguous_boundaries`、`test_legacy_single_piece_keeps_all_terms`
  與既有 221 個 review 測試（多數以 `Config` 預設＝無 ledger 運行）守住。

## 5. 改動檔案

| 檔案 | 類型 |
|---|---|
| `trans_novel/agents/reviewer.py` | `build_messages` 抽取（+41/-…） |
| `trans_novel/agents/polisher.py` | `build_messages` + `_split_pieces_by_budget` |
| `trans_novel/pipeline/review_workflow.py` | budget 折半、章級選角、塊級術語 |
| `tests/test_review_budget.py` | 新增（8 測試） |
| `.trellis/spec/backend/review-pipeline.md` | 契約列 + §6 Gotcha 改寫（LEGACY 註記保留） |
| `.trellis/spec/backend/prompts-conventions.md` | §17 擴及 review/polish |
| `.trellis/spec/backend/glossary-guidelines.md` | §10.1 注入範圍表 |
| `.trellis/spec/backend/polish-pipeline.md` | 契約列（術語與請求預算） |
| `.trellis/tasks/.../research/glossary_audit.py` / `glossary-audit.md` | 新增（唯讀審計） |

**未動**：`config.yaml`、`glossary.db`、`pipe_p2.sh`、`pipe_all.sh`、consistency/translator 路徑、
regional stage block、`pipeline/translation.py`。

## 6. V6 端到端（已實跑，真實 Strata 推論）

命令（本 shell 無真 key，用 dummy；Strata 不驗 key）：

```bash
STRATA_API_KEY=dummy uv run trans_novel review \
  "./onethree-那些年，属于我的校园女神（改写）.epub" --chapter 2
```

結果（`reviews/review-20261025-064839-835973/`）：

| 項 | 修前（10-25 03:14 run） | 修後（10-25 06:48 run） |
|---|---|---|
| 第一個請求 | **abort**：`est_input=148025 > 95,904` | 送出，est **91,902** |
| ch2 塊數 | — （死在首塊） | 3 粗塊 → **5 塊**（`review_budget_split` before=3 after=5） |
| 各塊 est | — | 91,902 / 94,556 / 95,170 / 90,636 / 77,832 |
| 塊內 glossary 條目 | 1,117（章級） | 439–615（塊級命中子集） |
| `请求总帐不足` | 1（致命） | **0** |
| 第 1 輪 | 未完成 | **完成**：230 段、49 issues、0 conflict（`review_round_finished`） |
| 第 2 輪 | 未到 | 進行中（主上喊停，SIGTERM） |
| usage | — | 16 calls / 656,721 prompt tokens |

注意：`--chapter 2` 會先用 `--chapter` 限定的工作項跑完整
Review→Fix→盲复审多輪（`review_fix_max_rounds: 2` + `review_clean_confirmations: 2`），
所以即使單章也可能跑很久（本次因主上要停而中止，非失敗）。
期間出現 `http_502` 重試（Strata 服務端抖動，重試機制正常接手）。

若要完整一輪不中斷：

```bash
STRATA_API_KEY=<key> uv run trans_novel review \
  "./onethree-那些年，属于我的校园女神（改写）.epub" --chapter 2
# 全書版（預期 385 塊）：拿掉 --chapter 2
```


## 7. 殘留風險

1. **呼叫數 3.18×**：385 塊/輪（原 121）。`review_fix_max_rounds`/盲審輪次會乘上去。
   降本槓桿 = glossary C 類瘦身（`research/glossary-audit.md` §6，另案）或調高 ledger（部署層）。
2. **章級角色子集未做 A/B 品質驗證**：reviewer 從「全書 81 名」變「章內子集」。
   語用鎖是判斷語氣違規的輔助材料；跨章一致性由 `ConsistencyChecker` + Arbiter 承擔。
   若主上要求品質對照，需另開 diff-review 實驗。
3. **ch7 級章節**（1,847 條命中 / 204,527 chars）修後仍會拆出多塊（全書 385 塊中佔比高），
   單塊 est 貼近上限（95,855 / 95,904，僅 0.05% 餘裕）——這是折半演算法的正常結果
   （達標即停），若要更多輸出餘裕需調 `CLAMP_FLOOR` 或另設 reserve。
4. **`n_ctx` 疑點**：本次量測時 Strata `/models` 回報 `n_ctx: 180000`，但 `config.yaml`
   的 ledger 註解寫「對齊 Strata n_ctx=100000」，且失敗當時 Strata 啟動訊息印
   `context 100000 tokens`。兩者不一致 → **未動任何設定**，請主上確認實際窗口後再決定
   ledger 是否調整（屬部署層，不在本任務）。
5. **`pipe_p2.sh` / `pipe_all.sh` 的 `review --qa` 仍壞**（`review` 只有 `--chapter`）。
   不在本任務範圍，但主上若要一鍵跑完仍需修（prd §遺留）。

## 8. 未解／待決

- glossary C 類（描寫性短語）判定與 retire：需另開任務 + 主上裁決（本任務只出報告）。
- `pipe_p2.sh` 腳本語意（要不要在 `translate` 之後再跑一次 `review`）：待主上確認。

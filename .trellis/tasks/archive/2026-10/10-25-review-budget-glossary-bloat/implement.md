# Implement：review/polish 請求總帳對齊

> 依 `design.md` §1–§9。順序不可跳：先建 SSOT 渲染器（I1/I4），否則估算與實送會漂移。
> 每個階段結束都要跑該階段驗證（V 編號），失敗先修再前進。

## 0. 前置

- [ ] I0 讀 spec：`spec/backend/review-pipeline.md`（全）、`prompts-conventions.md:700-760`、
      `glossary-guidelines.md:1650-1680`、`spec/backend/quality-guidelines.md`
- [ ] I0b 記錄基線：跑 `V0` 存檔（修前 est 對照，見下）

## 1. Reviewer 單一渲染器

- [ ] I1 `agents/reviewer.py`：抽 `Reviewer.build_messages(...)`（`@classmethod` 或
      `@staticmethod`；需 `src/tgt` 與 regional 參數）。內容 = 現 `review_result:83-101`
      的渲染段原樣搬移，**輸出 messages 與現況 byte-identical**。
- [ ] I1b `review_result` 改呼叫 `build_messages`，其餘（trace / complete / 校驗）不動。
- [ ] I1c `_with_regional_system` / `_with_regional_terms` 的呼叫位置搬到
      `build_messages` 內，確保「估算與實送同時包含 regional」。
- 驗證 **V1**：`uv run pytest tests/test_review_agent.py tests/test_review_polish.py`
      全綠（此階段 prompt 應完全不變）。

## 2. Review 切塊預算

- [ ] I2 `pipeline/review_workflow.py` `review_chapter`：
      `ledger = self._runtime.config.llm.max_tokens`；
      `ledger is None` → 走現行 `pack_contiguous` 後直接使用（LEGACY，零行為變化）。
- [ ] I2b ledger 已配置 → `budget_tokens = input_budget_for(ledger, CLAMP_FLOOR)`
      （`ValueError` 記 `review_budget_invalid` 後原樣拋，對齊
      `consistency.py:119-125` 的既有處理形狀）。
- [ ] I2c 預算不可行守衛：先渲染「最小塊」（單段）判斷 system+regional 常數是否已超
      budget → 是則記 `review_budget_impossible` 並 fail-loud，**在任何 LLM 呼叫前**。
- [ ] I2d 對每個 coarse 塊呼叫
      `split_batch_by_budget(ck, render_cb, budget_tokens, item_label="審校塊")`；
      `render_cb` 用 I1 的 `build_messages` 取 `(system, user)`。
- [ ] I2e 事件：`review_chunk_split`（`before/after/blocks`，僅在塊數增加時）、
      `review_chunk_budget`（每最終塊送出前，見 design §3 欄位表）。
- [ ] I2f `chunk_base` / `on_chunk_finished` / `chunk_id` 計算維持以**最終塊**為準
      （`base` 累加改成 final 塊長度序列，不得沿用 coarse 累加）。
- 驗證 **V2**：`uv run pytest tests/ -k "review"` 全綠。

## 3. 章級 character 子集

- [ ] I3 `review_round` 迴圈內每章呼叫 `select_chapter_characters(...)`，把子集傳給
      `review_chapter(characters=...)`。`characters is None` → 維持傳 None（不觸發選角）。
- 驗證 **V3**：`uv run pytest tests/ -k "char_index or review"` 全綠；抽查事件
      `chapter_char_index_*` 與 `review_started` 仍在。

## 4. 逐 chunk 術語過濾

- [ ] I4 `review_once` 內以 `GlossaryStore.terms_in(terms, "\n".join(srcs))` 取子集，
      傳給 `reviewer.review_result(...)`（與 I1 的 build_messages 參數一致）。
- 驗證 **V4**：單元測試（新增 `tests/test_review_budget.py`，風格照
      `tests/test_consistency_budget.py`）覆蓋：
      1. 命中子集注入（命中在場、未命中不在場）
      2. 超預算折半後每塊 est ≤ budget
      3. 單段仍超 budget → `ValueError` 且事件 `review_chunk_budget_impossible`
      4. ledger=None → 塊邊界與現行 `pack_contiguous` 完全一致（回歸鎖）
      5. `build_messages` 的 est 與實際送出 messages 長度一致（防漂移守）

> 專案規則：只為**確定性邏輯**寫測試；不為 prompt 模板新增 byte 斷言測試檔。
> 上述 5 點皆為確定性邏輯（切塊/過濾/事件），符合規則。

## 5. Polisher

- [ ] I5 `agents/polisher.py`：抽 `build_messages(mode, targets, sources, glossary_terms,
      style, characters, speakers, statuses, corrective=None)`，
      `_rewrite_once` 改用它（輸出 byte-identical）。
- [ ] I5b `translation.run_chapter_polish_pass`：子批過濾 `terms_in`；
      再對子批做 §2 同口徑 render-aware 折半（沿用 `polish_recovered` /
      `polish_deferred` 事件語意，折半過程記 `polish_batch_split` metadata）。
- [ ] I5c 折半後仍失敗 → 既有 `polish_deferred` 路徑不變（不新增拋出行為）。
- 驗證 **V5**：`uv run pytest tests/test_polisher_modes.py tests/test_review_polish.py
      tests/test_polish_run_store.py` 全綠。

## 6. Spec 與報告

- [ ] I6 依 design §6 改三份 spec（LEGACY 段保留、加否證證據與 file:line）
- [ ] I6b R6 glossary 審計：寫 `research/glossary-audit.md`
      （可重跑腳本放 `research/glossary_audit.py`，只讀 `glossary.db`），
      內容照 prd R6 五項量測；**不刪不改 DB**。
- [ ] I6c 實作報告：寫入 `notes.md` —— 修前/修後 est 對照（V0 vs V6）、
      塊數變化、被修改的測試斷言清單與理由。

## 7. 全量驗證

- **V6**（驗收主證，需真的跑，不可只跑測試）：

```bash
cd /Users/cnliu/project_cn/github.work.wenyi
# 1) 觸發指令不再 abort（長跑，先備份 reviews/）
timeout 0 uv run trans_novel review "./onethree-那些年，属于我的校园女神（改写）.epub"
# 期待：stdout 有「Agent 审校完成」；exit code 0
# 2) 失敗簽名消失
grep -c "请求总帐不足" "state/那些年_属于我的校园女神_改写/events.jsonl"   # 修後新增段應為 0
# 3) 每塊預算 ≤ 95904
python3 - <<'EOF'
import json
mx=0
for line in open("state/那些年_属于我的校园女神_改写/events.jsonl", encoding="utf-8"):
    e=json.loads(line)
    if e.get("event")=="review_chunk_budget":
        mx=max(mx,e["est_tokens"])
print("max est_tokens =", mx, "budget = 95904")
EOF
# 4) 回歸
uv run pytest -q
uv run ruff check trans_novel
```

- [ ] V6 全數符合 prd §驗收 1–6
- [ ] V7 `git diff --stat` 確認只動 design §8 列出的 7 檔 + 新增 2 測試/研究檔；
      出現其他檔即為越界，回退該檔

## 8. Rollback 點

| 階段 | 回退方式 |
|---|---|
| I1–I2 任一驗證失敗 | `git restore trans_novel/agents/reviewer.py trans_novel/pipeline/review_workflow.py` |
| I3–I4 失敗 | 同上 + 保留已在 `tests/test_review_budget.py` 的測試（測試可先於實作存在） |
| I5 失敗 | `git restore trans_novel/agents/polisher.py trans_novel/pipeline/translation.py` |
| V6 端到端失敗 | 四檔全回退；spec 已改部分一併回退（spec 不得先於程式定案） |

## 9. 不做

- 不動 `pipe_p2.sh` / `pipe_all.sh` 的 `--qa`（prd §遺留，另案）
- 不改 `llm.max_tokens` / regional stage block / glossary.db
- 不改 consistency / translator 路徑

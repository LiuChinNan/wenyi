# T04 執行計畫 — HanLP EOS 句子邊界投影（implement.md）

> Task: `08-10-T04-nlp-sentence-split`。設計依據：`design.md`（v1，含 gate
> 閉合 + spike 結果）+ 勘察報告（explorer exp-1）+ HanLP 文檔查證
> （librarian lib-1）。實作前必讀：prd.md → design.md → 本檔。

## 目標一句話

讓 HanLP runner 對每個 segment source 產生 EOS 句子邊界，作為 sidecar
**可選投影欄位** `segments[].sentences` 寫入（寫入者僅 runner，v12 硬契約①），
並把 EOS 身份納入 `analyzer_id` 複合字串（EOS 變更 → 舊 sidecar 自動失效）。

## 不做（Out of Scope，違者 = 設計違約）

- ✗ 不改 `ingest/segmenter.py`（Document segments 結構 / text_index /
  segment_index 語意完全不動）
- ✗ 不涉及版本遞增——**schema_version 已移除（T05，2026-08-13）**，sidecar 現行無版本欄位；`sentences` 為可選欄位
- ✗ 不改 `runstore.py` 校驗邏輯（**兩項校驗**：source_digest + analyzer_id，既有即覆蓋）
- ✗ 不改 corrections / refine.py / orchestrator.py / translator（消費端 T08 另行）
- ✗ 不設計「EOS 重切 segments」路線（引爆全書重譯 + corrections 靜默失效）

## 執行 Checklist

### Step 1：runner.py EOS 載入 + 投影寫入（trans_novel/nlp/runner.py）

- [ ] `_EOS_MODELS` 加 ja 鍵：`{"zh": "UD_CTB_EOS_MUL", "ja": "UD_CTB_EOS_MUL"}`
  （設計 §2.1 gate 閉合：多語模型涵蓋日文，spike 通過）
- [ ] `eos_model_name`（runner.py:172-183）：ja 不再回 None；白名單
  `_KNOWN_EOS_MODELS` 校驗維持（zh/ja 皆回 UD_CTB_EOS_MUL）
- [ ] EOS pipe lazy load：沿用 `_PIPE_CACHE` 模式（runner.py:185-203 對照），
  cache key 含 eos 身份（防 `_PIPE_CACHE` dictionary 污染，meta design 風險 6）；
  EOS 停用 → 不載入（零成本）
- [ ] 投影寫入：對每 segment source 呼叫
  `NgramSentenceBoundaryDetector.predict(source)`（hanlp
  components/eos/ngram.py:191-242，字符級不需先 tokenize）→
  寫 `segments[].sentences`
- [ ] **保真守則**：`"".join(sentences) == source` 才寫入；不符 → 不寫該段
  （防無效句界，design §5）
- [ ] **降級不中斷**：模型載入失敗 / predict raise / 輸出空 → 記 warning，
  該段不寫 `sentences`，管線不中斷（Agent 契約精神）
- [ ] `analyzer_id` 複合化（runner.py:78-91 `analyzer_id_for` + :157-165
  property）：EOS 啟用 → `"<mtl>|eos:<eos_model>"`；EOS 停用 → `"<mtl>"`
  （**與現況 byte 相同**，向後相容既有 sidecar）

### Step 2：測試更新與新增（tests/test_nlp.py）

- [ ] 更新 `test_token_eos_yes_ja_no_eos_model`（:642-658）→ ja 使用
  `UD_CTB_EOS_MUL` 多語模型（語意反轉：ja 有模型）
- [ ] 新增（V1 契約測試，mock 不跑真模型）：
  - analyzer_id 複合：停用 → `<mtl>` byte 相同；啟用 → `<mtl>|eos:UD_CTB_EOS_MUL`
  - `nlp_chapter_is_valid` 對 analyzer_id 變更判無效（fake runner）
  - sidecar 寫入：啟用 → `sentences` 寫入（mock predict 固定輸出）；
    停用/失敗 → 無 `sentences` 欄位，其餘欄位與現況相同
  - fallback：predict raise → 不中斷、不寫欄位
  - 舊 sidecar（無 sentences）→ `nlp_chapter_is_valid` 仍有效
  - 保真：join(sentences) != source → 不寫該段

### Step 3：config 樣例註釋（可選）

- [ ] `config.yaml:58` `token_eos` 註釋「T04 載入/句界」→ 已落地語意
  （若需微調，最小改動）

### Step 4：驗證

- [ ] `uv run pytest tests/test_nlp.py -q` 全綠
- [ ] `uv run pytest -q` 全綠（無回歸——EOS 停用路徑 byte 相同）
- [ ] `uv run ruff check .` 全綠
- [ ] 真模型 smoke（可選，模型已緩存）：`uv run python -c` 對 sample 章節
  predict 確認 `sentences` 寫入

### Step 5：spec 更新（Phase 3.3）

- [ ] `.trellis/spec/backend/flow-diagrams.md`：sidecar 加 `sentences` 可選欄位
  段 + analyzer_id 複合說明（token_eos 段已校準）
- [ ] 若 T04 prd 有「遞增 NLP_SCHEMA_VERSION」殘留 → 標 DEPRECATED
  （design §3.1 契約決策 + T05 schema_version 移除取代）

## 驗證命令速查

```bash
uv run pytest tests/test_nlp.py -q
uv run pytest -q
uv run ruff check .
```

## 風險 / 回滾點

| 風險 | 緩解 | 回滾 |
|---|---|---|
| EOS 品質差（過度切句） | 投影不落 Document；消費端選用 | 關 token_eos → analyzer_id 回 `<mtl>` → 舊 sidecar 恢復有效 |
| ja 標點缺漏 | spike 已驗證（missing NONE） | ja fallback（不寫 sentences） |
| 保真違反 | join==source 守則，不符不寫 | 重跑 prepare-nlp |
| analyzer_id 複合誤破壞既有 sidecar | 停用時 byte 相同（測試覆蓋） | 無（停用即恢復） |
| `_PIPE_CACHE` 污染 | cache key 含 eos 身份 | 進程重啟 |

## 交接

- 消費端契約（review-nlp `--sentence` 細分）→ T08，本任務只定 sidecar
  投影契約，不實作消費端。

# Design — 行內編者註記層 editor notes（preset 驅動）

## 0. 命名與命名空間

- 功能統一稱 **editor notes（編者註）**，識別符 `editor_notes`。
- 既有 `pipeline/annotations.py` + `agents/annotation_aligner.py` 是 **A2 源文註釋定位**，語義不同。新代碼用 `editor_notes` 前綴檔名，互不依賴。

## 1. 資料模型

```python
# trans_novel/agents/editor_notes.py
class EditorNote(BaseModel):
    kind: str        # "lang_teaching" | "r18_supplement"；SSOT = preset registry 的 kind 白名單
    preset: str      # 產生來源 preset key（registry key，供追溯與按 kind 幂等替換）
    at: str          # 觸發位置："segment_end"（首版唯一合法值）
    quote: str       # 原文短引例；必須為 segment.source 字面子串（閘1）
    text: str        # 註記正文（繁中，編輯聲音第三人稱）；不設長度上限
```

- 存 `Segment.meta["editor_notes"]: list[dict]`；`meta` 已隨 chapters JSON 序列化，零遷移、斷點續跑天然支援。
- 校驗三閘（比照 `analyzer.normalize_chapter_evidence` 先例）：
  1. **source 命中**：`quote` ∈ `segment.source` 字面子串（防捏造）；
  2. **控制字符**：`quote`/`text` 掃控制字符（防注入）；
  3. **schema 白名單**：kind ∈ registry 白名單、preset ∈ registry、欄位白名單，越權丟棄。

## 2. Preset Registry（code SSOT）

```python
# trans_novel/agents/editor_notes.py
@dataclass(frozen=True)
class EditorNotePreset:
    key: str               # "preset_translator_master"
    kind: str              # 輸出 kind；preset:kind 為 1:1（冪等替換的鍵）
    persona_clause: str    # master persona 身份句（就地替換進 prompt 身份段，禁前置）
    action_clause: str     # 「using skills to do XXX action」的技能/動作描述
    marker_label: str      # 渲染標籤：txt 段尾前綴（epub 腳注前綴共用）

EDITOR_NOTE_PRESETS: dict[str, EditorNotePreset] = {
    "preset_translator_master": EditorNotePreset(
        key="preset_translator_master", kind="lang_teaching",
        persona_clause="守序中立陣營的資深$src_label文學翻譯教授與日本語教育（語法教學法）專家",
        action_clause="使用第一性原則、對抗性審查、思維鍊推理，為日語初學讀者撰寫語文教學註記（語法/慣用/文字遊戲/語用構式，含原文引例）",
        marker_label="編注",
    ),
    "preset_R18_female_master": EditorNotePreset(
        key="preset_R18_female_master", kind="r18_supplement",
        persona_clause="守序中立陣營的性社會學教授、兩性心理學教授與資深R-18女性情色文學編輯",
        action_clause="使用第一性原則、對抗性審查、思維鍊推理，為 R-18 場景撰寫女性生理/心理反應補充註記（僅註記層，永不建議改動正文）",
        marker_label="編補",
    ),
}
```

- 擴展協議：新增 preset = registry 加一條 + config 加一行。kind 必須唯一（重複 kind 於 import 時 fail-loud）。
- persona 句式沿用 `prompts.py` 既有身份段風格（守序中立陣營 + 教授/資深編輯 + 第一性原則句式）；`$src_label`/`$tgt_label` 照既有占位注入，身份句**就地替換、禁前置**（prompts-conventions §persona 契約）。

## 3. 配置（config.py）

```yaml
language:
  editor_notes: yes          # yes|no 總閘（fail-loud 校驗，模式同 emotion_gain）
  editor_presets:            # 分閘；未列出的 preset 預設 off；值僅限 yes/no
    preset_translator_master: yes
    preset_R18_female_master: yes
```

- `Config.language` 讀取：`editor_notes` 布林；`editor_presets` 逐 key 校驗——**未註冊 key 或非法值 → ValueError fail-loud**（對抗性審查第 1 點：防拼錯靜默失效）。
- `enabled_editor_note_kinds() -> frozenset[str]`：總閘 off → 空集；否則啟用 preset 的 kind 聯集。全鏈唯一取用點。

## 4. 產生流程（候選點觸發）

```
逐章（章末持久化）：
  1. 偵測批（cheap tier, json_mode）：送 source + 定稿 target，回傳每段候選 kind 列表
     （候選範圍 = 當前啟用 kinds；空=跳過）。
  2. 生成批（strong tier, json_mode）：候選按 kind 分組，每（batch, kind）一次呼叫；
     prompt 身份段 = 該 preset 的 persona_clause + action_clause（宣導「僅註記層，
     不改正文」，防 persona 越權輸出正文改寫——對抗性審查：persona 未約束會輸出改寫建議汙染 text 欄）。
  3. 三閘校驗 → 寫入 segment.meta["editor_notes"] → 章末持久化。
  4. 冪等：替換 meta 中 kind ∈ 本輪啟用 kinds 的既有註記；不在啟用集的 kind 保留
     （prd 驗收 6）；`_ask_json` 失敗 → 記事件、跳過該章，不中斷管線。
```

- prompt 新增於 `agents/prompts.py`（靜態文案 + 占位注入，遵循 safe_substitute 不遞歸、JSON 花括號禁注占位 gotcha）。**不寫 prompt 專用單元測試**（調度硬約束）。

## 5. Pipeline 掛點與 CLI

- **主流程 hook**：orchestrator `run_review` 完成後、`run_assemble` 前，config 啟用時自動跑；`measure_stage_call` 計時 + 事件慣例。
- **獨立指令**：`trans-novel editor-notes`（面板「主要流程」，prepare-nlp 模式：可單獨執行/重跑，帶 `--chapter` 可選參數做單章迭代）。
- 兩入口共用同一個 `pipeline/editor_notes_run.py` run 函數（單一 SSOT，禁止兩套實現）。

## 6. 渲染（assemble）

新檔 `assemble/editor_notes_render.py`，純函數、postprocess 之後、只讀不改 `target`：

- 過濾：當前 `enabled_editor_note_kinds()` 之外的一律不渲染（prd 驗收 3）；總閘 off 全跳。
- **epub**：段尾 `<sup><a epub:type="noteref" href="#fn-N">〔編N〕</a></sup>`；章末 `<aside epub:type="footnote">` 區塊。模板回填與章節重建兩路徑共用 helper；注入失敗降級段尾行內文字並記事件。
- **txt**：段尾 `〔{marker_label}：{text}〕`（lang_teaching→「編注」、r18_supplement→「編補」）；bilingual 只掛譯文側。
- about 頁前可選「編者註說明」段（預設開）。

## 7. 相容性與回滾

- 全部新狀態在 `meta` dict 內；舊 state 無此鍵 = 關閉語義，零遷移。
- 回滾：`editor_notes: no` → hook 與指令 no-op、渲染全跳過；代碼回滾不影響既有 state。

## 8. 風險表

| 風險 | 定價 | 緩解 |
|---|---|---|
| preset key 拼錯靜默失效 | high（曾實證類似事故類型） | config fail-loud 校驗 |
| persona 越權輸出正文改寫建議汙染 text 欄 | MED | action_clause 明令「僅註記層」+ 三閘白名單 |
| 偵測批誤報/漏報 | MED | 覆蓋品質靠實書抽驗章，不靠測試 |
| epub 模板回填插入點脆弱 | MED | 降級路徑（段尾行內）兜底 + 事件 |
| R18 生成被 provider 拒 | MED | `_ask_json` 回退；註記缺失不致命 |
| hook 自動跑的靜默 LLM 成本 | low | 總閘 off 為預設；事件記錄 stage 呼叫量 |

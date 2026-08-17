# Design — 句子切分器：EOS 模型與 repo SENT_SPLIT 分流

> **[DEPRECATED by 2026-08-17 主上裁示：移除段內切句]** —— 本設計全部
> 決策（D1 三態分流、D2 保真、D3 EOS 降級語意）已退役：`token_eos` 移除、
> EOS 模型整棵退役、`segments[].sentences = [source]`。見
> `.trellis/tasks/08-17-nlp-util-grep-context/prd.md`。僅保留決策軌跡。

## 決策紀錄

### D1: 三態分流表（主上裁示，SSOT）

| token_eos | ja | zh/en | analyzer_id eos 段 |
|---|---|---|---|
| `auto`（預設） | regex `_SENT_SPLIT` | HanLP EOS 模型 | ja: 無（byte 相容）；zh/en: 有 |
| `yes` | HanLP EOS 模型 | HanLP EOS 模型 | 有（現況） |
| `no` | regex `_SENT_SPLIT` | regex `_SENT_SPLIT` | 無 |

### D2: 「用 EOS 模型」判定 = `_uses_eos_model()`（單一 SSOT）

```python
def _uses_eos_model(self) -> bool:
    """此模式句子切分是否用 HanLP EOS 模型（yes 全語言；auto 僅 zh/en）。"""
    if self._nlp_config is None or self._nlp_config.token_eos == "no":
        return False
    if self._nlp_config.token_eos == "yes":
        return True
    return self.source_lang != "ja"  # auto：ja → regex
```

- `eos_enabled` property → 委託 `_uses_eos_model()`（名稱保留，語意「EOS 模型模式」）。
- `_eos_model_name_for(lang, config)`：`token_eos != "yes"` 檢查改為「非 EOS 模型模式 → None」——但 module 函數無 runner 實例/語言分流需要 lang 參數：`token_eos == "auto" and lang == "ja"` → None。即 `_eos_model_name_for` 內建分流：
  ```python
  if nlp_config is None or nlp_config.token_eos == "no": return None
  if nlp_config.token_eos == "auto" and lang == "ja": return None
  # yes 或 auto+zh/en → 回傳模型名
  ```
- `analyzer_id` / `analyzer_id_for`：**邏輯零改動**——`eos_enabled`（property）與 `_eos_model_name_for`（module）語意改對後自動分流。

### D3: `_sentence_projection` 雙路徑

- EOS 模型模式（`_uses_eos_model()` True）：**現況完全不動**（`\u3000` → `\x01` 保護、predict、還原、保真守則 join == source 才寫）。
- regex 模式：`{"sentences": [s for s in _SENT_SPLIT.split(source) if s]}`。
  - lookbehind 切在標點後 → 分隔符保留 → join == source **天然成立**（無需保真檢查）。
  - `re.split` 尾空串（`"a。"` → `["a。", ""]`）→ 過濾。
  - `\u3000` 落在句首保留（regex 不吞空白）；`…` 是句界標點（pattern 含 `…`）→ L4 語氣單位語意保留（layout-clues-reflow.md §2.1）。
  - 空段/空白段 → `{}`（不產，同現況）。
  - 無標點長句 → 單句（與 EOS 模型行為一致，實測）。

### D4: 舊書補 sentences（regex 模式限定）

- **只對 regex 模式**（`_uses_eos_model()` False）要求 sidecar sentences 完整性：
  - sidecar 有效（analyzer_id + source_digest 匹配）但任一段缺 `sentences` → 不跳過 → 重標補。
  - 理由：regex 永不失敗，缺 sentences = 舊版產物（EOS 從未啟用時代），補上無成本風險。
- EOS 模型模式（True）：**不加此條件**——現況降級語意保留（模型載入失敗 → 不產 → analyzer_id 無 eos 段 → 下次重跑自動重標，現況行為）。
  - 且 yes/auto-zh-en 的 analyzer_id 含 eos 段 → 舊 sidecar（無 eos 段）已判無效自動重標，D4 多餘。
- 落點：`run_document` 跳過判斷前補查（runner 側，store 契約不動）。

### D5: config 語意更新

- `token_eos` 欄位名/值集合/現值（auto）**全不動**。
- docstring / config.yaml 註解更新三態分流說明（D1 表）。
- 行為變更注意：auto 的 zh/en 從「不產 sentences」→「EOS 模型產」；auto 的 ja 從「不產」→「regex 產」。**auto 現在全語言都產 sentences**（ja 靠 D4 補，zh/en 靠 analyzer_id eos 段驅動重標）。

### D6: sentences 不進 nlp_digest

- `_annotation_payload`（digest.py）只取 tok/pos/ner——**不改**。
- auto+ja：analyzer_id byte 相容 → digest 不變 → 不重譯 ✓。
- auto+zh-en / yes：analyzer_id 附 eos 段（現況語意）→ 新書自然，舊書一次性重標+局部重譯（zh/en 目前無既有書，安全）。

## 資料流

```
prepare-nlp → run_document
  ├─ nlp_chapter_is_valid(analyzer_id, chapter)
  │     └─ regex 模式且 sidecar 缺 sentences → 不跳過（重標補）
  ├─ parse_segment(source)          → tok/pos/ner（HanLP MTL，不動）
  └─ _sentence_projection(source)
        ├─ EOS 模型模式 → HanLP 路徑（現況，\u3000 保護 + 保真守則）
        └─ regex 模式   → _SENT_SPLIT.split（保真天然成立）
```

## 相容性

| 面向 | 影響 |
|---|---|
| auto+ja 既有 sidecar（無 sentences） | analyzer_id byte 相容 → 不失效；重跑時 D4 補 sentences |
| chapter.json `meta.nlp_digest`（ja） | 不變 → 不重譯 |
| yes 模式（zh/en 測試） | 行為不變（EOS 模型 + eos 段） |
| config 檔案 | 欄位不變，僅註解 |
| digest.py / refine.py / orchestrator 消費端 | 零改動 |

## 風險

1. **auto 語意變更**：auto 從「不產 sentences」→「全語言產」。ja 靠 D4 補；zh/en 靠 eos 段重標。zh/en 若有既有書 → 一次性重標+局部重譯（現無此案例）。
2. **regex 切句邊界**：與 EOS 模型不同（規則可預期，非模型語意）——主上裁示接受。
3. **EOS 模型降級（zh/en）**：載入失敗 → 不產 + 無 eos 段 → 每次重跑重標（現況語意，可接受）。

## 驗證

1. `uv run pytest tests/test_nlp.py tests/test_nlp_digest.py tests/test_config.py -x -q`
2. `uv run pytest -x -q`
3. 真書（ja）實測：重跑 prepare-nlp → sentences 全產、join == source 100%、analyzer_id 無 eos 段、digest 不變
4. 快速驗證 auto+zh：`_uses_eos_model()` True、`_eos_model_name_for("zh", cfg)` 回傳 UD_CTB_EOS_MUL（單元測試）
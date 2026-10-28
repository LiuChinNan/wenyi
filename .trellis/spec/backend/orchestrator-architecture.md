# Orchestrator 薄協調器架構契約（2026-08-31）

> 2026-08-31 主上定案：`orchestrator.py` 是**薄協調器**（<500 行），
> 領域邏輯歸各 domain service。本文件記錄本次重構的架構契約與常見錯誤。

---

## 1. 薄協調器原則

**設計決策**：orchestrator 只做流程編排（steps 路由、鎖作用域、metrics 包裹、
progress 轉發），不做領域邏輯。領域邏輯必須下推到對應 service。

- `orchestrator.py` 目標 **<500 行**（現行 501 行）
- **`notes` 是 `ALL_STEPS` 一級 step**（2026-10-29）：位於 translate 之後、review
  之前；`run_all` 依 `config.editor_notes` 決定是否加入。註記只依賴定稿譯文，
  **不得**再以「review 後 hook」的形式隱式觸發（會讓註記白等整輪審校）。
- 任何新增領域邏輯 → 先問「這該歸哪個 service？」，不直接寫進 orchestrator
- orchestrator 不直接依賴 `agents` / `ingest` / `glossary` / `assemble` / `ThreadPoolExecutor`
  （`tests/test_architecture_boundaries.py` 守門）

### 領域服務所有權

| Service | 檔案 | 擁有邏輯 |
|---------|------|----------|
| `PreparationService` | `pipeline/preparation.py` | NLP 標註（`resolve_ner_dict_state`、`run_nlp_annotate`、`apply_nlp_annotate`）、詞彙證據（`load_lexical_evidence`）、`sample_text`（`source_annotated` 優先） |
| `TranslationService` | `pipeline/translation.py` | 正文翻譯、術語抽取、`nlp_digest_map`（per-segment 戳記）、`dict_state_fn` 注入 |
| `ReviewService` | `pipeline/review_workflow.py` | Review 狀態機、consistency QA、backtranslate sample |
| `UnderstandingService` | `pipeline/understanding.py` | 角色分析、bible reconcile、R6 口癖/敬語判定（`is_speech_mark` 已合併至 `glossary/store.py` SSOT，understanding 只 import） |
| `AnnotationService` | `pipeline/annotations.py` | 標註對齊、回寫 |
| `AssemblyService` / `ReportService` | `pipeline/finalization.py` | 成稿匯出、報告 |
| `EditorNotesService` | `pipeline/editor_notes_run.py` | 編者註記層（偵測/生成/三閘/落盤、章級 wave 併發） |
| `PipelineRuntime` | `pipeline/runtime.py` | 跨切面（LLM client、metrics、punctuation_enabled） |

---

## 2. dict_state_fn 注入模式

**問題**：`TranslationService.nlp_digest_map` 需要 `resolve_ner_dict_state`
（在 `PreparationService`），但 TranslationService 不直接依賴 PreparationService。

**解決方案**：orchestrator 在鎖內注入 `dict_state_fn`：

```python
# orchestrator.py（_run_locked 內）
self._translation.dict_state_fn = self._preparation.resolve_ner_dict_state
self._translation.digest_fn = lambda ch: self._translation.nlp_digest_map(store, ch)
```

```python
# translation.py
def __init__(self, runtime, annotations):
    ...
    self.dict_state_fn: Callable[[RunStore], tuple] | None = None

def nlp_digest_map(self, store, chapter):
    if self.dict_state_fn is None:
        return None
    _, _, _, dict_identity, _ = self.dict_state_fn(store)
    ...
```

**契約**：
- `dict_state_fn` 為 `None` → `nlp_digest_map` 回傳 `None`（不做戳記校驗，既有行為）
- orchestrator 負責注入；TranslationService 不直接 import PreparationService
- 測試中 mock 目標跟著新 owner 走：`patch("trans_novel.pipeline.preparation.HanLPRunner", StubRunner)`
  （不再 patch `orchestrator.HanLPRunner`）

---

## 3. Config 淺拷貝模式（P2-1）

**問題**：`config.py` 讀取 config 時直接引用 `t.get("options")`，
調用方的 dict 被原地修改（mutation leak）。

**修復**：
```python
# 錯（P2-1 前）
options = t.get("options") or {}

# 對（P2-1 後）
options = dict(t.get("options") or {})  # 淺拷貝，防調用方輸入被原地修改
```

**規則**：config 讀取函數必須是**純函數**——不修改調用方傳入的 dict。
任何 `t.get("options")` 都要 `dict(...)` 淺拷貝。

### 常見錯誤：ad-hoc 腳本用 `Config()` 預設值（2026-10-27 實測）

**症狀**：一次性驗證腳本（如 task research/`step4_run.py`）自建
`Config(source_lang=..., target_lang=...)`，LLM 欄全部吃 pydantic 預設
（provider=`deepseek`）→ 實跑時 `RuntimeError: 未设置环境变量
DEEPSEEK_API_KEY`，與 repo `config.yaml` 的 strata 設定無關。

**規則**：腳本要拿「現行專案設定＋僅覆寫个别欄位」，必須
```python
base = Config.load("config.yaml")          # provider/tiers/base_url 全從 repo 設定
cfg = base.model_copy(update={"emotion_gain": profile, "target_lang": "zh_TW"})
```
（`model_copy` 淺拷貝即可：覆寫的是標量欄，不共享被改的 mutable。）
直接 `Config(...)` 只在「刻意要全預設」的離線測試裡用。

---

## 4. SSOT 重複函數移除（P3-2 + Phase 2）

| 重複項 | SSOT 位置 | 移除位置 |
|---------|-----------|----------|
| `_LANG_ALIASES` / `_normalize_lang` | `pipeline/language.py`（`normalize_lang`） | `orchestrator.py` 內的重複定義 |
| `_resume_batches` | `pipeline/translation.py`（模組級 `_resume_batches`） | `orchestrator.py` 內的重複定義 |
| `is_speech_mark` | `glossary/store.py`（`is_speech_mark`，09-05-speech-marker-ssot 合併後 SSOT） | `orchestrator.py` 內的重複定義 + `pipeline/understanding.py` 的本地表（`_SPEECH_MARK_PRONOUNS`/`_SPEECH_MARK_SUFFIXES`）已刪除，改 import |
| `_pack_contiguous` | `TranslationService._pack_contiguous` | `orchestrator.py` 內的 deprecated 重複 |

**規則**：orchestrator 不自己實作已有 SSOT 的函數；一律 import 或呼叫
已有實作。新增函數前先 grep 全倉確認無重複。

---

## 5. 測試 mock patch 目標跟隨規則

**常見錯誤**：方法從 `Orchestrator` 移到 `PreparationService` 後，
測試仍 patch `trans_novel.pipeline.orchestrator.HanLPRunner` →
`AttributeError: module 'trans_novel.pipeline.orchestrator' does not have the attribute 'HanLPRunner'`。

**規則**：方法搬家後，所有 `patch("...orchestrator.X", Fake)` 必須改 patch
新 owner 模組：`patch("trans_novel.pipeline.preparation.HanLPRunner", Fake)`。
方法調用點也要從 `orch.method()` 改成 `orch._preparation.method()`。

**實證**（`tests/test_nlp.py`，2026-08-31 修復）：
- `patch("trans_novel.pipeline.orchestrator.HanLPRunner", StubRunner)` →
  `patch("trans_novel.pipeline.preparation.HanLPRunner", StubRunner)`
- `orch.apply_nlp_annotate(store)` → `orch._preparation.apply_nlp_annotate(store)`
- `Orchestrator(...)._run_nlp_annotate(...)` → `Orchestrator(...)._preparation.run_nlp_annotate(...)`

---

## 6. 死碼移除清單

| 死碼 | 位置 | 原因 |
|------|------|------|
| `_punctuation_enabled()` | `orchestrator.py` | 與 `runtime.punctuation_enabled()` 重複（P3-2） |
| `_BatchResult` dataclass | `orchestrator.py` | 定義但從未使用 |
| `unused/` 目錄 | 倉根 | gitignore 收錄（P2-4） |

---

## 7. 驗收

```bash
# 行數
wc -l trans_novel/pipeline/orchestrator.py   # 目標 <500（現行 501）

# 架構邊界守門
uv run pytest tests/test_architecture_boundaries.py -q

# 全量
uv run pytest -q --ignore=tests/test_docx.py
uv run ruff check trans_novel/ tests/
```

**驗收標準**：
- `orchestrator.py` < 500 行
- `test_architecture_boundaries.py` 全綠（orchestrator 不直接依賴 agents/ingest/glossary/assemble/ThreadPoolExecutor）
- 全量 pytest 全綠
- ruff 全綠

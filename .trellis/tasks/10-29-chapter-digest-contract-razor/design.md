# Design: 章節摘要 prompt 收斂——單一 digest 契約

## 邊界

改動面：`agents/prompts.py`（digest 規格片段＋常數）、`agents/synopsis.py`（B 吃同一契約）、
`agents/analyzer.py`（截斷吃常數）、`pipeline/runstore.py`（雜湊改名）、
`pipeline/understanding.py`（三處 fallback 標記）、`pipeline/editor_notes_run.py`（窗常數）。
不動：digest 消費端行為、三閘、fingerprint 語義、editor-notes preset。

## 契約（單一 SSOT）

```python
# prompts.py（module 級）
DIGEST_MAX_CHARS = 400          # 唯一長度來源：A 文案、B 文案、analyzer 截斷、B 輸出截斷
_DIGEST_SPEC = (                # 唯一內容契約：情節推進＋人物處境＋per-pair 進度＋衣著/道具
    "交代本章關鍵情節推進、登場人物及其處境、重要信息或轉折，去除細枝末節，"
    "須具 high entropy、有鑑別度、能分辨本章與本書其他章節；"
    "若本章含親密或性描寫，**必須**記錄每對角色當前的關係進度與性行為進度"
    "（已做到哪一步、尚未做什麼、她此刻的接受程度），並逐角色記錄本章結束時與關鍵轉折點的"
    "衣著與隨身道具狀態（穿著／脫除／凌亂以原文明寫為準，重要持有物出現與消失也要記），"
    "供後續章級流程校驗場面事實；無此類內容的書略過此段。"
)
```

- `_UNIFIED_DIGEST_FIELD`（A）＝`\n【額外產出：章節梗概 digest】\n輸出 JSON 頂層新增 "digest"：
  $tgt_label 梗概，不超過 {DIGEST_MAX_CHARS} 字，` ＋ `_DIGEST_SPEC` ＋ 散文書寫收尾。
- `CHAPTER_DIGEST_SYSTEM`（B）＝persona ＋「用 $tgt_label 寫出該章梗概（不超過
  {DIGEST_MAX_CHARS} 字）：」＋ `_DIGEST_SPEC` ＋「只輸出梗概正文，不要解釋。」
- `digest_chapter()`：`tier="fast"` 不變、`source[:DIGEST_SOURCE_WINDOW]`、
  回傳值 `[:DIGEST_MAX_CHARS]` 截斷；`max_tokens` 依常數換算（`DIGEST_MAX_CHARS * 2`，下限 600）。
- `analyzer.analyze_chapter` / `analyze_chapter_once` 兩處 `[:400]` → `[:prompts.DIGEST_MAX_CHARS]`。

**為什麼 f-string 安全**：`Template` 的 `$tgt_label` 在字串本體內原樣保留，只有 `{}` 被求值；
`DIGEST_MAX_CHARS` 是數字常數，不引入 `$`（§2 不遞歸陷阱不受影響）。

## 改名（R3）

`runstore.source_chapter_digest(chapter_obj) -> str`（內容雜湊）→ `source_content_hash(...)`。
- 呼叫點：`runstore.py:684` 內部＋任何外部呼叫（grep 全庫確認）。
- **不改** `chapter.meta["source_digest"]`（已付費語料持久化 key，改名＝遷移成本無收益）。
- 護欄：既有 runstore 快取有效性測試（0-request 續跑）必須全綠。

## fallback 可觀測（R7）

`understanding.py` 三個站點（digest_only 路徑、options 狀態機路徑、translate/prepare 路徑）
目前都是 `if not digest: digest = synopsizer.digest_chapter(src)`。改為同時決定來源：

```python
digest_source = "analyzer"
if not digest:
    digest = self._runtime.synopsizer.digest_chapter(src)
    digest_source = "fallback" if digest else ""
```

`_run` 回傳由 `(digest, scope)` 擴為 `(digest, scope, digest_source)`；wave 末寫
`loaded[ci].meta["source_digest_source"] = digest_source`（空字串＝沒有 digest，不寫鍵）。
**消費端不改**（純可觀測，讀者忽略即相容）。

## 具名窗（R6）

- `prompts.DIGEST_SOURCE_WINDOW = 8000`（B 與 understanding 的 `[:8000]` 引用）
- `prompts.NOTE_CONTEXT_WINDOW = 12000`（`editor_notes_run.py:275`）
值不改，只把魔數變成具名常數。

## 取捨

| 取捨 | 選擇 | 理由 |
|---|---|---|
| B 是否升 tier | 維持 `fast` | 備援是罕見路徑，成本優先；契約同源已消除內容漂移，品質差異靠 R7 標記暴露 |
| B 是否改 JSON 形狀 | 否，維持純文字 | B 的唯一消費者要散文；改 JSON 只是為了對稱（razor 反對對稱填充） |
| 常數放 prompts 還是新 module | `prompts.py` | 已是模板 SSOT、analyzer 已 import；新 module 只為放兩個常數＝投機抽象 |
| 雜湊改名方向 | 改 runstore 側 | `meta["source_digest"]` 是持久化資料；改它＝遷移成本、收益為零 |

## 回滾

單一 commit；回滾＝revert。唯一持久化新增鍵 `meta["source_digest_source"]` 為加法鍵，
舊讀者忽略即相容；不需資料遷移。

## 風險

1. `understanding.py` 三站點改回傳 tuple 形狀——漏改一站會 `ValueError` 解包失敗（測試覆蓋
   三條路徑：digest_only / options / 預設）。護欄：三條路徑各有既有測試，全量 pytest 兜底。
2. B 吃新契約後輸出變長（≤400）→ `book_synopsis` 合成 prompt 變大（成本 +，可接受；不改）。
3. fast tier 對結構化欄位服從度未證 → 實測第 3 條驗，失敗則記 falsifier（B 標 degraded、
   editor-notes 不吃 fallback digest）留 follow-up。

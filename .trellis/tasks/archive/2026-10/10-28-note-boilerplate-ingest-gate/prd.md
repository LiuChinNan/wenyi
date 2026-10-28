# PRD：note 樣板剝離閘（寫入端）

Parent：`.trellis/tasks/10-28-glossary-batch2`

## Why

`669765c` 已在 extractor prompt 的 note 規格加入「禁止填寫全書/必須/統一/一致式譯法約束句」，但那是**軟約束**——LLM 是否遵守無法保證。寫入端目前完全沒有內容閘：

- `validate_term_input`（`store.py:692`）只校驗 source/target 長度、控制字符、alias，回傳 `replace(term, aliases=cleaned)`（`:749`），**note 原樣通過**。
- `upsert_term`（`store.py:827`）三條 SQL 分支都把 `term.note` 原值寫入（`:883` insert / `:906` / `:929` update）。
- 全庫唯一的 note 內容閘是 FOREIGN_LANG 的「原語:」檢查（`store.py:787`）。

結果：主庫 152/1126（13.5%）、那些年庫 3071/4062（75.6%）的 note 含「全書/統一/一致」樣板，且每輪 prompt 都被注入。

## What

### R1 — 剝離函數（SSOT）

`trans_novel/glossary/store.py` 新增純函數 `strip_note_boilerplate(note: str) -> str`，位置緊鄰 `binding_of()` / `TERM_TYPE_RIGID_SET`（同一 SSOT 區塊）。行為：

- **子句級**處理（2026-10-28 修訂，見下方「修訂記錄」）：先以 `。！？；\n` 與 ASCII `.` 切句，再以 `，`／`,` 切子句；**只移除命中的子句**，其餘逐字保留（含標點）；一句內全部子句命中才丟整句；輸出 `strip()`。
- 全部命中 → 回空字串（合法，不拋錯）。
- 冪等：`strip(strip(x)) == strip(x)`。
- 純函數、零 I/O、零 LLM。

### R2 — Pattern 規格（必須以真實樣本回歸，不得憑空設計）

兩個 class，簡繁兩種寫法都要覆蓋：

- **P1 一致性約束句**（至少滿足其一）：
  - 含 `全書|全书|通篇|全文|整本` 且含 `一致|統一|统一`
  - 含 `統一|统一|一致` 且含 `為|为|成|用` 且含 `譯法|译法|譯名|译名|用語|用语|拼寫|拼写|寫法|写法`
  - 含 `必須|必须|需|應|应|務必` 且含 `一致|統一|统一`
- **P2 批內 provenance 噪聲**：含 `本批|本章|本輪|本轮|本次` 且含 `確認|确认|出現|出现|譯為|译为|譯作|译作|統一|统一|用「`

**強制排除（不得剝離，違反即為缺陷）**：

- 含 `原語:` 的句子——`store.py:787` FOREIGN_LANG 閘依賴它。
- 含 `理由` 的句子——`merge.py:98` 寫入的合併裁決理由（`統一理由` 類），語義是關聯資訊，非約束樣板。
- 純語義描述（不命中 P1/P2 者一律逐字保留）。

**驗收方式**：pattern 落地前，先從主庫抽 20 條命中樣本與 20 條非命中樣本，人工核對「刪掉的都是約束句、留下的都是語義句」，樣本清單寫入 `research/pattern-samples.md`。這是本 child 的硬前置，不允許跳過。

### R3 — 套用點

1. `validate_term_input` 的回傳：`replace(term, aliases=cleaned, note=strip_note_boilerplate(term.note))`——覆蓋 extractor / refiner。
2. `upsert_term` 入口（`manual=False` 時）——覆蓋 analyzer 直寫路徑（該路徑繞過 `validate_term_claim`，見 `:855` 註解）。
3. `manual=True`（人工覆寫）**豁免**：人工顯式意圖不自動改寫。

合併理由經 `retire_term` / `absorb` 的 `note_append` 寫入，不經 `upsert_term` 的 note 欄，本 child 不動它們（但 R2 的「理由」排除項讓日後若統一走 strip 也安全）。

### R4 — 觀測

**不新增事件通道**。`GlossaryStore` 無 `log_event`，本 child 不為此擴充基礎設施；可觀測性靠測試與 dump 對照。

## 邊界與風險

- 本 child 是全倉**唯一**允許丟棄 LLM 輸出的位置（AGENTS.md「LLM 輸出保護原則」明文把 `glossary/store.py` 列為許可例外）。但例外**僅限 note 欄位**：`target`/`source`/`aliases`/`extra`/`reading` 一律不動，且不得演變成通用截斷。
- 過度剝離會毀掉術語語義（如「原語: 英語 propaganda；本書以全裸活動作宣傳」若誤刪整句，FOREIGN_LANG 條目會被下游閘拒收）。R2 的排除項與樣本核對是本 child 的主要防線。

## Acceptance

- **A1**：`strip_note_boilerplate` 確定性單測（置於 `tests/test_glossary.py`）：全樣板句→空；樣板＋語義混合句→只留語義；無樣板→逐字不動；空字串／全空白→原樣；冪等；含「原語:」句不刪；含「理由」句不刪。
- **A2**：寫入端測試：extractor 路徑寫入含樣板 note 的條目 → 讀回 DB 無樣板句、語義句仍在；`manual=True` 寫入 → note 逐字保留。
- **A3**：`research/pattern-samples.md` 存在，含 40 條實樣本與人工判定（20 刪 / 20 留）。
- **A4**：`uv run pytest -q` 全綠、`uv run ruff check trans_novel tests` 淨。

## 不做

- 不清洗存量 DB（由 `10-28-legacy-note-render-mask` 在渲染端遮蔽）。
- 不改 `render_glossary`（同上 child）。
- 不改任何 prompt 模板。
- 不改 `_MAX_TERM_LEN` 或既有長度校驗。

## 修訂記錄（2026-10-28，主 orchestrator 實測後回寫）

**R1 由「句級」改為「子句級」，並擴充兩處 pattern。** 原 PRD 以 lane 的 3/40 樣本判定「句內混合代價 7.5%，延後處理」；主 orchestrator 改以**全庫**量測，代價遠大於樣本估計：

| 量測（唯讀 SELECT，零 LLM） | 主庫（1088 條有 note） | 那些年（4058 條） |
|---|---|---|
| 句級：剝成空 | 69（6.3%） | 689（17.0%） |
| 子句級：剝成空 | 13（1.2%） | 0（0.0%） |

句級誤刪的實際案例（原 note 的**全部**語義被清空）：

- `泉鏡花`：「日本作家（1873-1903），本批中作為羽根田老師研究資料的檢索關鍵詞出現；全書若再出現須統一譯名。」→ 空
- `げっ`：「與野看到男性勃起時的固定驚呼（本章出現 3 次）；本批譯文用「噫」」→ 空
- `コメンテーター`：「電視節目嘉賓評論員，本章中在電視段落中出現，以曖昧笑意發表評論。」→ 空（純語義句被 P2 的「本章＋出現」誤殺）
- `大福`／`お前ら`／`アンアン`／`ごぼり`：同類，語義全失。

子句級下這些都保住語義子句、只掉約束子句。故 R1 修訂為子句級。

同時擴充兩處（殘留量測：子句級下仍含「一致/統一」的殘留為主庫 2.2%、那些年 8.9%；擴充後降至 0.0%／0.3%）：

- `_NOTE_CONSISTENCY_MODAL` 加 `須`（`若後續章節再出現須統一` 類）。
- 新增 P1d：同子句含 `對照表|对照表` 且含 `一致|統一|统一`（`與既有對照表「X」一致` 類 provenance 確認句）。

保留語義的驗證：`純欲` 的「矛盾統一」屬語義，擴充後仍逐字保留（未誤殺）。

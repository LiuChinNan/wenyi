# EPUB 三層語意輸出：對話泡泡 + 編注卡片

## Goal

EPUB 產物目前只有一層語意（全部是 `<p>`）：讀者要靠 `「」` 標點自己猜誰在說話，編注要點段尾上標、跳到章末才看得到。

本任務把隱含的語意層顯性化為三層，各給一個視覺承載物：

1. **敘述** — 維持 `<p>`（不動）
2. **對話** — `<fieldset>` + `<legend>` 泡泡（LINE / SNS 觀感）
3. **編注** — 行內內縮 `<blockquote>` 卡片（iBooks 浮卡觀感，但常駐不彈出）

## Confirmed facts（實測，2026-11-01）

### 資料面

| 指標 | `state/*.1031` 全裸合法 | `state/*.1030` 全人類 |
|---|---|---|
| segments | 3036 | 6541 |
| `「` 開頭行 | 1126 | 2926 |
| 其中 `meta.speaker` 非空 | 1096（**97.3%**） | 2567（**87.7%**） |
| 非引號但有 speaker | 20 | 32 |
| `meta.editor_notes` 條數 | 280（9.2% 段） | 4（0.06% 段） |
| speaker status | auto 1116 / unresolved 31 | confirmed 1164 / auto 1435 / unresolved 366 |

- `meta.speaker` 已是可靠對話判定鍵，且與 `「` 幾乎重合 → **不需要新 NLP、不需要新 LLM 呼叫**。
- **缺口實測**（`「`/`『` 開頭但無 speaker）：bookA **30** 行、bookB **154** 行（`「` 30/152、`『` 0/2）。抽樣全是真對話（`「呼哈……！呼、呼哈……！」`、`「…………」`、`『秦嘉山〜、秦嘉山〜』`），故以引號開頭補位（PRD R2b）。
- `state/*.good_v13` 舊快照 speaker=0、editor_notes=0，**不可**當作「沒資料」的證據；驗證一律由 `cli._runstore_for` 現算目錄。
- `EditorNote` 結構 = `{kind, preset, at, quote, text}`（`agents/editor_notes.py:107`）。

### 程式面

- 兩本目標書 `manifest.fmt` 皆為 `epub` → 實際輸出走**模板回填路徑** `_assemble_epub`；`_build_epub_from_chapters` 只服務 fb2/txt。
- `html_renderer._segment_render_maps` 已回傳 `stored_meta_by_anchor`（`html_renderer.py:539`）→ speaker 現成可拿。
- 模板錨點打在**塊級元素**（`ingest/html_reader.py:50`「为每个有效块打 data-tn-id 标记」）→ `<fieldset>` 包裹合法。
- 現況注記 = `<sup class="tn-editor-note-ref">` 段尾標記 + 章末 `<aside epub:type="footnote">`（`editor_notes_render.py:152/163`）。
- `meta.speaker` 存 canonical 名（`波多江秀一`），非正文表面形（`波多江くん`）；`segment.meta` 無逐行表面形欄位。
- 來源 EPUB 帶 `vertical_text.css`（直書）；`force_horizontal` 僅在 `_epub_looks_vertical()` 為真時注入覆寫。

## Requirements

### 對話泡泡

- **R1** 對話段判定（取或）：`segment.meta["speaker"]` 非空 **或** 原文去前導空白後以 `「` / `『` 開頭。
- **R2** 泡泡 markup：`<fieldset class="tn-dlg">` + `<legend class="tn-dlg-name">{speaker}</legend>` + 譯文 `<p>`。
- **R2b** **無 speaker 的對話行仍須上泡泡**（2026-11-01 追加，原為 out of scope）：`<fieldset class="tn-dlg tn-dlg--anon">`，**不產生 `legend`**——讀者看到同一個框，但不被餵假的說話人。實測缺口 bookA 30 行、bookB 154 行；不收這批會讓整本書的對話樣式一段一段破功。
- **R3** 雙語：`bilingual` 且 `order` 決定原文 `<p class="tn-source">` 與譯文的先後；**兩者必須在同一個 fieldset 內**（不得被泡泡邊界拆開）。
- **R4** 標籤值 = `meta.speaker` 原值（canonical），附加 `title` 屬性與 canonical 相同值（供長按顯示）；本版不做表面形回推。
- **R5** 摺疊/注記共存：同一段同時有 speaker 與 editor_notes 時，泡泡在內、注記卡片在泡泡**之後**（見 R9）。

### 編注卡片

- **R6** EPUB 注記由「`<sup>` 段尾標記 + 章末 `<aside epub:type="footnote">`」**改為**行內內縮卡片，**腳註機制整個移除**（本任務核心決策：取代，非並存）。
- **R7** 卡片 markup：`<blockquote class="tn-note tn-note--{kind}">`，內含
  - `<p class="tn-note-label">【{marker_label}】</p>` （沿用 `kind_marker_label`）
  - `<p class="tn-note-text">{text}</p>`
  - 若有 `quote`：巢狀 `<blockquote class="tn-note-supplement">（{quote_label}：「{quote}」）</blockquote>`
- **R8** `quote_label` 沿用現行語意（`preset.text_base == "source+target"` → 「原文」，否則「引文」），不得回退。
- **R9** 卡片插在對應段落 `</p>` **之後**，同段多條注記依落盤順序連續排列。

### 段落排版基線

- **R14** 地の文（敘述段落）首行縮排 **1em**；EPUB 章節檔注入 `tn-narration-style`。
- **R15** 對話泡泡內**不再另加縮排**：`「` 本身是 1em 全角字，權當那 1em；泡泡以負 `text-indent` 把 `「` 掛到框線，使會話文字起點與地の文的 1em 對齊（候選變體見 `/tmp/tn_preview.html` A/B/C）。
- **R16** 編注卡片**不套用** 1em 首行縮排（卡片自身 `margin-inline-start` 分層已足夠）。
- **R17** 只對「這次實際重新渲染過的章節檔」注入排版基線；導覽頁／版權頁／關於頁不動。

### 閘門與不變量

- **R10** 單一總閘：`Config.enabled_editor_note_kinds()` 為空集 → EPUB 零注記產出（`tn-note--` 計數 0、`tn-note-style` 注入 0）。
- **R11** 對話泡泡**不另設 config 開關**，以 R1 判定為唯一條件；非對話段輸出與現行逐位元組相同。
- **R12** 未知 `kind` 仍 fail-loud（沿用 `validate_editor_notes` / 渲染端既有行為）。
- **R13** txt / docx / pdf / md 輸出**完全不變**（`chapter_paragraph_note_text` 不動）。

## Acceptance Criteria

- [ ] bookA 產出 EPUB：`<fieldset>` 總數 == 對話段數（speaker 非空 ∪ 引號開頭），其中 `tn-dlg--anon` == 引號開頭但無 speaker 的段數（實測 1146 / 30）。
- [ ] 任一 `tn-dlg--anon` 泡泡內**沒有** `legend`。
- [ ] 該章 XHTML 可被 `xml.etree.ElementTree` 完整解析（0 exception）。
- [ ] 產物中 `<p>[^<]*<blockquote` 出現次數 = 0（無非法巢狀）。
- [ ] 任一帶 `editor_notes` 的段，其注記卡片出現在該段 `</p>` 之後、且不在 `<fieldset>` 之外被孤立（同段有泡泡時卡片在 fieldset 之後）。
- [ ] `enabled_editor_note_kinds()` 為空集時，`tn-note--` 與 `tn-note-style` 皆為 0（注記層歸零）。
- [ ] 無對話資料的章節：`<fieldset>` = 0（排版基線仍注入，故不比 byte-identical）。
- [ ] 每個實際重新渲染的章節檔都有 `tn-narration-style`；導覽／版權／關於頁沒有。
- [ ] 地の文首行縮排 1em、會話文不另加縮排、注記卡片不套用（目視預覽頁）。
- [ ] `pytest tests/test_dialog_render.py tests/test_editor_notes_render.py tests/test_assemble.py tests/test_bilingual.py` 全綠。
- [ ] `ruff check trans_novel/assemble tests` 無新增錯誤。
- [ ] 人工在 Apple Books (macOS) 開圖：泡泡圓角正確、`<legend>` 未浮出框外、匿名泡泡外觀與標名泡泡一致、注記卡片內縮可見；直書章節不破版。

## Out of scope

- `meta.speaker_surface`（逐行表面形）欄位與回推邏輯。
- `_build_epub_from_chapters`（fb2/txt 重建路徑）同步；本輪只做模板回填路徑。
- HTML 匯出（`html_writer.py`）同步。
- CSS 注入三處合一重構（D3 技術債，另案）。
- 真 modal / EPUB3 scripting / `epub:type="annotation"`。
- 任何 LLM 呼叫或 pipeline 改動。
- 把 `『` 判斷成「非對話」的細分（實測 2 例都是喊名字，維持與 `「` 同待遇）。

## Open questions

- O1（未阻擋）：泡泡在 `writing-mode: vertical-rl` 下的呈現未實測 `[GUESS]`。以 `/tmp/tn_preview.html` 下半（Safari = 同款 WebKit）先看，實機再確認；破版則走 Stop rule（見 `implement.md`）。
- O2（未阻擋）：canonical 標籤（`波多江秀一`）與正文表面形（`波多江くん`）不一致是否影響閱讀。本版接受；若實測刺眼，追加 `speaker_surface` 為後續任務。
- O3（已解，2026-11-01 主上定案）：匿名泡泡**納入**本輪（R2b），不再延後。

### R18–R21（2026-11-01 主上定案，取代 R2/R2b 的判定）

- **R18 泡泡 ⟺ 整段引號**：顯示文字去空白後首末字元成對（`「…」`/`『…』`）才上泡泡。
  `meta["speaker"]` **只決定 legend**，不再是判定訊號；行內說話人標記不參與判定。
- **R19 同說話人合併**：相鄰且同一個非空說話人的台詞合併成**一個** `fieldset`（多個 `<p>`、
  legend 一次）。匿名不合併。有注記卡片的台詞可當最後一個組員，組在它之後關閉。
- **R20 注記引文去重**：同一掛點（段落／錨點）內重複引用同一句原文時，只保留第一條補充層；
  `blockquote.tn-note + blockquote.tn-note` 收攏間距（-0.2em）。
- **R21 樣式變數化＋深色半透明**：`--tn-dlg-*` / `--tn-note-*` 變數；深色改 rgba 殘色，
  不賭 `prefers-color-scheme`。負 `text-indent` 維持字面值（變數不支援時掛邊仍成立）。
- **R22 寬度**：泡泡維持滿欄（`max-width: 34em`），**不做** `fit-content`（主上明示不在意）。

實測（bookA）：fieldset 1146 → 1111、legend 1116 → 1081、supplement 577 → 534。

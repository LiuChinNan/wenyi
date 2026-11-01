> ⚠ **2026-11-01 第二輪定案取代本文 §1 判定**：泡泡閘門改「顯示文字整段引號」
> （`is_bubble_text`），`meta.speaker` 只決定 legend；相鄰同說話人合併成一個 fieldset；
> `tn-dlg--hang` / `is_dialogue_text` / `chapter_paragraph_dialog` 已移除。
> 本文其餘章節（資料流、樣式注入、不變量）仍有效，舊判定段落保留為決策軌跡。

# Design — EPUB 三層語意輸出

## 1. 邊界（誰擁有什麼）

| 關注點 | 唯一擁有者 | 說明 |
|---|---|---|
| 「這段是不是對話、誰說的」 | `Segment.meta["speaker"]` | 已有資料，本任務不新增、不推導、不呼叫 LLM |
| 對話/注記的 HTML markup 產生 | 新增 `assemble/dialog_render.py` + 既有 `assemble/editor_notes_render.py` | 純函式，無 I/O |
| markup 插到哪個 DOM 位置 | `html_renderer._render_segments_html`（模板路徑）／`epub_writer._build_epub_from_chapters`（重建路徑） | 兩條路徑的插樁位置不同，markup 產生器共用 |
| 樣式 | `html_renderer._DIALOG_CSS` / `_NOTE_CSS`（放 `_BILINGUAL_CSS` 旁） | **不新開 CSS 模組**，避免第 4 個 SSOT |
| 樣式注入檔 | `epub_writer._inject_render_styles` | 模板路徑每次匯出一次 zip 重寫 |
| 總閘 | `Config.enabled_editor_note_kinds()` | 不新增 config key |

**不動**：`agents/editor_notes.py`（EditorNote schema / preset registry）、`pipeline/editor_notes_run.py`（寫回點）、`writer_common._paragraph_segment_groups`、`_merged_paragraphs` 簽名。

## 2. 資料流

### 對話（兩條路徑同構）

```
Segment.meta["speaker"]  ──┐
                           ├─> dialog_render.dialogue_speaker(meta) -> str
Segment.source 引號開頭  ───┴─> dialog_render.is_dialogue_text(source) -> bool
                                        │
                                        ▼  取或 = 是否上泡泡
                          dialog_render.wrap_dialog_fieldset(soup, blocks, speaker)
                                        │  speaker 空 → 加 tn-dlg--anon、不產生 legend
                                        ▼
                             <fieldset class="tn-dlg[ tn-dlg--anon]">…
```

模板路徑不需要 `chapter_paragraph_speakers`：`_segment_render_maps` 已回傳 `stored_meta_by_anchor`，逐錨點直接讀 `meta["speaker"]`（`html_renderer.py:539`）。

### 編注（取代腳註，非並存）

```
Segment.meta["editor_notes"] ──> visible_notes(seg, enabled_kinds)   （既有復閘）
                                        │
                                        ▼
                          editor_notes_render.note_card_markup(note, label) -> str
                                        │
              ┌─────────────────────────┴─────────────────────────┐
              ▼                                                  ▼
epub_note_cards_by_anchor(segments, kinds, prefix)      chapter_note_cards(chapter, kinds)
  -> dict[anchor, cards_html]   （模板路徑）              -> list[cards_html]  （重建路徑，逐段對位）
              │                                                  │
              ▼                                                  ▼
  插在錨點元素（或包裹後的 fieldset）之後              插在該段 `</p>` 之後
```

### 卡片 markup 契約

```html
<blockquote class="tn-note tn-note--{kind}">
  <p class="tn-note-label">【{marker_label}】</p>
  <p class="tn-note-text">{text}</p>
  <blockquote class="tn-note-supplement">（{quote_label}：「{quote}」）</blockquote>  <!-- quote 非空才出 -->
</blockquote>
```

`quote_label` 沿用 `preset.text_base == "source+target"` → 「原文」，否則「引文」。此分派邏輯從 `note_aside_markup` 原樣搬移，不改語意。

### 泡泡 markup 契約

```html
<fieldset class="tn-dlg">
  <legend class="tn-dlg-name" title="{speaker}">{speaker}</legend>
  <p>…譯文…</p>
  <p class="tn-source ibooks-dark-theme-use-custom-text-color">…原文…</p>  <!-- bilingual 時 -->
</fieldset>

<!-- 無 speaker 但有引號開頭（實測 bookA 30 / bookB 154） -->
<fieldset class="tn-dlg tn-dlg--anon">
  <p>「呼哈……！呼、呼哈……！」</p>
</fieldset>
```

- 非對話段（無 speaker 且非引號開頭）：不產生 fieldset，輸出與現行逐位元組相同。
- `kind == KIND_HEADING`：不進泡泡（標題不是對話）。
- 元素名不在白名單 `{"p","div"}` 或帶 `data-tn-line`：**不包泡泡**，走現行路徑。

## 3. 模板路徑插樁順序（`_render_segments_html`）

現行每錨點流程：換內容 → 刪 `data-tn-id` → append 注記 → 插原文塊。

改為：

1. 換內容 → 刪 `data-tn-id`
2. 插原文塊（現行 `nested_source` / `line_wrapper` / `order` 四分支**完全不改**）
3. **若** `speaker` 非空 **且** `el.name in {"p","div"}` **且** 無 `data-tn-line`：
   - 建 `<fieldset>`，`insert_before` 到「該錨點的第一個可見元素」（`order=="source_first"` 且本次插了 `src_el` 時是 `src_el`，否則 `el`）
   - 把 `el` 與 `src_el`（含 `line_wrapper` 的 `<br>`）依原相對順序 `append` 進 fieldset
4. **若** 有注記卡片：`insert_after` 到「步驟 3 的 fieldset」或「`el`／最後的 `src_el`」

風險點：`el` 的 class/style **保留**（不覆寫），泡泡樣式靠 `fieldset.tn-dlg > p` 選擇器，不靠新增 class 到 `p`。避免破壞 `preserve_source_style` 的原書樣式。

## 4. CSS 注入

新增 `_inject_render_styles(out_path, filenames)`：
- 開 zip → 對每個 `.xhtml/.html` 條目，內容含 `b"<fieldset"` 則注入 `<style id="tn-dialog-style">`，含 `b'tn-note'` 則注入 `<style id="tn-note-style">`；已存在同 id 則跳過（冪等）。
- **不做事前簿記**（不回傳受影響檔名清單）——內容 sniff 是這裡最省的判定，且天然滿足「開關關閉時 byte-identical」。
- 直書：CSS 一律用 `display:block` + `margin-inline` + `max-width`，**禁 `float`**（`float` 在 `vertical-rl` 下未驗證，屬 O1 風險）。

重建路徑：同一份 `_DIALOG_CSS` / `_NOTE_CSS` 塞進 chapter head（ebooklib 內建路徑，無 zip 重寫）。

## 5. 介面變更清單（精確）

**新增**
- `assemble/dialog_render.py`：`DIALOG_CSS`、`DIALOG_CLASS`、`DIALOG_NAME_CLASS`、`DIALOG_ANON_CLASS`、`DIALOGUE_OPEN_MARKS`、`dialogue_speaker(meta)`、`is_dialogue_text(source)`、`wrap_dialog_fieldset(soup, blocks, speaker)`
- `editor_notes_render.note_card_markup(note, label)`、`epub_note_cards_by_anchor(...)`、`chapter_note_cards(...)`
- `epub_writer._needed_render_styles(fragment)`（唯一嗅探點）、`_render_styles_for(fragment)`、`_inject_render_styles(soup, text)`

**刪除（kill list，`note` 腳註機制整個退役）**
- `editor_notes_render.noteref_markup`、`note_aside_markup`、`_note_markup_pair`、`epub_note_plan`、`EpubNotePlan`、`EPUB_NOTE_NAMESPACE`、`NOTEREF_CLASS`、`NOTE_ASIDE_CLASS`
- `html_renderer._append_note_markup`、`_append_note_asides`
- `epub_writer` 內 `note_refs` / `note_asides` 相關組裝

**修改**
- `html_renderer._render_segments_html(note_plan=...)` → `note_cards_by_anchor: dict[str,str] | None`、`speakers_by_anchor: dict[str,str] | None`
- `html_renderer._render_paragraph_html(note_markup="")` → `note_cards: str = ""`（追加在 `</p>` 之後，不再塞進 `<p>`），並新增 `speaker: str = ""` 參數
- `html_renderer._render_chapter_html` / `epub_writer` 三個入口參數傳遞
- `tests/test_editor_notes_render.py:151`（`test_note_markup_appended_inside_paragraph`）與 `:228`（`test_epub_rebuild_footnotes_and_off_regression`）斷言隨之改寫

## 6. 相容性與不變量

| 不變量 | 保證方式 |
|---|---|
| `enabled_editor_note_kinds()` 空集 → EPUB 零注記 | 空集路徑不產生任何卡片字串；嗅探不命中 → 不注入 `tn-note-style` |
| 無對話資料（無 speaker 且非引號開頭）→ 不產生 fieldset | `is_dialogue` 為假 → 不建 fieldset；**但排版基線仍會注入**（見下方警告） |
| txt / docx / pdf / md 不變 | 不碰 `chapter_paragraph_note_text` 與其呼叫端 |
| HTML 匯出不變 | `html_writer` 不傳新參數（預設 None/空） |
| 未知 `kind` fail-loud | `visible_notes` / `validate_editor_notes` 既有行為不動 |

> ⚠ **byte-identical 不變量已失效（2026-11-01 PRD R14–R17 追加後）。** 排版基線
> （`tn-narration-style`）會注入**每一個**實際重新渲染過的章節檔，因此「關掉注記／
> 沒有對話資料 → 產物與改動前逐位元組相同」在結構上已不可能成立。仍然成立的是
> **結構性斷言**：注記層歸零（`tn-note--` = 0、`tn-note-style` = 0）。
>
> ⚠ **「沒有對話資料」在真實語料上幾乎不存在。** 引號補位（R2b）讓任何有 `「`/`『`
> 開頭段落的小說都會產泡泡：實測 bookB `.good_v13` 即使 `meta.speaker` 全為 0，
> 仍產出 **2935** 個匿名泡泡。所以「零泡泡」只能當**段級**斷言（標題、非引號開頭的
> 敘述段），不能當整本書的驗收指標——否則會把正確輸出判成 bug。

**刻意的行為破壞**（已在 PRD R6 由主上確認）：EPUB 不再有 `epub:type="noteref"`／`footnote`，iBooks 的點擊彈出腳註消失。`xmlns:epub` 宣告一併移除。

## 7. 取捨（tradeoff）

| 決策 | 選了 | 沒選 | 理由 |
|---|---|---|---|
| CSS 常數位置 | 各自的 render 模組匯出（`dialog_render.DIALOG_CSS`、`editor_notes_render.NOTE_CSS`），`html_renderer` 只 import | 全部塞 `html_renderer` | markup 與樣式同住一個模組；`html_renderer` 已 771 行，不再灌樣式常數 |
| 泡泡包裝範圍 | 只包白名單 `p`/`div` 且非 `data-tn-line` | 全元素包 | `li`/`blockquote`/inline span 內包 fieldset 是非法巢狀 |
| CSS 注入判定 | 內容 sniff `<fieldset` / `tn-note` | 事前收集受影響檔名 | 少一組簿記狀態；冪等由 id 檢查保證 |
| 匿名泡泡 | **納入**（PRD R2b，2026-11-01 主上定案） | 留白為 `<p>` | 實測缺口 bookA 30 / bookB 154 行；不收會讓整本書對話樣式一段一段破功。不印 legend 以免餵假說話人 |
| 重建路徑 | 同版做（P2） | 只做模板路徑、留下一路腳註一路卡片的雙軌 | 雙軌必腐爛；`note_card_markup` 共用下增量僅 ~40 行 |

## 8. Rollout / Rollback

- Rollout：P1 模板路徑（兩本目標書實際路徑）→ 實體圖驗收 → P2 重建路徑 → 全測試。
- Rollback：變更集中在 4 個檔案（`dialog_render.py`、`editor_notes_render.py`、`html_renderer.py`、`epub_writer.py`）+ 1 測試檔。無 state schema 變更、無資料遷移 → `git checkout` 即完全回滾，舊 EPUB 可重產。
- 無需 migration：`Segment.meta` 不新增鍵（`speaker`/`editor_notes` 皆既有）。

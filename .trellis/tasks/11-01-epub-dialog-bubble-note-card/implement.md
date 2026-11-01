# Implement — EPUB 三層語意輸出

## 前置

- `Active task: .trellis/tasks/11-01-epub-dialog-bubble-note-card`
- 實測樣本（唯一合格樣本，勿用 `good_v13`）：
  - `全裸が合法のセックス大国に来たのに、日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話.epub` → state `*.1031`（speaker 1116、editor_notes 280、直書）
  - `All.epub` → state `*.1030`（speaker 2599、editor_notes 4）
- 基線快照：動工前先跑一次現行 assemble，保存產物作 byte-identical 比對。

---

## P0 — 基線與紅燈（先做，不改碼）

- [ ] P0.1 產生基線產物
  ```bash
  uv run trans-novel assemble "<bookA>.epub" --out /tmp/base_A.epub --mono --no-bilingual
  uv run trans-novel assemble "All.epub" --out /tmp/base_B.epub --mono --no-bilingual
  ```
  → 驗收：兩個檔案存在且 >0 bytes。**驗證擁有者：實作者**

- [ ] P0.2 建立基線斷言腳本 `/tmp/tn_epub_diff.sh`：解壓後對 `*.xhtml` 逐檔 `diff`，忽略 `mtime`/`uuid` 類欄位。
  → 驗收：腳本對 `base_A` vs `base_A` 自身回 `IDENTICAL`。

- [ ] P0.3 記錄基線數字（2026-11-01 已實測，作紅燈基準）

  **關鍵：基準必須取 CLI 實際解析到的 state 目錄。**
  `cli._runstore_for` 走 `slugify(doc.title)` → 永遠是**無後綴**目錄，不是 `.1030/.1031`
  這些手動快照。實測同一本書兩者不同（`.1031` 的 417 注記 ≠ CLI 用的 523 注記）；
  拿 `.1031` 當基準會誤判成 bug。基準應該由
  `_runstore_for(cfg, source).run_dir` 現算，不要寫死目錄名。

  | 量 | `slugify(title)` 無後綴（CLI 實際使用） | `.1031` 快照（**不可作基準**） |
  |---|---|---|
  | chapters | 39 | 39 |
  | segments | 3036 | 3036 |
  | `meta.speaker` 非空段 | **1116** | 1116 |
  | `editor_notes` 條目 | **523** | 417 |

  啟用 kinds 實測 = `lang_teaching, r18_coach, r18_director_supplement, r18_literary, r18_supplement`（全數可見，無過濾損耗）。
  `ch10` 可見注記 = 0，**不可**用作卡片證明章。

- [ ] P0.4 模板路徑檔名不是 `ch{index}.xhtml`（那是重建路徑）。bookA 是 `OPS/xhtml/00NN.xhtml`，章→檔對映查 `manifest.chapters[i].href`（或 `chapters/chN.json` 的 `href`）。

**Gate G0**：基線產物 + 可重現的 diff 腳本齊備，才進 P1。缺一項不得動碼。

---

## P1 — 模板路徑（第一證明點，兩本目標書的實際路徑）

- [ ] P1.1 新增 `trans_novel/assemble/dialog_render.py`
  - `DIALOG_CSS`、`DIALOG_CLASS = "tn-dlg"`
  - `dialogue_speaker(seg) -> str`：回 `(seg.meta or {}).get("speaker")` 去空白，非字串回 `""`
  - `chapter_paragraph_speakers(chapter) -> list[str|None]`：走 `_paragraph_segment_groups`，組內取第一個非空 speaker
  - `dialog_fieldset(speaker, body_html, *, extra_html="") -> str`：`escape()` 標籤值；`title` 同值
  - 模組 docstring 標明：平行層、只讀、無 speaker 時零產出
  → 驗收：`uv run ruff check trans_novel/assemble/dialog_render.py` 乾淨。

- [ ] P1.2 改 `editor_notes_render.py`：新增 `note_card_markup(note, label=None)`，`quote_label` 分派邏輯從 `note_aside_markup` **原樣搬移**（不改語意）；新增 `epub_note_cards_by_anchor(segments, enabled_kinds, prefix="")`，`cont` 續段注記歸併到前一錨點（照抄 `epub_note_plan` 的錨點遍歷規則）。
  → 驗收：新函式對 `.1031` 全書回傳的卡片總數 == 280（與 state 實測一致）。

- [ ] P1.3 刪腳註機制（kill list，見 design §5）
  - `noteref_markup`、`note_aside_markup`、`_note_markup_pair`、`epub_note_plan`、`EpubNotePlan`、`EPUB_NOTE_NAMESPACE`、`NOTEREF_CLASS`、`NOTE_ASIDE_CLASS`
  - `html_renderer._append_note_markup`、`_append_note_asides`
  → 驗收：`grep -rn "noteref\|epub:type=\"footnote\"\|EpubNotePlan" trans_novel/` 回空。

- [ ] P1.4 改 `html_renderer._render_segments_html`
  - 參數：`note_plan` → `note_cards_by_anchor: dict[str,str] | None`；新增 `speakers_by_anchor: dict[str,str] | None`
  - 插樁順序嚴格照 design §3（換內容 → 插原文 → 包 fieldset → 插卡片）
  - 泡泡 guard：`el.name in {"p","div"}` **且** `not el.has_attr("data-tn-line")` **且** `kind != KIND_HEADING`
  - `_render_chapter_html` 同步改參數
  → 驗收：無 `speaker` 時 DOM 與基線逐位元組相同（P0.2 腳本 `IDENTICAL`）。

- [ ] P1.5 改 `epub_writer._assemble_epub`
  - 組 `speakers_by_anchor`（來源 `stored_meta_by_anchor`，已在手）
  - `epub_note_plan(...)` → `epub_note_cards_by_anchor(...)`
  - 新增 `_inject_render_styles(out_path, chapter_filenames)`：內容 sniff `b"<fieldset"` / `b"tn-note"`，依 `id` 冪等
  → 驗收：匯出成功；`unzip -p /tmp/new_A.epub '*/ch10.xhtml' | head -60` 肉眼見 fieldset。

**Gate G1（第一證明點）— 2026-11-01 實測 PASS**

驗證器：`$TMPDIR/tn_g1_verify.py`（以 `_runstore_for` 現算期望值，逐檔對位比對，
不寫死任何目錄名或章號；對話判定在驗證器內**獨立重寫**，不 import
`is_dialogue_text`，避免循環自證）。

實測輸出（bookA）：

```
state dir: state/全裸が合法のセックス大国に来たのに_…
== dialog split: labeled expected=1116 got=1116 | anonymous expected=30 got=30
== dialog fieldset: expected=1146 got=1146   per-file: all match
== editor note card: expected=523 got=523    per-file: all match
== xml parse errors: 0 []
== illegal <p>…<blockquote> nesting: 0
== files with dialog style: 32 (== 32)
== files with note style: 27 (== 27)
G1: PASS
```

- [x] 標名泡泡 1116、匿名泡泡 30（`「` 開頭無 speaker），逐檔對位一致
- [x] 注記卡片全書 523、逐檔對位一致
- [x] 全檔 `xml.etree.ElementTree` 解析 0 錯誤
- [x] `<p>…<blockquote>` 非法巢狀 0
- [x] 樣式只注入到實際有標記的檔案（32 / 27），未命中檔案零注入
- [x] 匿名泡泡無 `legend`（`<fieldset class="tn-dlg tn-dlg--anon"><p>…</p></fieldset>`）
- [x] **人工**：主上目視 `/tmp/tn_preview.html` + `/tmp/tn_dialog_note_A.epub` → 通過（2026-11-01）

**Stop rule（G1 視覺不過時）**
`<legend>` 對不齊 → 一次 CSS 修正（`legend{display:block;float:none;padding:0}`）。仍錯 → **改 `<div class="tn-dlg">` + `<p class="tn-dlg-name">`**，CSS 一字不改，`dialog_fieldset()` 單點替換，回 G1 重驗。**不得為此改動其他任何檔案。**

---

## P1 實作記錄（2026-11-01）

實際變更（4 檔 + 1 測試檔）：

| 檔案 | 變更 |
|---|---|
| `trans_novel/assemble/dialog_render.py` | **新增**：`DIALOG_CSS` / `DIALOG_CLASS` / `DIALOG_NAME_CLASS` / `DIALOG_ANON_CLASS` / `DIALOGUE_OPEN_MARKS` / `dialog_speaker(meta)` / `is_dialogue_text(source)` / `wrap_dialog_fieldset(soup, blocks, speaker)` |
| `tests/test_dialog_render.py` | **新增**：說話人取值、引號補位判定（含全角空白縮排、段中引號不算）、泡泡 DOM 形狀（legend 位置、匿名無 legend、blocks 順序、轉義一次） |
| `trans_novel/assemble/editor_notes_render.py` | 新增 `NOTE_CSS` + 4 個卡片類名 + `note_card_markup` + `epub_note_cards_by_anchor` + `_quote_supplement`（引文標籤分派抽為單一來源）；刪 `EpubNotePlan` / `epub_note_plan` |
| `trans_novel/assemble/html_renderer.py` | `_render_segments_html` 的 `note_plan` → `note_cards_by_anchor`；新增泡泡包裹與卡片插樁；刪 `_append_note_markup` / `_append_note_asides`；新增 `_insert_note_cards`；`_render_chapter_html` 同步 |
| `trans_novel/assemble/epub_writer.py` | 兩條模板路徑改用卡片；新增 `_needed_render_styles` / `_render_styles_for` / `_inject_render_styles`；`_build_epub_from_html_templates` 移除 `xmlns:epub` |
| `tests/test_editor_notes_render.py` | `EpubNotePlanTest` → `EpubNoteCardsTest`（API 已被替換）；新增 `test_card_without_quote_has_no_supplement` |

與 `design.md` 的**三處偏離**（皆為簡化，已驗證更好）：

1. **不新增 `speakers_by_anchor` 參數**：speaker 直接在 `_render_segments_html` 內由既有
   `render_meta`（`_merge_epub_render_meta` 已保留全部鍵）讀取，少一個參數、少一處 SSOT。
2. **CSS 注入不新增 zip 重寫趟**：改為在既有 per-file `_rewrite_html_document` 內按內容嗅探
   注入（`_needed_render_styles` 為唯一判定點）。設計稿寫的 `_inject_render_styles(out_path,
   filenames)` 需要額外一趟讀寫整個 zip，無收益。
3. **`dialog_fieldset`（字串版）與 `chapter_paragraph_speakers` 延後到 P2**：P1 沒有消費端，
   先寫等於死碼。P1 只交付 `wrap_dialog_fieldset`（DOM 版）與 `dialog_speaker`。

**刪除範圍比 design §5 窄**：`noteref_markup` / `note_aside_markup` / `_note_markup_pair` /
`chapter_note_blocks` / `EPUB_NOTE_NAMESPACE` / `NOTEREF_CLASS` / `NOTE_ASIDE_CLASS` 全部保留，
因為章節重建路徑還在用；P2 才一併退役。

**測試現況**：`pytest tests/test_dialog_render.py tests/test_editor_notes_render.py
tests/test_assemble.py tests/test_bilingual.py` → 89 passed / 4 subtests；
`ruff check trans_novel tests` → clean。
`ParagraphHtmlRegressionTest`（`note_markup` 塞在 `<p>` 內）與
`test_epub_rebuild_footnotes_and_off_regression` **未動**——那是重建路徑，P2 才改語意。

**P1.6（追加，2026-11-01 主上現場回饋）匿名對話泡泡**：無 speaker 但原文以 `「`/`「『`
開頭者仍上泡泡，不印 legend。實測缺口 bookA 30 / bookB 154 行。
`wrap_dialog_fieldset` 的語意因此改變：**呼叫方負責判定是否為對話**，函式一被呼叫就
一定包；`speaker` 空 → 加 `tn-dlg--anon`、不產 legend。
連帶修掉一個嗅探 bug：`_needed_render_styles` 原本用 `class="tn-dlg"` 完整比對，
匿名泡泡的 `class="tn-dlg tn-dlg--anon"` 不匹配 → 那批檔案不注入樣式。已改前綴比對。

**P1.7（追加，2026-11-01 主上現場回饋）三段縮排契約**：地の文首行 1em；會話文不另加
縮排（`「` 自帶 1em）；編注卡片不套用。
- 新常數 `html_renderer._NARRATION_CSS` / `_NARRATION_STYLE_ID`
- `_needed_render_styles(fragment, *, narration=False)` 成為唯一判定點；
  `narration=True` 無條件附上基線
- `_assemble_epub` 以 `narration=(name in rendered)` 判定：只有實際重新渲染過的章節
  檔才注入，導覽／版權／關於頁不動
- `DIALOG_CSS` / `NOTE_CSS` 的 `margin`/`padding` 全改邏輯屬性
  （`margin-block` / `padding-inline`…），否則直書模式下實體 `padding-left` 會對到
  錯誤的軸
- `DIALOG_CSS` 新增 `fieldset.tn-dlg > p { text-indent: -0.8em }`，與泡泡的
  `padding-inline: 0.8em` **互相綁定**（CSS 內已寫警告註解）

**⚠ 副作用（已寫進 design.md §6）**：排版基線注入每一個重新渲染的章節檔，
所以「關掉注記 → byte-identical」的不變量**正式失效**。驗收改看結構性斷言
（`tn-note--` = 0、`tn-note-style` = 0、無對話資料時 `<fieldset>` = 0）。

**直書風險降級**：bookA 的 `_epub_looks_vertical` 命中 → 產物其實被
`trans-novel-horizontal-override` 強制橫排，所以 O1 對這本書不成立。直書路徑仍靠
`/tmp/tn_preview.html` 第 ④ 段驗證（Safari = 同款 WebKit）。


## P2 — 重建路徑（fb2/txt 對齊，避免雙軌）— 2026-11-01 完成

- [x] P2.1 `_render_paragraph_html`：`note_markup` → `note_cards`（追加在 `</p>` **之後**，解 D1 非法巢狀）；新增 `speaker` / `is_dialogue`
- [x] P2.2 `_build_epub_from_chapters`：`chapter_note_cards` + `chapter_paragraph_dialog`；退役 `note_refs/note_asides` 與 `xmlns:epub`
- [x] P2.3 `editor_notes_render.chapter_note_cards(chapter, kinds)`：與 `chapter_paragraph_note_text` 同構
- [x] P2.4 `dialog_render.dialog_fieldset(speaker, blocks_html)`（字串版）+ `chapter_paragraph_dialog`
- [x] P2.5 腳註 API 全刪：`noteref_markup` / `note_aside_markup` / `_note_markup_pair` / `chapter_note_blocks` / `EPUB_NOTE_NAMESPACE` / `NOTEREF_CLASS` / `NOTE_ASIDE_CLASS`

**P2 實作發現（重要，已寫回 spec）**

`epub.EpubHtml.content` 裡寫的 `<style>` 在 `write_epub` 後**會被丟掉**——實測章節
`<head>` 只剩 `<title>`。所以字串階段的 `_render_styles_for(...)` 是無效動作，已刪除。
兩條重建路徑的樣式只能靠寫盤後 zip 重寫：
`_inject_bilingual_style` → 改名 `_inject_chapter_styles(out, filenames, lang, *,
bilingual, narration=True)`，並由 `_build_epub_from_chapters` 與
`_build_epub_from_html_templates` **都**呼叫（原先前者只在 bilingual 時呼叫、後者完全沒呼叫）。
`writer.py` 的 re-export 與 `tests/test_assemble.py` 呼叫端已同步。

**P2 測試側發現**：`write_sample_txt` 樣本含 `「」` 開頭段落 → 關掉注記後匿名泡泡
仍在。這是 R11（泡泡資料驅動、無 config 開關）的正確行為，已寫成斷言而非當成 bug。

**Gate G2**
- [ ] `pytest tests/test_editor_notes_render.py -x` 全綠（含改寫後的 `test_note_markup_appended_inside_paragraph` → 新語意「卡片在段落之後」）
- [ ] `pytest tests/test_assemble.py tests/test_bilingual.py -x` 全綠

---

## P3 — 全量驗證

- [ ] P3.1 `uv run pytest -q` 全綠（唯一一次跑全套，在 P1+P2 都 reconcile 後）
- [ ] P3.2 `uv run ruff check trans_novel tests` 無新增錯誤
- [ ] P3.3 結構性不變量回歸（**byte-identical 已失效，見 design §6**）
  1. **注記層歸零**：`editor_note_kinds` 空集 → `tn-note--` 計數 = 0、`tn-note-style`
     注入檔數 = 0。✅ 已驗（`test_epub_rebuild_cards_and_off_regression`）
  2. **排版基線覆蓋**：每個實際重新渲染的章節檔恰有一個 `tn-narration-style`。
     ✅ bookA 41 檔 / 只有 about 頁沒有；bookB `.good_v13` 21 檔全有。
  3. ~~無對話資料 → 全書 `<fieldset>` = 0~~ **本條作廢**：引號補位（R2b）讓幾乎所有
     真實語料都有泡泡。實測 bookB `.good_v13`（speaker=0）仍產 **2935** 個匿名泡泡
     ——這是正確行為，不是 bug。泡泡的「無資料不產出」只能在**段級**驗證
     （`test_heading_never_wrapped` / `test_zero_note_cards_byte_identical`），
     不能用「整本書沒有泡泡」當指標。
- [ ] P3.4 txt / docx 回歸：`uv run trans-novel assemble "All.epub" --format txt` 與基線 diff 為空

**Gate G3**：P3.1–P3.4 全過才進 Phase 3。

---

## 明確不做（違反即視為越界）

- 不改 `agents/editor_notes.py` 任何 schema / preset
- 不改 `pipeline/editor_notes_run.py`
- 不動 `_merged_paragraphs` 簽名
- 不動 `html_writer.py`（HTML 匯出）
- 不新增 config key
- 不做匿名泡泡、不新增 `speaker_surface`
- 不重構 CSS 注入三合一
- 不新增 prompt 單元測試（見 AGENTS.md 調度硬約束）

## 回滾點

| 點 | 回滾方式 | 影響 |
|---|---|---|
| G0 後 | 無碼變更 | — |
| P1 中途 | `git checkout -- trans_novel/assemble/` | 只 4 檔，無 state 變更 |
| G1 視覺不過 | 執行 Stop rule（換 div），非回滾 | 半小時 |
| P2 後 | `git checkout -- trans_novel/assemble/ tests/` | 同上 |
| 任一時刻 | 重跑 `assemble` 由 state 重產 | 無資料損失（`Segment.meta` 未新增鍵） |

## 驗證指令速查

```bash
# 匯出
uv run trans-novel assemble "<bookA>.epub" --out /tmp/new_A.epub --mono --no-bilingual

# 泡泡/卡片數（證明章 ch32 -> OPS/xhtml/0033.xhtml）
unzip -p /tmp/new_A.epub 'OPS/xhtml/0033.xhtml' | grep -c '<fieldset'      # 期望 61
unzip -p /tmp/new_A.epub 'OPS/xhtml/0033.xhtml' | grep -c 'tn-note--'      # 期望 58

# 全書計數
python3 - <<'PY'
import zipfile
z=zipfile.ZipFile('/tmp/new_A.epub')
fs=nt=0
for n in z.namelist():
    if n.endswith(('.xhtml','.html')):
        b=z.read(n).decode('utf-8','replace')
        fs+=b.count('<fieldset'); nt+=b.count('tn-note--')
print("fieldsets:",fs,"notes:",nt)   # 期望 1116 / 417
PY

# 非法巢狀
python3 - <<'PY'
import zipfile,re
z=zipfile.ZipFile('/tmp/new_A.epub')
bad=sum(len(re.findall(r'<p>[^<]*<blockquote', z.read(n).decode('utf-8','replace')))
        for n in z.namelist() if n.endswith(('.xhtml','.html')))
print("illegal_nesting:", bad)   # 期望 0
PY

# XML 合法性
python3 - <<'PY'
import zipfile, xml.etree.ElementTree as ET
z=zipfile.ZipFile('/tmp/new_A.epub')
for n in z.namelist():
    if n.endswith(('.xhtml','.html')):
        ET.fromstring(z.read(n))
print("xml_ok")
PY

# byte-identical 回歸（基線已驗：base_A vs base_A2 -> IDENTICAL 47 files）
python3 $TMPDIR/tn_epub_diff.py /tmp/base_A.epub /tmp/new_A.epub
```

## Review round（2026-11-01，三 lane：Standards+架構 / Spec / Design）

已收口：

- [x] **P0 掛邊 bug**（Designer 目視）：負 `text-indent` 無差別套用 → speaker 命中但譯文行首非
      `「` 的 18 個泡泡首字被貼框線。改 `tn-dlg--hang` 修飾子：只有 `starts_with_quote(譯文)`
      的泡泡才掛邊（bookA 實測 hang 1128 / non-hang 18）。
- [x] **重複的對話閘門**（Standards）：`bool(speaker) or is_dialogue_text(...)` 出現兩份 →
      抽 `dialog_render.is_dialogue(speaker, source)` 為唯一實作。
- [x] **危險預設接縫**（Standards）：`_inject_chapter_styles(narration=True)` 預設翻 **False**，
      漏傳只少注入不會靜默多改檔；兩個 EPUB 呼叫端顯式傳 True。
- [x] **靜默漏泡泡/漏卡片**（Standards）：`_build_epub_from_chapters` 加對位長度斷言，漂移直接
      RuntimeError 而非靜默少畫。
- [x] **spec 過期引用**（Spec/Standards hard）：`prompts-conventions.md:1682` 仍寫已刪的
      `note_aside_markup` → 改 `note_card_markup` + `_quote_supplement`；`_needed_render_styles`
      docstring 的「notes-off byte-identical」改為結構性斷言說明；「唯一判定點」措辭收斂為
      「三層 render 樣式的唯一判定點」。

待主上決定（設計品味，未動）：泡泡寬度 `fit-content`、連續同 speaker legend 去重、注記卡片
引文去重與連卡間距、dark mode 改半透明底色、抽 `--tn-*` CSS 變數。

驗證：`pytest -q` **2427 passed / 12 skipped**；ruff clean；G1 PASS（1146 泡泡 / 523 卡片 /
逐檔 match / XML 0 error / 巢狀 0）；前導 `　` = 0；hang 1128 / non-hang 18。

## 第二輪（2026-11-01 主上定案 5 條，全部落地）

- [x] R18 泡泡閘門改「整段引號」：`is_bubble_text`；`meta.speaker` 只當 legend
- [x] R19 同說話人合併：`bubble_groups`（重建路徑）+ `merge_adjacent_bubbles`（模板路徑）
- [x] R20 引文去重（`_dedupe_by_quote`）+ 連卡負 margin
- [x] R21 CSS 變數 + 深色 rgba
- [x] R22 泡泡寬度不動（不做 fit-content）
- [x] 移除 `tn-dlg--hang`（新判定下首字必為 `「`，掛邊恆成立）
- [x] `_render_paragraph_html` 只出未包裹塊；分組與卡片由 `epub_writer` 決定
- [x] 驗證器 `tn_g1_verify.py` 按新語意獨立重寫（整段引號、合併、卡片屏障）

驗證：pytest **2433 passed / 12 skipped**；ruff clean；G1 PASS（fieldsets 1111 = 1081+30、
per-file match、XML 0 error、巢狀 0、注記 523）；前導 `　` 0。

### 兩條路徑一致性陷阱（實戰修正）

模板路徑的合併靠 DOM 相鄰性，**卡片段落可以併入前一組**（卡片在整組之後）；
重建路徑原本把卡片段落當「兩邊都斷」的屏障 → 兩條路徑差 1 個 fieldset。
已統一為「卡片段落可當最後組員、組在它之後關閉」。

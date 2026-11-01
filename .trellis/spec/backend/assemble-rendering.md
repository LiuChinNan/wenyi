# Assemble Rendering — EPUB 三層語意輸出

> 2026-11-01 `11-01-epub-dialog-bubble-note-card` 定案。本檔是 **輸出層（`trans_novel/assemble/`）
> 呈現契約**的唯一來源；編注的**生成**契約仍看 [Prompts Conventions §28](./prompts-conventions.md)。

---

## 0. 為什麼有這一層

改動前三層語意在 EPUB 裡全是 `<p>`：讀者只能靠 `「」` 標點猜誰在說話，編注要點段尾上標
跳到章末。這一層的職責是把隱含語意顯性化成三個視覺承載物，且**不改任何 state**。

| 層 | 判定來源 | markup | 樣式 |
|---|---|---|---|
| 地の文（敘述） | 其餘全部 | `<p>`（不動） | 首行 `text-indent: 1em` |
| 會話文 | `meta["speaker"]` 非空 **或** 原文以 `「`/`『` 開頭 | `<fieldset class="tn-dlg">` + `<legend>` | 泡泡，**不另加縮排** |
| 編注 | `meta["editor_notes"]`（且 kind 在啟用集） | `<blockquote class="tn-note">` | 內縮卡片 |

三層全部**資料驅動、無 config 開關**（除了編注總閘 `Config.enabled_editor_note_kinds()`）。
有資料就有標記，沒資料就零產出。

---

## 1. 會話文：`assemble/dialog_render.py`

### 判定

```python
speaker = dialog_speaker(meta)          # meta["speaker"]，非字串/空白 → ""
quoted  = is_dialogue_text(source)      # lstrip() 後首字元 ∈ {"「", "『"}
is_dialogue = bool(speaker) or quoted
```

**兩個訊號取或，缺一不可**：

- 只靠 `speaker` → 歸屬模型漏掉的行（實測 bookA 30 / bookB 154 行）會退化成普通段落，
  整本書的泡泡樣式一段一段破功。
- 只靠引號 → 那 20~30 行「有 speaker 但不以引號開頭」的段（內心話、短促應答）會漏掉。

`is_dialogue_text` **只看第一個字元**：段中引號（`彼は「行く」と言った`）是敘述。
`『』` 與 `「」` 同待遇（實測語料裡 `『』` 是喊名字，不是引書名）。

### markup

```html
<!-- 有說話人 -->
<fieldset class="tn-dlg">
  <legend class="tn-dlg-name" title="菜実">菜実</legend>
  <p>「…」</p>
</fieldset>

<!-- 無說話人（實測 bookA 30 / bookB 154） -->
<fieldset class="tn-dlg tn-dlg--anon">
  <p>「呼哈……！呼、呼哈……！」</p>
</fieldset>
```

無說話人時**不產生 `legend`**：讀者看到同一個框，但不被餵一個假的說話人。
`legend` 的 `title` 與可見文字同值，且**只讓 BeautifulSoup 轉義一次**（先 `escape()`
再交給 bs4 會雙重轉義，角色名含 `&` 時畫面出現 `&amp;`）。

### 包裹順序（模板回填路徑，`html_renderer._render_segments_html`）

1. 換內容 → 刪 `data-tn-id`
2. 插雙語原文塊（`nested_source` / `line_wrapper` / `order` 四分支**不動**）
3. 包 fieldset：譯文與原文塊**同進一個框**（否則雙語對照被泡泡邊界拆開）
4. 插注記卡片到「fieldset（或原文塊）之後」

**白名單，不是黑名單**：只有 `el.name in {"p","div"}` 且無 `data-tn-line` 且非
`KIND_HEADING` 才包。`li` / `blockquote` / 行內 `span` 內包 fieldset 是非法巢狀。

### 兩個實作入口（必須同步改）

| 用途 | 函式 |
|---|---|
| 模板回填（改既有 DOM） | `wrap_dialog_fieldset(soup, blocks, speaker)` |
| 章節重建（拼字串） | `dialog_fieldset(speaker, blocks_html)` |

class 判定共用 `_fieldset_class(speaker)`；`legend` 都放最前。改 markup 形狀時**兩邊都改**。

---

## 2. 編注：`assemble/editor_notes_render.py`

```html
<blockquote class="tn-note tn-note--{kind}">
  <p class="tn-note-label">【編注】</p>
  <p class="tn-note-text">{text}</p>
  <blockquote class="tn-note-supplement">（原文：「…」）</blockquote>
</blockquote>
```

對應「摘要 → 補充」兩級內縮；`quote` 為空時不出補充層。

**引文標籤分派**（`_quote_supplement`，唯一來源）：`preset.text_base == "source+target"`
→ 「原文」，否則「引文」。標錯會誤導讀者——tgt-only preset 的 quote 是譯文子串。

### 卡片插在 `</p>` 之後，不是裡面

`<sup>` 屬於 phrasing content 才能塞進 `<p>`；`<blockquote>` 不行。這是從腳註改成卡片
時**唯一會產生非法 HTML** 的地方，`<p>[^<]*<blockquote` 必須恆為 0。

### 腳註機制已整套退役（取代，不是並存）

刪除清單：`noteref_markup` / `note_aside_markup` / `_note_markup_pair` / `epub_note_plan` /
`EpubNotePlan` / `chapter_note_blocks` / `EPUB_NOTE_NAMESPACE` / `NOTEREF_CLASS` /
`NOTE_ASIDE_CLASS`。EPUB 不再宣告 `xmlns:epub`（原書自帶的宣告不受影響）。
iBooks 的點擊彈出腳註因此消失——這是主上明示的取捨。

---

## 3. 排版基線：`html_renderer._NARRATION_CSS`

```css
p { text-indent: 1em; }
fieldset.tn-dlg > p, fieldset.tn-dlg > legend { text-indent: 0; }
blockquote.tn-note > p, blockquote.tn-note > blockquote { text-indent: 0; }
p.tn-source { text-indent: 0; }
```

**會話文為什麼不縮排**：`「` 是 1em 全角字，本身就當地の文那 1em。泡泡以
`padding-inline: 0.8em` + `fieldset.tn-dlg > p { text-indent: -0.8em }` 把 `「` 掛到框線，
使「」之後的文字起點落在 1em —— 與地の文首字對齊。**這兩個數值互相綁定**，改一個要改另一個。

`p.tn-source`（雙語原文）不縮排：原書原文自帶 `　` 前導，再縮排會變 2em。

### 注入範圍

只對「這次實際重新渲染過的章節檔」注入（`_assemble_epub` 以 `name in rendered` 判定）。
導覽／版權／關於頁不受影響。實測 bookA：41 個章節檔有、`OPS/trans-novel-about.xhtml` 沒有。

### 邏輯屬性，不要實體屬性

泡泡與卡片的 `margin`/`padding` **一律用** `margin-block` / `padding-inline` 這類邏輯屬性。
實體 `padding-left` 在 `writing-mode: vertical-rl` 下對到的是區塊軸，負 `text-indent`
會掛錯位置。實測偏差 0.25em。

---

## 4. 樣式注入：唯一的可靠方法是「寫盤後重寫 zip」

### ebooklib 會丟掉 `item.content` 的 `<style>`

實測（2026-11-01）：寫進 `epub.EpubHtml.content` 的 `<head><style>…</style></head>`，
`write_epub` 之後**章節 `<head>` 只剩 `<title>`**。所以「字串階段拼 `<style>`」是無效動作，
不要加回去。

### 三條輸出管線的注入方式

| 管線 | 判定 | 注入點 |
|---|---|---|
| 模板回填（`fmt=epub`，主要路徑） | `name in rendered` → `narration=True` | `_rewrite_html_document` 逐檔改既有 DOM |
| 章節重建（fb2/txt） | `chapter_filenames` | 寫盤後 `_inject_chapter_styles(...)` |
| html 模板（`fmt=html/pdf`） | `chapter_filenames` | 同上 |

`_needed_render_styles(fragment, *, narration=False)` 是**唯一的判定點**：

- `narration=True` → 無條件附排版基線
- 片段含 `class="tn-dlg` → 附 `DIALOG_CSS`
- 片段含 `class="tn-note` → 附 `NOTE_CSS`

**嗅探用前綴比對（不含收尾引號）**：匿名泡泡的 class 是 `tn-dlg tn-dlg--anon`，
用 `class="tn-dlg"` 完整比對會漏掉它們 → 那批檔案不注入樣式。

注入以 `id` 判重（`tn-narration-style` / `tn-dialog-style` / `tn-note-style`），冪等。

---

## 5. 不變量（哪些還成立、哪些已經失效）

| 斷言 | 狀態 |
|---|---|
| `enabled_editor_note_kinds()` 空集 → `tn-note--` = 0、`tn-note-style` = 0 | **成立** |
| 段落層：標題、非引號開頭且無 speaker → 不包 fieldset | **成立**（段級，非全書級） |
| 每個重新渲染的章節檔恰有一個 `tn-narration-style` | **成立** |
| HTML / txt / docx / pdf / md 輸出不變 | **成立**（`html_writer` 不傳新參數） |
| 「關掉注記 → 產物與改動前 byte-identical」 | **已失效**（排版基線注入每個章節檔） |
| 「全書 `<fieldset>` = 0」 | **不是有效指標** |

> 不要把 byte-identical 寫回任何驗收條件。那是腳註時代的契約，2026-11-01 起作廢。
>
> 也不要拿「整本書沒有泡泡」當驗收：引號補位讓任何有 `「`/`『` 開頭段落的小說都會
> 產泡泡。實測 bookB `.good_v13`（`meta.speaker` 全為 0）仍產 **2935** 個匿名泡泡
> ——這是正確輸出。泡泡的「無資料不產出」只能段級驗證。

---

## 6. 驗證方式

```bash
# 逐檔對位驗證（期望值由 state 現算，對話判定在驗證器內獨立重寫，避免循環自證）
uv run python $TMPDIR/tn_g1_verify.py "<source>.epub" /tmp/new.epub

# 非法巢狀（必須 0）
#   <p> 內出現 <blockquote>

# XML 合法性（必須 0 error）
#   對每個 .xhtml 跑 xml.etree.ElementTree.fromstring
```

實測基準（bookA `全裸が合法のセックス大国…`，`_runstore_for` 解析的無後綴 state）：

```
labeled fieldset 1116 / anonymous fieldset 30 / total 1146
editor note cards 523
files with dialog style 32 / with note style 27
```

**基準數字必須由 `cli._runstore_for(cfg, source).run_dir` 現算**，不要寫死
`.1030` / `.1031` 這類手動快照目錄名——實測同一本書兩者注記數不同（523 vs 417），
拿錯目錄會把正確輸出判成 bug。

---

## 7. 已知缺口

- `meta["speaker"]` 是 canonical 名（`波多江秀一`），正文表面形是 `波多江くん`。
  `segment.meta` 沒存逐行表面形，故泡泡標籤與正文稱呼可能不一致。要修正需新增
  `meta["speaker_surface"]`（未做）。
- 4141 個 `<p>` 中仍有 4 個譯文保留 `　` 前導，會與 `text-indent: 1em` 疊成 2em。
  比例可忽略，未做清理。

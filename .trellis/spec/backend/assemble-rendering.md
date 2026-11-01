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
| 台詞 | 顯示文字整段被一對引號包住（`^「…」$` / `^『…』$`） | `<fieldset class="tn-dlg">` + `<legend>`（相鄰同說話人合併成多 `<p>`） | 泡泡，**不另加縮排** |
| 編注 | `meta["editor_notes"]`（且 kind 在啟用集） | `<blockquote class="tn-note">` | 內縮卡片 |

**`meta["speaker"]` 不是判定訊號**（2026-11-01 主上定案）：它只決定 `legend` 印誰。
說話人有值但正文不是整段引號 → 留在正文；行內說話人標記（`菜実「……」`）同樣不參與判定。

三層全部**資料驅動、無 config 開關**（除了編注總閘 `Config.enabled_editor_note_kinds()`）。
有資料就有標記，沒資料就零產出。

---

## 1. 台詞：`assemble/dialog_render.py`

### 判定（唯一條件）

```python
def is_bubble_text(text: str) -> bool:
    stripped = text.strip()
    return len(stripped) >= 2 and any(
        stripped[0] == o and stripped[-1] == c for o, c in (("「", "」"), ("『", "』"))
    )
```

- **首末字元必須成對**：只有開頭 `「` 沒有收尾 `」` → 不上泡泡（可能是跨段台詞，寧可留正文）。
- **判定用顯示文字**：`chapter_paragraph_bubbles` 以合併後譯文（`_seg_text`，未翻段回退原文）
  為準——泡泡是視覺產物，必須跟讀者看到的那句一致。模板路徑同理取 `by_anchor` 的文字。
- **段中引號不算**：`接著她「嗯嗯……」了一聲` 首字不是 `「` → 敘述。
- **標題永不包**（`KIND_HEADING`）。

代價（已接受）：多行台詞、引號前有旁白的段、引號未收尾的段都留在正文。換來的是
泡泡數 = 真台詞數，不會把敘述句誤框。

### 合併（2026-11-01 主上定案）

相鄰且**同一個非空說話人**的台詞合併成**一個** `fieldset`，內含多個 `<p>`，`legend` 只印一次。

| 狀況 | 結果 |
|---|---|
| A→A→A 連講 | 1 個 fieldset，3 個 `<p>`，1 個 legend |
| A→B | 2 個 fieldset |
| A→敘述→A | 2 個 fieldset（敘述打斷相鄰性） |
| 匿名→匿名 | **不合併**（無證據顯示同一人） |
| 有注記卡片的台詞 | 可當**最後一個**組員（卡片緊貼整個泡泡之後），但組在它之後關閉 |

實測 bookA：1146 → **1111** 個 fieldset，legend 1116 → **1081**。

### markup

```html
<!-- 有說話人（連講三句 → 合併） -->
<fieldset class="tn-dlg">
  <legend class="tn-dlg-name" title="菜実">菜実</legend>
  <p>「那個……只摸我的胸部……」</p>
  <p>「還要摸到什麼時候啦……？」</p>
</fieldset>

<!-- 無說話人（實測 bookA 30 組） -->
<fieldset class="tn-dlg tn-dlg--anon">
  <p>「呼哈……！呼、呼哈……！」</p>
</fieldset>
```

無說話人時**不產生 `legend`**：同一個框，但不餵讀者一個假的說話人。
`legend` 的 `title` 與可見文字同值，且**只讓 BeautifulSoup 轉義一次**（先 `escape()`
再交給 bs4 會雙重轉義，角色名含 `&` 時畫面出現 `&amp;`）。

**已移除 `tn-dlg--hang`**：泡泡只收整段引號，首字必然是 `「`，負 `text-indent` 一律成立、
不需要修飾子（設計審查的 P0「首字貼框線」隨新判定消失）。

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
| 模板回填（改既有 DOM） | `wrap_dialog_fieldset(soup, blocks, speaker)` ＋ `merge_adjacent_bubbles(soup)` |
| 章節重建（拼字串） | `bubble_groups(entries)` 先分組 → `dialog_fieldset(speaker, blocks_html)` |

class 判定共用 `_fieldset_class(speaker)`；`legend` 都放最前。改 markup 形狀時**兩邊都要改**。
合併規則共用 `bubble_groups` 的條件（相鄰 ∧ 同非空說話人）；模板路徑在 DOM 上以
「前一個元素兄弟是 fieldset 且 legend 相同」實作同一條規則，並由卡片節點天然打斷相鄰性。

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

**同段重複引文只印一次**（2026-11-01 主上定案）：連續卡片（例：攻略＋編導）常引用同一句
原文，逐卡重印是字牆噪音。`_dedupe_by_quote` 以掛點為界（段落＝`chapter_note_cards`、
錨點＝`epub_note_cards_by_anchor`）記已出現的 quote，重複者只保留 label＋正文、去掉補充層
（`model_copy(update={"quote": ""})`，不改 state）。**跨段不去重**——不同段落的同句引用
各有語境。
連續卡片的節奏由 CSS 收攏：`blockquote.tn-note + blockquote.tn-note { margin-block-start: -0.2em }`。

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

**台詞為什麼不縮排**：`「` 是 1em 全角字，本身就當地の文那 1em。泡泡以
`padding-inline: var(--tn-dlg-pad-inline)`（0.8em）+ `fieldset.tn-dlg > p:not(.tn-source)`
的 `text-indent: -0.8em` 把 `「` 掛到框線，使「」之後的文字起點落在 1em —— 與地の文首字
對齊。**這兩個數值互相綁定**，改變數就必須改負值那一行（負值刻意寫死，見 §4 CSS 變數段）。

`p.tn-source`（雙語原文）不縮排：原書原文自帶 `　` 前導，再縮排會變 2em。

### 注入範圍

只對「這次實際重新渲染過的章節檔」注入（`_assemble_epub` 以 `name in rendered` 判定）。
導覽／版權／關於頁不受影響。實測 bookA：41 個章節檔有、`OPS/trans-novel-about.xhtml` 沒有。

### 邏輯屬性，不要實體屬性

泡泡與卡片的 `margin`/`padding` **一律用** `margin-block` / `padding-inline` 這類邏輯屬性。
實體 `padding-left` 在 `writing-mode: vertical-rl` 下對到的是區塊軸，負 `text-indent`
會掛錯位置。實測偏差 0.25em。

### CSS 變數與深色模式（2026-11-01 主上定案）

泡泡與卡片所有顏色/圓角/內距都掛在 `--tn-dlg-*` / `--tn-note-*` 變數上（`:root`），
客製化只覆寫變數、不改規則。深色改用**半透明殘色**（`rgba(255,255,255,.06)` 之類）而非硬色：
iBooks 夜間／棕褐主題**不保證觸發** `prefers-color-scheme`，硬色在深底上會刺眼；半透明讓
閱讀器底色自己決定，`@media (prefers-color-scheme: dark)` 再把變數調成另一組值。

⚠ 降級風險：部分閱讀器不支援 custom properties → 顏色與圓角失效（泡泡退回無框無底色、
仍可讀）。**負 `text-indent` 刻意維持字面值**就是為了這點：掛邊不依賴變數。

**實機驗證（2026-11-02，iBooks）**：直排（`vertical-rl`）與夜間模式皆通過——泡泡不破版、
negative `text-indent` 掛邊正確、深色半透明底色可讀。其他閱讀器（尤其不支援 custom
properties 的中國 app）仍未驗證，維持降級可讀的設計前提。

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

`_needed_render_styles(fragment, *, narration=False)` 是**三層 render 樣式（泡泡／卡片／排版基線）的唯一判定點**（bilingual 樣式仍走 `_rewrite_html_document` 內聯，不在本函式範圍）：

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
| 段落層：標題、顯示文字非「整段引號」→ 不包 fieldset | **成立**（段級，非全書級） |
| 每個重新渲染的章節檔恰有一個 `tn-narration-style` | **成立** |
| txt / docx / pdf / md 輸出不變 | **成立**（不經本層渲染） |
| HTML 匯出 | **會**出現泡泡與排版基線（與 EPUB 共用渲染器），樣式**必須一起注入**（2026-11-02 修：`html_writer` 原本只注入雙語樣式，產出裸 `<fieldset>`） |
| 「關掉注記 → 產物與改動前 byte-identical」 | **已失效**（排版基線注入每個章節檔） |
| 「全書 `<fieldset>` = 0」 | **不是有效指標** |

> 不要把 byte-identical 寫回任何驗收條件。那是腳註時代的契約，2026-11-01 起作廢。
>
> 也不要拿「整本書沒有泡泡」當驗收：只要書裡有整段引號的台詞就會產泡泡。泡泡的
> 「無資料不產出」只能段級驗證（標題段、敘述段、引號未收尾段）。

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
bubble groups 1081（labeled）/ 30（anonymous）/ fieldsets total 1111
editor note cards 523（補充引例去重後 534 個 supplement）
合併：1146→1111 個 fieldset；legend 1116→1081
files with dialog style 32 / with note style 27
```

**基準數字必須由 `cli._runstore_for(cfg, source).run_dir` 現算**，不要寫死
`.1030` / `.1031` 這類手動快照目錄名——實測同一本書兩者注記數不同（523 vs 417），
拿錯目錄會把正確輸出判成 bug。

---

## 7. 已知缺口與已守住的邊界

### ~~掛邊修飾子~~ 已隨新判定移除

舊設計用 `tn-dlg--hang` 區分「譯文以引號開頭才掛邊」。2026-11-01 新判定（泡泡只收整段
引號）讓首字必然是 `「`，修飾子與其分支一併刪除：`fieldset.tn-dlg > p:not(.tn-source)`
一律 `text-indent: -0.8em`，與 `--tn-dlg-pad-inline: 0.8em` 綁定。

### HTML 匯出與 EPUB 共用渲染器（2026-11-02）

`html_writer._assemble_html` 與 EPUB 同一套三層渲染，因此 HTML 檔裡**也有**
`<fieldset class="tn-dlg">` 與排版基線。樣式判定沿用 `epub_writer._needed_render_styles`
（唯一判定點，不另寫嗅探），以 `narration=True` 注入。

**`strip_indent` 也必須傳 True**（2026-11-02 修）：既然注入 1em 基線，不剝譯文前導 `　`
就會疊成 2em。HTML 匯出有三條分支，**三條都要一致**：
`_render_epub_resources`（epub 來源，與 EPUB 共用，已是 True）、template 分支
`_render_chapter_html(strip_indent=True)`、無模板分支手動 `_strip_leading_indent`。
先前只有第一條有，另兩條沒有——這是「呼叫端 flag 漂移」的第二次實例。

**泡泡數可能少於 EPUB**：HTML 匯出不渲染注記卡片，少了「卡片屏障」→ 更多相鄰同說話人
的泡泡被合併（實測 bookA：EPUB 1111 / HTML 1109）。不是漏畫。

回歸測試：`tests/test_html_writer_styles.py`（呼叫端層級：樣式注入、反向斷言、前導剝除）。

### 呼叫端必須顯式傳的兩個 flag（漂移已實際發生過）

`strip_indent`（`_render_segments_html` / `_render_chapter_html`）與 `narration`
（`_inject_chapter_styles`）都是「呼叫端顯式傳」的設計：前者 commit 當下兩個 EPUB 呼叫端
**同時漏傳**，靠輸出比對才抓到；後者預設已改 False（漏傳只少注入，不會靜默多改檔案）。
新增參數時務必同一個 commit 內補齊呼叫端，並跑 §6 的逐檔驗證。

### 樣式注入是 fail-soft，且以 `id` 判重

- `_rewrite_html_document` 遇 `ParserRejectedMarkup` 原樣返回 bytes → 該檔樣式靜默跳過，
  無事件可察。劣化只能靠 §6 的逐檔嗅探比對發現。
- 注入以 `id`（`tn-dialog-style` / `tn-note-style` / `tn-narration-style`）判重。若來源書
  自帶同名 id（理論可能、實測未見），我們的樣式會被跳過而 markup 裸奔。`tn-` 前綴已把
  機率壓到可忽略；真要修需改成「無 id 樣式表＋內容比對」。

### 缺口


- ~~`meta["speaker"]` 是 canonical 名~~ → **2026-11-01 主上定案：canonical 是正解，不是缺口**。
  泡泡標籤刻意用角色 master 名（`波多江秀一`），不跟隨正文表面形（`波多江くん`），
  正文稱呼差異屬譯文自由度，泡泡保持全集一致。不需 `meta["speaker_surface"]`。
- ~~4141 個 `<p>` 中 4 個譯文保留 `　` 前導~~ → **2026-11-01 已修（輸出層剝除）**。
  實情：這 4 段並非 LLM 殘留，而是 **譯文==原文（未翻段的 identity 段）→ 刻意不回填**、
  原書自己的縮排留在 DOM。處理：`html_renderer._strip_leading_indent`（回填字串）+
  `_strip_leading_indent_node`（identity 跳過分支剝首個文字節點），只在 EPUB 路徑
  以 `strip_indent=True` 生效；普通 HTML 匯出（flag 關）輸出不變。identity 判定
  **必須看原始值**，trim 只作用於送往 DOM 的文案——先 trim 再比較會把 identity 段
  誤判成已翻（會銷毀原書 inline 結構，寫測試時踩過）。

---

## 8. 可執行契約（API／旗標／錯誤矩陣）

> 這一節是給實作者與 code review 用的**契約面**：簽名、輸入輸出、失敗行為、必測斷言。
> 設計理由在 §0–§7；兩邊衝突時以本節為準並回頭修上文的敘述。

### 8.1 Scope / Trigger

任何動到下列任一项都必須照本節驗收（跨層：`state` → 三種輸出 → 閱讀器渲染）：

- 泡泡判定或合併規則（`dialog_render`）
- 注記卡片生成／去重（`editor_notes_render`）
- 樣式判定或注入（`epub_writer`）
- 任何新增的「呼叫端必須傳」旗標

### 8.2 Signatures（契約相關參數完整；`...` 代表與本契約無關的既有參數）

```python
# trans_novel/assemble/dialog_render.py
def dialog_speaker(meta: Mapping[str, Any] | None) -> str
def is_bubble_text(text: str) -> bool
def chapter_paragraph_bubbles(chapter: Chapter) -> list[tuple[str, bool]]
def bubble_groups(entries: Sequence[tuple[str, bool]]) -> list[tuple[str, list[int]]]
def dialog_fieldset(speaker: str, blocks_html: Sequence[str]) -> str
def wrap_dialog_fieldset(soup: BeautifulSoup, blocks: Sequence[Tag], speaker: str) -> Tag | None
def merge_adjacent_bubbles(soup: BeautifulSoup) -> int

# trans_novel/assemble/editor_notes_render.py
def visible_notes(segment: Segment, enabled_kinds: Iterable[str] | None) -> list[EditorNote]
def chapter_note_cards(chapter: Chapter, enabled_kinds: Iterable[str] | None) -> list[str]
def epub_note_cards_by_anchor(
    segments: Sequence[Segment], enabled_kinds: Iterable[str] | None
) -> dict[str, str]
def note_card_markup(note: EditorNote, label: str | None = None) -> str

# trans_novel/assemble/html_renderer.py
def _render_paragraph_html(kind, target, source, *, bilingual, order,
                           preserve_source_style=True, heading_level=None) -> list[str]
def _render_segments_html(template, segments, *, ..., note_cards_by_anchor=None,
                          strip_indent=False) -> str
def _render_chapter_html(chapter, *, ..., note_cards_by_anchor=None,
                         strip_indent=False) -> str
def _strip_leading_indent(text: str) -> str
def _strip_leading_indent_node(tag: Tag) -> None

# trans_novel/assemble/epub_writer.py
def _needed_render_styles(html_fragment: str, *, narration: bool = False) -> list[tuple[str, str]]
def _inject_render_styles(soup, text, *, narration: bool = False) -> None
def _inject_chapter_styles(out_path, chapter_filenames: set[str], lang, *,
                           bilingual: bool, narration: bool = False) -> None
def _rewrite_html_document(data: bytes | str, *, lang: str, force_horizontal: bool,
                           bilingual: bool = False, narration: bool = False) -> bytes
```

### 8.3 Contracts

**泡泡判定**（`is_bubble_text`）
- 輸入：該段**顯示文字**（合併後譯文；未翻段回退 `source`）。
- 真值條件：`text.strip()` 長度 ≥ 2，且 `(首字, 末字)` ∈ `{("「","」"),("『","』")}`。
- 假值涵蓋：空字串、單引號字元、引號未收尾、段中引號、`「…』` 不成對。
- `meta["speaker"]` **不參與**判定，只當 `legend` 文字（canonical 名，不做別名）。

**合併**（`bubble_groups` / `merge_adjacent_bubbles`）
- 合併 iff：兩段在序列上緊鄰 ∧ 都上泡泡 ∧ 說話人非空且相同。
- 匿名（`speaker == ""`）永不合併。
- 輸出：`[(speaker, [段落索引...]), ...]`，索引按原序列升冪；非泡泡段不出現在任何組。
- DOM 版以「前一個元素兄弟是同 `tn-dlg` 且 `legend` 文字相同」實作同一條規則；
  卡片 `<blockquote>` 插在中間即天然打斷相鄰性。

**注記去重**（`_dedupe_by_quote`）
- 作用域：單一掛點（`chapter_note_cards` = 段落；`epub_note_cards_by_anchor` = 錨點）。
- 同 quote（`strip()` 後字面相等）第 2 次起：保留 label＋正文，只去掉補充層
  （`model_copy(update={"quote": ""})`），**不改 state、不刪正文**。
- `quote` 為空的卡片不參與去重；跨掛點不去重。

**樣式注入**（`_needed_render_styles`）
- 回傳 `(style_id, css)` 清單，依序為 `tn-narration-style`（僅 `narration=True`）、
  `tn-dialog-style`（片段含 `class="tn-dlg` 前綴）、`tn-note-style`（片段含 `class="tn-note`）。
- 前綴比對**不含收尾引號**：匿名泡泡是 `class="tn-dlg tn-dlg--anon"`，完整比對會漏。
- 注入以 `id` 判重（冪等），已存在同名 style 即跳過。

**旗標契約（誰必須傳什麼）**

| 呼叫端 | `strip_indent` | `narration` | 備註 |
|---|---|---|---|
| EPUB 模板回填 `_render_epub_resources` | `True` | `True`（逐檔） | `narration` 以 `name in rendered` 判定 |
| EPUB 章節重建 `_build_epub_from_chapters` | `True` | `_inject_chapter_styles(narration=True)` | — |
| EPUB html 模板 `_build_epub_from_html_templates` | `True` | 同上 | — |
| HTML 匯出（epub 來源） | `True`（走共用 `_render_epub_resources`） | `True` | — |
| HTML 匯出（template 分支） | `True` | `True` | 2026-11-02 補 |
| HTML 匯出（無模板分支） | 手動 `_strip_leading_indent` | `True` | 2026-11-02 補 |

`_inject_chapter_styles` 的 `narration` 預設 **False**（fail-safe：漏傳只少注入）。
`strip_indent` 沒有預設安全值可給，只能靠上表＋測試釘住。

### 8.4 Validation & Error Matrix

| 條件 | 行為 | 出處 |
|---|---|---|
| `paragraphs` / `bubbles` / `note_cards` 長度不一致 | `RuntimeError("paragraph/bubble/note 對位失敗：…")` | `epub_writer._build_epub_from_chapters` |
| `enabled_kinds` 為 `None`/空集 | 零卡片字串；`tn-note-style` 不注入；泡泡不受影響 | `chapter_note_cards` / `_needed_render_styles` |
| `note.kind` 未註冊（無 marker label） | `note_card_markup` 回 `""`（不輸出 `【】` 空標籤） | `editor_notes_render` |
| `quote` 非該段原文子串（人工改 state） | `visible_notes` 復跑三閘後丟棄該卡 | `visible_notes` |
| `blocks` 全空 | `wrap_dialog_fieldset` 回 `None`；`dialog_fieldset` 回 `""` | `dialog_render` |
| 段落元素非 `p`/`div`、或 `data-tn-line` 行內包裝 | 不包泡泡（避免非法巢狀），文字照常輸出 | `_render_segments_html` |
| 目標 XHTML markup 被 `html.parser` 拒收 | `_rewrite_html_document` 原樣返回 bytes → 該檔樣式**靜默**不注入（已知 fail-soft） | 見 §7 |
| 來源書自帶 `id="tn-dialog-style"` | 注入被 id 判重跳過 → 我們的泡泡裸奔（已知理論風險） | 見 §7 |

### 8.5 Good / Base / Bad Cases

- **Good**：`「你好」` + speaker `菜実`；下一段 `「再見」` 同 speaker → 一個 fieldset、兩個 `<p>`、一個 legend。
- **Base**：`接著她「嗯嗯」了一聲`（speaker 有值）→ **不包泡泡**，留在正文；首行縮排由基線負責。
- **Bad**：`「你好`（引號未收尾）→ 不包；若硬包，負 `text-indent` 會把首字貼上框線。

### 8.6 Tests Required（斷言點）

| 檔案 | 必測斷言 |
|---|---|
| `tests/test_dialog_render.py` | 判定真值表（成對／不成對／段中引號／未收尾／只有 speaker）；合併（連講合併、換人斷、敘述斷、匿名不合併）；DOM 形狀（legend 在首、匿名無 legend、轉義一次）；`merge_adjacent_bubbles` 合併次數與 `tn-source` 隨段搬移；卡片夾在中間不合併 |
| `tests/test_editor_notes_render.py` | 卡片落在 `</p>` 之後（`<p>[^<]*<blockquote` = 0）；`chapter_note_cards` 與段落對位；空集全空；`_render_paragraph_html` 只回未包裹塊 |
| `tests/test_html_writer_styles.py` | 有泡泡 → 注入 `tn-dialog-style`+`tn-narration-style`；沒泡泡 → 不注入 dialog/note；HTML 與 EPUB 都剝前導 `　`；EPUB 有 `tn-narration-style` |
| `tests/test_assemble.py` | `_inject_chapter_styles` 失敗時清 `.tmp`；bilingual 樣式行為不變 |

**驗收命令**：`uv run pytest tests/test_dialog_render.py tests/test_editor_notes_render.py tests/test_html_writer_styles.py tests/test_assemble.py -q`

### 8.7 Wrong vs Correct

#### Wrong 1：先 trim 再判斷 identity

```python
by_anchor = {a: _strip_leading_indent(t) for a, t in by_anchor.items()}
if text != src_by_anchor.get(anchor, ""):      # ← 已 trim，identity 判定失效
    _replace_block_content(soup, el, text, render_meta)
```
Identity 段（譯文==原文）被誤判成已翻 → 整段 DOM 重寫，原書 inline `<span class="upr">` 等標記被銷毀。

#### Correct 1：比較用 raw，只有送往 DOM 的文案 trim

```python
if text != src_by_anchor.get(anchor, ""):
    _replace_block_content(soup, el, _strip_leading_indent(text), render_meta)
elif strip_indent:
    _strip_leading_indent_node(el)             # 只剝首個文字節點，保留 inline 結構
```

#### Wrong 2：只在 EPUB 傳 `strip_indent` / `narration`

```python
_render_chapter_html(ch, bilingual=bilingual, order=order)   # HTML 匯出分支
```
HTML 匯出一樣注入 `p{text-indent:1em}` → 譯文自帶 `　` 疊成 2em；樣式也只有雙語那一份，
`<fieldset class="tn-dlg">` 變成沒有框線的裸標記。

#### Correct 2：三條分支一致，樣式判定共用唯一入口

```python
_render_chapter_html(ch, ..., strip_indent=True)
for style_id, css in _needed_render_styles(body_html, narration=True):
    if f'id="{style_id}"' not in head_html:
        head_html += f'<style id="{style_id}">\n{css}</style>'
```

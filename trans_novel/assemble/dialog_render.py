"""對話渲染：把「整段被引號包住」的段落包成 HTML5 fieldset 泡泡。

設計定位（對稱於 `editor_notes_render`）：本模組只決定**輸出 markup 的包裝形狀**，
只讀不寫——不改 `Segment`、不改譯文 `target`。

## 閘門（2026-11-01 主上定案，唯一條件）

**泡泡 ⟺ 該段顯示文字整段被一對引號包住**：去前導／尾隨空白後
首字 = `「` 且末字 = `」`（`『`/`』` 同待遇），見 :func:`is_bubble_text`。

- `meta["speaker"]` **不再是閘門**，只負責 `legend` 標籤；說話人沒有對應的整段引號
  就不上泡泡（敘述句、內心話留在正文）。
- 行內說話人標記（`菜実「……」`、`（菜実）「……」` 之類）**不參與判定**：那是我方
  或原書的行文習慣，不是結構訊號；只看首末字元。
- 段中引號（`接著她「嗯嗯……」了一聲`）首字不是 `「` → 敘述，不上泡泡。

好處：泡泡數 = 真正的台詞數，敘述段不會被誤框；代價：多行台詞（引號內含換行）與
「引號前有旁白」的段落留在正文。零資料時零產出，沒有 config 開關。

## 合併（2026-11-01 主上定案）

**相鄰且說話人相同的泡泡合併成同一個 `fieldset`**，內含多個 `<p>`，`legend` 只印一次
（連續對話的視覺噪音 -18%，實測 bookA 可省 206 個 legend）。無說話人的匿名泡泡不合併
（無法確認是同一人）。

合併邊界（兩條路徑一致）：`is_bubble_text` 為假、說話人不同、或中間夾了注記卡片
（卡片必須緊貼它所屬的段落，見 `editor_notes_render`）。

`fieldset` + `legend` 是本專案對「說話人標籤 + 對話框」的選定語意載體：`legend` 天然
渲染在框頂。代價是各閱讀引擎預設定位不一致，故 :data:`DIALOG_CSS` 明確重置
`display`/`float`/`width`/`padding`。

直書（`writing-mode: vertical-rl`）下**禁用 `float`**：泡泡一律走 `display: block`
與 `margin`。2026-11-02 已在 iBooks 實機驗證直排與夜間模式（無破版），約束照舊保留——
移除 `float` 禁令沒有任何好處，只有未驗證風險。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape
from typing import Any

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from ..ingest.models import KIND_HEADING, Chapter
from .writer_common import _paragraph_segment_groups, _seg_text

__all__ = [
    "DIALOGUE_QUOTE_PAIRS",
    "DIALOG_ANON_CLASS",
    "DIALOG_CLASS",
    "DIALOG_CSS",
    "DIALOG_NAME_CLASS",
    "bubble_groups",
    "chapter_paragraph_bubbles",
    "dialog_fieldset",
    "dialog_speaker",
    "is_bubble_text",
    "merge_adjacent_bubbles",
    "wrap_dialog_fieldset",
]

# 泡泡容器 / 說話人標籤的 CSS 類名（僅作樣式掛載點與外掛樣式選擇用）。
DIALOG_CLASS = "tn-dlg"
DIALOG_NAME_CLASS = "tn-dlg-name"
# 無說話人的泡泡附加類名：同一個框，但不餵讀者一個假的說話人。
DIALOG_ANON_CLASS = "tn-dlg--anon"

# 成對引號：首字與末字必須**成對**才算台詞。實測語料裡 `『』` 是喊名字／強調台詞，
# 不是引書名，故與 `「」` 同待遇。
DIALOGUE_QUOTE_PAIRS = (("「", "」"), ("『", "』"))

# 對話泡泡樣式：LINE / SNS 的「標籤在上、圓角框在下」觀感。
#
# 四條硬約束（改樣式時不得違反）：
#   1. 禁用 float —— 直書模式下浮動方向未驗證（見模組 docstring）。
#   2. 不覆寫子段落的 margin 與 class —— 正文段落可能帶原書樣式或雙語
#      ``.tn-source`` 樣式，泡泡只負責外框與首末段的外緣留白。
#   3. 深色模式必須一併給值，否則 iBooks 深色主題下淺色泡泡會刺眼。
#   4. 尺寸/顏色一律走 CSS 變數（2026-11-01 主上定案）：客製化只覆寫變數，不改規則。
#      ⚠ 部分閱讀器不支援 custom properties —— 屆時泡泡退回無框線／無底色但仍可讀
#      （顏色與圓角是裝飾），負 text-indent 刻意寫死成 -0.8em 就是為了這點。
DIALOG_CSS = """\
:root {
  --tn-dlg-border: #d8d5cf;
  --tn-dlg-bg: #f7f6f3;
  --tn-dlg-radius: 14px;
  --tn-dlg-pad-inline: 0.8em;
  --tn-dlg-name-color: #5f5a52;
}
fieldset.tn-dlg {
  display: block;
  margin-block: 0.9em 0.6em;
  padding-block: 0.55em 0.6em;
  padding-inline: var(--tn-dlg-pad-inline);
  border: 1px solid var(--tn-dlg-border);
  border-radius: var(--tn-dlg-radius);
  background-color: var(--tn-dlg-bg);
  max-width: 34em;
}
fieldset.tn-dlg > legend.tn-dlg-name {
  display: block;
  float: none;
  width: auto;
  margin: 0 0 0.25em;
  padding: 0;
  font-size: 0.82em;
  font-weight: 600;
  line-height: 1.3;
  color: var(--tn-dlg-name-color);
  letter-spacing: 0.02em;
}
fieldset.tn-dlg > p:first-of-type {
  margin-top: 0;
}
fieldset.tn-dlg > p:last-of-type {
  margin-bottom: 0;
}
/* 台詞的「」掛在泡泡左邊界：泡泡 inline 起點留 0.8em 呼吸空間，再用負
   text-indent 把那 0.8em 拉回來，於是「」貼齊框內緣、而「」之後的文字起點
   落在 1em —— 與地の文的首行縮排對齊。
   ⚠ 兩個數值互相綁定：改 `--tn-dlg-pad-inline` 就必須同步改本行（刻意寫死，
   不依賴 custom properties，樣式降級時掛邊仍成立）。 */
fieldset.tn-dlg > p:not(.tn-source) {
  padding-inline: 0;
  text-indent: -0.8em;
}
@media (prefers-color-scheme: dark) {
  :root {
    --tn-dlg-border: rgba(255, 255, 255, 0.14);
    --tn-dlg-bg: rgba(255, 255, 255, 0.06);
    --tn-dlg-name-color: #a9a29a;
  }
}
"""


def dialog_speaker(meta: Mapping[str, Any] | None) -> str:
    """從 Segment 的 ``meta`` 取說話人（canonical 名）；無值或非字串回空串。

    空串代表「歸屬模型沒給出說話人」——只影響 `legend` 印不印，**不影響**是否上泡泡
    （那由 :func:`is_bubble_text` 單獨決定）。
    """
    if not meta:
        return ""
    raw = meta.get("speaker")
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def is_bubble_text(text: str) -> bool:
    """該段顯示文字是否為「整段台詞」：首末字元成對引號。

    只看首末字元，不看中間（引號內可以有巢狀的 `『』`、標點、換行）。
    空字串、單一引號字元、段中引號一律為假。
    """
    stripped = text.strip()
    if len(stripped) < 2:
        return False
    return any(
        stripped[0] == opening and stripped[-1] == closing
        for opening, closing in DIALOGUE_QUOTE_PAIRS
    )


def chapter_paragraph_bubbles(chapter: Chapter) -> list[tuple[str, bool]]:
    """按段落返回 ``(說話人, 是否上泡泡)``，與 ``_merged_paragraphs`` 逐段對位。

    判定文字用**合併後譯文**（``_seg_text``，即讀者實際看到的那一句）：泡泡是視覺
    產物，就必須跟顯示文字一致。標題段一律不上泡泡。
    """
    out: list[tuple[str, bool]] = []
    for group in _paragraph_segment_groups(chapter):
        speaker = ""
        for segment in group:
            speaker = dialog_speaker(segment.meta)
            if speaker:
                break
        text = "".join(_seg_text(segment) for segment in group)
        is_bubble = group[0].kind != KIND_HEADING and is_bubble_text(text)
        out.append((speaker, is_bubble))
    return out


def bubble_groups(
    entries: Sequence[tuple[str, bool]],
) -> list[tuple[str, list[int]]]:
    """把逐段的 ``(說話人, 是否上泡泡)`` 摺成 ``[(說話人, [段落索引...]), ...]``。

    合併條件（唯一實作，兩條渲染路徑共用同一組規則）：
    段落在序列上**緊鄰**、兩段都上泡泡、說話人**非空且相同**。
    匿名泡泡（無說話人）不合併——沒有證據顯示是同一人在連講。
    """
    groups: list[tuple[str, list[int]]] = []
    prev_was_bubble = False
    for index, (speaker, is_bubble) in enumerate(entries):
        if not is_bubble:
            prev_was_bubble = False
            continue
        if groups and prev_was_bubble:
            last_speaker, members = groups[-1]
            if speaker and last_speaker == speaker:
                members.append(index)
                prev_was_bubble = True
                continue
        groups.append((speaker, [index]))
        prev_was_bubble = True
    return groups


def _fieldset_class(speaker: str) -> list[str]:
    """泡泡的 class 清單：有說話人 → 本體；無 → 本體 + 匿名標記。

    DOM 版（:func:`wrap_dialog_fieldset`）與字串版（:func:`dialog_fieldset`）共用
    這一處判定，避免兩邊各寫一份而漂移。
    """
    return [DIALOG_CLASS] if speaker.strip() else [DIALOG_CLASS, DIALOG_ANON_CLASS]


def dialog_fieldset(speaker: str, blocks_html: Sequence[str]) -> str:
    """把已渲染的塊級 HTML 片段包成對話泡泡（**字串版**，章節重建路徑用）。

    DOM 版是 :func:`wrap_dialog_fieldset`；兩者共用 :func:`_fieldset_class` 決定
    class，也都把 ``legend`` 放在最前面。改 markup 形狀時**兩邊都要改**。

    ``blocks_html`` 可含多個段落（同說話人合併後的台詞），順序即輸出順序。
    """
    body = "".join(blocks_html)
    if not body:
        return ""
    classes = " ".join(_fieldset_class(speaker))
    name = speaker.strip()
    legend = (
        f'<legend class="{DIALOG_NAME_CLASS}" title="{escape(name, quote=True)}">'
        f"{escape(name)}</legend>"
        if name
        else ""
    )
    return f'<fieldset class="{classes}">{legend}{body}</fieldset>'


def wrap_dialog_fieldset(
    soup: BeautifulSoup,
    blocks: Sequence[Tag],
    speaker: str,
) -> Tag | None:
    """把 ``blocks``（依給定順序）搬進一個對話泡泡，回傳該 ``fieldset``。

    **呼叫方負責判定「這是不是台詞」**（:func:`is_bubble_text`）；本函式一被呼叫
    就一定會包，只有 ``blocks`` 全空時回傳 ``None``。

    ``speaker`` 為空 → 不產生 ``legend``，並加上 :data:`DIALOG_ANON_CLASS`。

    ``blocks`` 的第一個元素所處位置即泡泡插入點；標籤（``legend``）固定為
    ``fieldset`` 的第一個子節點。呼叫方負責保證 ``blocks`` 都是塊級元素
    （``<p>`` / ``<div>``）——把 fieldset 塞進 ``<p>``、``<li>`` 或行內 span 會
    產生非法巢狀，該判斷不屬於本函式的職責。
    """
    present = [block for block in blocks if isinstance(block, Tag)]
    if not present:
        return None
    name = speaker.strip()
    fieldset = soup.new_tag("fieldset")
    # 用 list 而非空格串：bs4 才會把它當多值屬性，取值與序列化兩邊都穩定。
    fieldset["class"] = _fieldset_class(speaker)
    present[0].insert_before(fieldset)
    if name:
        legend = soup.new_tag("legend")
        legend["class"] = [DIALOG_NAME_CLASS]
        # title 與可見文字同值：長按/懸停可看到完整名稱，不需依賴 hover 才揭露資訊。
        # 兩者都交給 BeautifulSoup 序列化時轉義，此處不得先 escape 一次（會雙重轉義，
        # 例如角色名含 `&` 時畫面出現 `&amp;`）。
        legend["title"] = name
        legend.string = name
        fieldset.append(legend)
    for block in present:
        fieldset.append(block)
    return fieldset


def merge_adjacent_bubbles(soup: BeautifulSoup) -> int:
    """把 DOM 中**相鄰且說話人相同**的泡泡合併成一個（回傳合併次數）。

    模板回填路徑用：逐錨點包泡泡時無法預知下一個錨點，故先各自包、再統一合併。
    合併只搬 ``legend`` 以外的子節點；中間夾著注記卡片（``<blockquote>``）時
    不算相鄰，自然停在那裡——卡片必須緊貼它所屬的段落。
    """
    merged = 0
    for fieldset in list(soup.find_all("fieldset")):
        if fieldset.parent is None or DIALOG_CLASS not in _class_list(fieldset):
            continue
        previous = _previous_element_sibling(fieldset)
        if previous is None or DIALOG_CLASS not in _class_list(previous):
            continue
        name = _legend_text(fieldset)
        if not name or name != _legend_text(previous):
            continue
        for child in list(fieldset.children):
            if isinstance(child, Tag) and DIALOG_NAME_CLASS in _class_list(child):
                continue
            if isinstance(child, NavigableString) and not str(child).strip():
                continue
            previous.append(child.extract())
        fieldset.decompose()
        merged += 1
    return merged


def _class_list(tag: Tag) -> list[str]:
    value = tag.get("class")
    return [str(item) for item in value] if isinstance(value, list) else []


def _legend_text(fieldset: Tag) -> str:
    legend = fieldset.find("legend", recursive=False)
    return legend.get_text(strip=True) if isinstance(legend, Tag) else ""


def _previous_element_sibling(tag: Tag) -> Tag | None:
    sibling = tag.previous_sibling
    while isinstance(sibling, NavigableString) and not str(sibling).strip():
        sibling = sibling.previous_sibling
    return sibling if isinstance(sibling, Tag) else None

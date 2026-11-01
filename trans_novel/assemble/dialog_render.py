"""對話渲染：把 `Segment.meta["speaker"]` 非空的段落包成 HTML5 fieldset 泡泡。

設計定位（對稱於 `editor_notes_render`）：本模組只決定**輸出 markup 的包裝形狀**，
只讀不寫——不改 `Segment`、不改譯文 `target`。

閘門有兩個條件，取或：

1. `meta["speaker"]` 非空（歸屬模型給了說話人）；
2. 原文去前導空白後以 `「` / `『` 開頭（:func:`is_dialogue_text`）——覆蓋歸屬模型
   漏掉的對話行（實測 bookA 30 行 / bookB 154 行），避免整本書的泡泡一段一段破功。

兩者皆假 → 零產出，輸出與關閉該功能前逐位元組相同（泡泡不會憑空出現，也不會改動
既有段落的 class/style）。**沒有 config 開關**：有對話資料就上泡泡。

`fieldset` + `legend` 是本專案對「說話人標籤 + 對話框」的選定語意載體：
`legend` 天然渲染在框頂，讀者一眼看到是誰在說話，不需要額外 label 元素。代價是
`legend` 在各閱讀引擎的預設定位不一致，故 :data:`DIALOG_CSS` 明確重置
`display`/`float`/`width`/`padding`。

直書（`writing-mode: vertical-rl`）下**禁用 `float`**：泡泡一律走 `display: block`
與 `margin`，避免浮動元素在直書模式的行進方向計算出錯。此約束未經實機驗證前不得
放寬。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape
from typing import Any

from bs4 import BeautifulSoup
from bs4.element import Tag

from ..ingest.models import Chapter
from .writer_common import _paragraph_segment_groups

__all__ = [
    "DIALOGUE_OPEN_MARKS",
    "DIALOG_ANON_CLASS",
    "DIALOG_CLASS",
    "DIALOG_CSS",
    "DIALOG_NAME_CLASS",
    "chapter_paragraph_dialog",
    "dialog_fieldset",
    "dialog_speaker",
    "is_dialogue_text",
    "wrap_dialog_fieldset",
]

# 泡泡容器 / 說話人標籤的 CSS 類名（僅作樣式掛載點與外掛樣式選擇用）。
DIALOG_CLASS = "tn-dlg"
DIALOG_NAME_CLASS = "tn-dlg-name"
# 無說話人但確定是對話時的附加類名（不印標籤，只求版面上仍是同一個框）。
DIALOG_ANON_CLASS = "tn-dlg--anon"

# 對話行開頭的引號字元。歸屬模型吃不到說話人時（實測 bookA 30 行 / bookB 154 行），
# 仍要靠這個訊號把對話收進泡泡，否則整本書的對話樣式會一段一段破功。
#
# 只認「去前導空白後的第一個字元」：段中引號（例：`彼は「行く」と言った`）是敘述，
# 不是對話行，不可誤收。`『』` 一併收——實測語料裡它是「喊名字」一類的對話，
# 不是引書名。
DIALOGUE_OPEN_MARKS = ("「", "『")

# 對話泡泡樣式：LINE / SNS 的「標籤在上、圓角框在下」觀感。
#
# 三條硬約束（改樣式時不得違反）：
#   1. 禁用 float —— 直書模式下浮動方向未驗證（見模組 docstring）。
#   2. 不覆寫子段落的 margin 與 class —— 正文段落可能帶原書樣式或雙語
#      ``.tn-source`` 樣式，泡泡只負責外框與首末段的外緣留白。
#   3. 深色模式必須一併給值，否則 iBooks 深色主題下淺色泡泡會刺眼。
DIALOG_CSS = """\
fieldset.tn-dlg {
  display: block;
  margin-block: 0.9em 0.6em;
  padding-block: 0.55em 0.6em;
  padding-inline: 0.8em;
  border: 1px solid #d8d5cf;
  border-radius: 14px;
  background-color: #f7f6f3;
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
  color: #5f5a52;
  letter-spacing: 0.02em;
}
fieldset.tn-dlg > p:first-of-type {
  margin-top: 0;
}
fieldset.tn-dlg > p:last-of-type {
  margin-bottom: 0;
}
/* 會話文的「」掛在泡泡左邊界：泡泡 inline 起點留 0.8em 呼吸空間，再用負
   text-indent 把那 0.8em 拉回來，於是「」貼齊框內緣、而「」之後的文字起點
   落在 1em —— 與地の文的首行縮排對齊。
   ⚠ 這兩個數值互相綁定：改 `padding-inline` 的起點就必須同步改本行。 */
fieldset.tn-dlg > p {
  padding-inline: 0;
  text-indent: -0.8em;
}
@media (prefers-color-scheme: dark) {
  fieldset.tn-dlg {
    border-color: #3a3a3a;
    background-color: #242424;
  }
  fieldset.tn-dlg > legend.tn-dlg-name {
    color: #a9a29a;
  }
}
"""


def dialog_speaker(meta: Mapping[str, Any] | None) -> str:
    """從 Segment 的 ``meta`` 取說話人（canonical 名）；無值或非字串回空串。

    空串代表「歸屬模型沒給出說話人」——**不代表**這不是對話。是否為對話由
    :func:`is_dialogue_text` 另行判定；兩者取或才是「要不要上泡泡」。
    """
    if not meta:
        return ""
    raw = meta.get("speaker")
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def is_dialogue_text(source: str) -> bool:
    """該段原文是否為對話行：去前導空白後以「或『開頭。

    這是說話人缺失時的唯一補位訊號（實測 bookA 30 / bookB 154 行）。只看第一個
    字元，段中引號（敘述內引用）不算對話行。
    """
    if not source:
        return False
    stripped = source.lstrip()
    return bool(stripped) and stripped[0] in DIALOGUE_OPEN_MARKS


def _fieldset_class(speaker: str) -> list[str]:
    """泡泡的 class 清單：有說話人 → 本體；無 → 本體 + 匿名標記。

    DOM 版（:func:`wrap_dialog_fieldset`）與字串版（:func:`dialog_fieldset`）共用
    這一處判定，避免兩邊各寫一份而漂移。
    """
    return [DIALOG_CLASS] if speaker.strip() else [DIALOG_CLASS, DIALOG_ANON_CLASS]


def chapter_paragraph_dialog(chapter: Chapter) -> list[tuple[str, bool]]:
    """按段落返回 ``(說話人, 是否為對話)``，與 ``_merged_paragraphs`` 逐段對位。

    章節重建路徑用（模板回填路徑逐錨點自取，不需要這個）。段落組（cont 續段）
    取組內第一個非空 speaker；引號判定看組首段的原文。
    """
    out: list[tuple[str, bool]] = []
    for group in _paragraph_segment_groups(chapter):
        speaker = ""
        for segment in group:
            speaker = dialog_speaker(segment.meta)
            if speaker:
                break
        quoted = is_dialogue_text(group[0].source)
        out.append((speaker, bool(speaker) or quoted))
    return out


def dialog_fieldset(speaker: str, blocks_html: Sequence[str]) -> str:
    """把已渲染的塊級 HTML 片段包成對話泡泡（**字串版**，章節重建路徑用）。

    DOM 版是 :func:`wrap_dialog_fieldset`；兩者共用 :func:`_fieldset_class` 決定
    class，也都把 ``legend`` 放在最前面。改 markup 形狀時**兩邊都要改**。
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

    **呼叫方負責判定「這是不是對話」**（說話人非空，或原文以引號開頭）；本函式
    一被呼叫就一定會包，只有 ``blocks`` 全空時回傳 ``None``。

    ``speaker`` 為空 → 不產生 ``legend``，並加上 :data:`DIALOG_ANON_CLASS`：讀者看到
    同一個框，但不被餵一個假的說話人。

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

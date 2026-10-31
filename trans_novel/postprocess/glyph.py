"""LLM 中文產出的字形純化（s2t）——確定性、冪等、零 LLM。

背景（10-29-llm-zh-glyph-purity 實測）：非譯文類中文產出污染率
註記 51%（92/177）、章梗概 21%（7/32）、書級 analysis 1/1，而定稿譯文僅 0.4%。
本模組把簡體字形決定性轉為繁體字形，作為寫回 state 前的最後一道純化。

契約：
- **語言閘**：`is_tw_target(target)` 為假時原字串逐字直回（zh_CN / 非中文目標不受影響）。
- **日文保護區（10-29 r18-kana-and-glyph-p1 收斂）**：含假名的連續段內**逐字**判斷——
  只有「繁簡同形且日文常用」的**歧義字**（`_JP_AMBIGUOUS`：会/売/台/発/経/実…）跳過，
  其餘漢字照常 s2t。實測依據：整段跳過會放過緊鄰日文的**中文**簡體字
  （`グリグリ的拟态语双义层` 的 拟/态/义/层 沒轉），而 zhconv 對 会/売/台 這類
  兩邊都用的字才會改壞日文引文。
- **冪等**：保護判定只看假名（假名不會被轉），非保護段轉繁後再過一次不變。
- **不丟資料**：1:1 字形映射，長度不變、不截斷（守 llm-output-preservation）。
- **保守失敗**：zhconv 異常時該段原樣保留，絕不吞字。

已知殘留（如實回報，不假装 0）：保護區外、無假名相鄰的日文漢詞（例：引文「会社」）
仍會被轉為繁體——實測污染案例全部落在保護區內，殘留以全書掃描為準。
"""

from __future__ import annotations

import re

from ..agents.langprofile import is_tw_target

__all__ = ["purify_zh_glyphs"]

# CJK 漢字＋假名＋日文補助記號構成一個「文字連續段」；段內含假名 → 整段保護。
_RUN = re.compile(
    "["
    "\u4e00-\u9fff"  # CJK 基本漢字
    "\u3400-\u4dbf"  # CJK 擴展 A
    "\u3041-\u309f"  # 平假名
    "\u30a1-\u30ff"  # 片假名（含長音符 ー）
    "\u31f0-\u31ff"  # 片假名擴展
    "\u3005\u3006"  # 疊字符号 々〆
    "\u30fc"  # 長音符
    "]+"
)
_KANA = re.compile("[\u3041-\u309f\u30a1-\u30ff\u31f0-\u31ff]")

# 繁簡同形且日文常用的「歧義字」：保護區內遇到就跳過。
# 由「常用漢字候選字集」逐字以 zhconv 實測推導（會轉成繁體者才列入）——這些字在日文
# 與簡體中文同形，zhconv 會把它們當簡體轉壞日文引文（医学部→醫學部、台風→臺風、
# 売却→売卻）。其餘漢字（拟/态/语/双/义/层…）照常 s2t，修掉「緊鄰日文的中文漏轉」。
_JP_AMBIGUOUS = frozenset(
    "会台献却来医学数点欧殴画岳戯旧虚峡挟狭区径茎号国参蚕惨残辞湿写寿叙称条状触嘱寝随"
    "枢声静窃浅践潜禅装属堕体滞担胆昼虫灯盗独届麦蛮宝朴没与余誉乱礼炉楼禄湾"
)

# 日文新字體 → 繁體（zhconv 表內沒有；只套在**引號外**的中文側）。
# 這些字在繁體中文裡沒有正當用法，誤轉風險極低；引號內的純漢字日文引文不動。
_JP_SHINJITAI = str.maketrans(
    {
        "処": "處", "実": "實", "図": "圖", "変": "變", "売": "賣", "対": "對",
        "発": "發", "経": "經", "済": "濟", "価": "價", "両": "兩", "単": "單",
        "円": "圓", "広": "廣", "辺": "邊", "気": "氣", "楽": "樂", "様": "樣",
        "歩": "步", "満": "滿", "戦": "戰", "悪": "惡", "圧": "壓", "伝": "傳",
        "値": "值", "塩": "鹽", "歳": "歲", "雑": "雜", "臓": "臟", "児": "兒",
        "剤": "劑", "県": "縣", "芸": "藝", "応": "應", "桜": "櫻", "鉄": "鐵",
        "銭": "錢", "顔": "顏", "験": "驗", "権": "權", "観": "觀", "覚": "覺",
        "団": "團", "営": "營", "栄": "榮", "姫": "姬", "沢": "澤", "亜": "亞",
        "囲": "圍", "圏": "圈", "検": "檢", "険": "險", "剣": "劍", "産": "產",
        "拡": "擴", "帰": "歸", "縁": "緣", "録": "錄", "択": "擇", "訳": "譯",
        "釈": "釋", "焼": "燒", "縄": "繩", "譲": "讓", "醸": "釀", "渋": "澀",
    }
)
# 引號跨度：這幾種引號內的內容視為「引文」（可能是日文原文），不做新字體替換。
_QUOTED = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’")


def _purify_mixed(chunk: str) -> str:
    """含假名段落的逐字處理：歧義字跳過，其餘漢字照 s2t。"""
    out: list[str] = []
    for ch in chunk:
        if ch in _JP_AMBIGUOUS or _KANA.match(ch) or not ("\u4e00" <= ch <= "\u9fff"):
            out.append(ch)
        else:
            out.append(_to_traditional(ch))
    return "".join(out)


def _to_traditional(chunk: str) -> str:
    """單段 s2t 轉換；zhconv 異常時原樣保留（保守：寧可漏轉不可吞字）。"""
    try:
        from zhconv import convert as _convert  # 延遲 import（比照 analyzer 先例）

        return _convert(chunk, "zh-tw")
    except Exception:  # pragma: no cover - 依賴缺失时的降级路径
        return chunk


def purify_zh_glyphs(text: str, *, target: str) -> str:
    """把 `text` 中的簡體字形決定性轉為繁體字形（僅繁體目標語生效）。

    `target` 為目標語言碼（`zh_TW` / `zh-Hant` / `zh_CN` / `en` …）。
    含假名的 CJK 連續段（日文引文與混排片段）逐字不動；其餘片段走 zhconv，
    並在**引號外**再套日文新字體對照（`_JP_SHINJITAI`）——zhconv 表內沒有
    実/処/図/変/対/発 這類新字體，實測註記會混進「我菜実？」「処女」；引號內
    的純漢字日文引文（「発射」「実験」）保持原樣，那是取材不是錯字。
    冪等：`purify(purify(x)) == purify(x)`。
    """
    if not text or not is_tw_target(target):
        return text
    pieces: list[str] = []
    pos = 0
    # 先把「引文」切出去：引號內原樣保留（可能是日文原文），只處理引號外。
    for quoted in _QUOTED.finditer(text):
        pieces.append(_purify_plain(text[pos : quoted.start()]))
        pieces.append(quoted.group())
        pos = quoted.end()
    pieces.append(_purify_plain(text[pos:]))
    return "".join(pieces)


def _purify_plain(text: str) -> str:
    """引號外片段：跑 CJK 連續段 s2t，再套日文新字體對照表。"""
    if not text:
        return text
    pieces: list[str] = []
    pos = 0
    for match in _RUN.finditer(text):
        pieces.append(text[pos : match.start()])
        chunk = match.group()
        if _KANA.search(chunk):
            pieces.append(_purify_mixed(chunk))  # 日文混排段：原樣保護
        else:
            pieces.append(_to_traditional(chunk).translate(_JP_SHINJITAI))
        pos = match.end()
    pieces.append(text[pos:])
    return "".join(pieces)

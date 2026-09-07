"""日文讀音→漢字人名聯網查詢腳本。

兩階段管線的第 1 階段：Python 聯網查命名站/字典，抽取候選（漢字+件數+出處 URL）。
三態回傳：hit（有候選）| miss（確認無結果）| unavailable（網路/解析失敗）。
hit/miss 寫書級 cache（`state/<slug>/name_lookup_cache.json`，經 `write_json_atomic`）；
unavailable 不進 cache，只記 metadata-only 事件（host+狀態+reason code，禁寫 term/reading/URL/頁面內容）。

硬編碼 URL 模板（已實測）：
- `https://pon-navi.net/nazuke/name/reading/f/{reading}` 女（あやめ 113 件 ✓）
- `https://pon-navi.net/nazuke/name/reading/m/{reading}` 男（あやめ 8 件 ✓）
男女件數比可作性別信號。

本腳本永不自行讀改寫 cache——cache 寫入由持 `RunStore.lock()` 的 owner 執行。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

from ..pipeline.runstore import write_json_atomic

__all__ = [
    "LookupResult",
    "MAX_LOOKUP_REQUESTS_PER_RUN",
    "lookup_ja_reading",
    "merge_lookup_cache",
    "write_lookup_cache",
    "load_lookup_cache",
]

# 每次執行（translate run / pick-names 命令）的 name-lookup 聯網請求預算上限
# （09-07-term-target-picker）。SSOT 常數：translate（pipeline/translation.py）與
# pick-names（cli.py）共用，禁止兩處各自定義（防漂移）。cache 未命中的讀音逐次
# 執行漸進補查（每次至多 N 次請求），避免首跑大書時在書級鎖內發起無上界網路
# I/O（每請求 timeout 10s，N×10s 即最壞鎖佔用）。
MAX_LOOKUP_REQUESTS_PER_RUN = 20

# ── 硬編碼 URL 模板 ─────────────────────────────────────────────────────────
_PON_NAVI_F = "https://pon-navi.net/nazuke/name/reading/f/{reading}"
_PON_NAVI_M = "https://pon-navi.net/nazuke/name/reading/m/{reading}"
_USER_AGENT = "Mozilla/5.0 (trans-novel-lookup/1.0)"
_TIMEOUT = 10  # 秒

# parser 版本號（parser 結構變動時 bump）
_PARSER_VERSION = "pon-navi-v1"


@dataclass(frozen=True, slots=True)
class LookupResult:
    """聯網查詢結果（三態：hit | miss | unavailable；不可變結果類型）。"""

    status: str
    candidates: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """序列化為 cache 條目形狀（含 parser 版本號）。"""
        return {
            "status": self.status,
            "candidates": self.candidates,
            "reason": self.reason,
            "parser_version": _PARSER_VERSION,
        }


def _fetch(url: str) -> str | None:
    """抓取單個 URL 內容；失敗回傳 None（不阻斷主流程）。"""
    try:
        req = Request(url, headers={"User-Agent": _USER_AGENT})
        with urlopen(req, timeout=_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — 網路超時/連線失敗不阻斷主流程，回傳 None 讓上層判 unavailable
        return None


def _parse_pon_navi(html: str, source_url: str) -> list[dict[str, Any]]:
    """從 pon-navi 頁面抽取候選漢字（含件數與出處 URL）。

    pon-navi 頁面結構：每個候選名以列表項呈現，含漢字 + 件數。
    正則匹配 `漢字（N件）` 模式；解析失敗回傳空列表（fallback）。
    `source_url` 為實際查詢的編碼 URL（非模板），確保出處可追溯。
    """
    candidates: list[dict[str, Any]] = []
    # 匹配模式：漢字（1-4 個 CJK 漢字）+ 件數
    # 例：`菖蒲 (113件)` 或 `彩芽 (8件)`
    pattern = r"([一-鿯]{1,4})\s*[（(]\s*(\d+)\s*件"
    for m in re.finditer(pattern, html):
        kanji = m.group(1)
        count = int(m.group(2))
        candidates.append(
            {
                "kanji": kanji,
                "count": count,
                "source_url": source_url,
            }
        )
    return candidates


def _parse_result_count(html: str) -> int | None:
    """解析 pon-navi 頁面的結果計數（`N件の名前がみつかりました`）。

    回傳計數；未找到時回傳 None。
    """
    m = re.search(r"(\d+)\s*件の名前がみつかりました", html)
    if m:
        return int(m.group(1))
    return None


def lookup_ja_reading(
    reading: str,
    gender: str = "f",
) -> LookupResult:
    """查詢指定讀音的日文人名候選。

    Parameters
    ----------
    reading: 片假名/平假名讀音（如「あやめ」）。
    gender: "f"（女）或 "m"（男），決定查哪個 URL。

    Returns
    -------
    LookupResult：status 為 hit/miss/unavailable。
    hit 時 candidates 含漢字+件數+出處 URL（實際查詢的編碼 URL）；
    miss 時 candidates 為空列表（頁面明確回傳 0 件）；
    unavailable 時 reason 標記失敗原因（`fetch_fail` / `parse_fail`）。

    三態判定（F4）：
    - 抓取失敗 → unavailable (fetch_fail)
    - 頁面計數 == 0 → miss（確認無結果，可寫 cache）
    - 頁面計數 > 0 但候選抽取為 0 → unavailable (parse_fail)（解析失敗，不寫 cache）
    - 候選非空 → hit
    """
    url = _PON_NAVI_F if gender == "f" else _PON_NAVI_M
    encoded_url = url.format(reading=quote(reading))
    html = _fetch(encoded_url)
    if html is None:
        return LookupResult("unavailable", reason="fetch_fail")
    candidates = _parse_pon_navi(html, encoded_url)
    if candidates:
        return LookupResult("hit", candidates=candidates)
    # 無候選時，解析頁面計數區分 miss 與 parse_fail
    count = _parse_result_count(html)
    if count == 0:
        return LookupResult("miss", candidates=[])
    # count > 0 但零候選抽取 = 解析失敗（頁面有結果但正則沒抓到）
    if count is not None and count > 0:
        return LookupResult("unavailable", reason="parse_fail")
    # 計數未找到（頁面結構變動）→ 保守判 miss（無結果）
    return LookupResult("miss", candidates=[])


def merge_lookup_cache(
    existing_cache: dict[str, Any] | None,
    reading: str,
    result: LookupResult,
) -> dict[str, Any]:
    """純函數：合併 hit/miss 結果進 cache（不做 I/O，不寫盤）。

    unavailable 不寫入 cache（回傳原 cache 副本）。
    此函數無副作用，可單測；寫盤由 `write_lookup_cache` 在 lock 內執行。
    """
    cache = dict(existing_cache or {})
    if result.status == "unavailable":
        return cache
    cache[reading] = result.to_dict()
    return cache


def write_lookup_cache(
    cache_path: str,
    merged_cache: dict[str, Any],
) -> None:
    """將已合併的 cache 寫入書級 cache 檔案（經 `write_json_atomic`）。

    本函數由持 `RunStore.lock()` 的 owner 呼叫（caller-owns-lock 契約）。
    純寫入，不做合併邏輯（合併由 `merge_lookup_cache` 承擔）。
    """
    write_json_atomic(cache_path, merged_cache)


def load_lookup_cache(cache_path: str) -> dict[str, Any]:
    """讀取書級 cache；檔案不存在或損壞時回傳空 dict。"""
    if not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — cache 損壞不阻斷主流程，回傳空 dict 觸發重查
        return {}

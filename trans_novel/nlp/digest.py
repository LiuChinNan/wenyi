"""per-stance 翻譯輸入戳記（nlp_digest）——T04 REDESIGN 核心機制。

主上引爆點（2026-08-13 原話，一字不改）：「改了斷句，不重譯，如何 apply
new NER & new zh_TW OUTPUT?」「當然，要避免全書重翻，但是要確保修正 ner
後有改斷句的 chapter 要重譯吧」——修正標注後必須重譯，但不能全書重翻；
「受影響」如何精確界定 = 本模組的全部設計空間。

契約（prd.md「REDESIGN 定稿」契約 6，2026-08-13 主上三階段裁示收斂）：

- ``nlp_digest[i] = sha256(analyzer_id + overlay 後標注[i-N..i])``，
  N = ``config.pipeline.rolling_context_segments``（**既有 config**，預設
  6，不新增 ``nlp.retranslate_context_sentences``——主上裁示 3）。
- **只 +N 語意**（主上改議原話「only +N, no -N」）：標注第 k 段變 →
  digest[k..k+N] 變、digest[k-1] 不變——前文譯文含改句新譯文，後面譯句
  受影響；前面不受影響。
- **翻譯輸入戳記**（主上裁示 3 原話「Fix and make sure nlp_digest 是
  「翻譯輸入戳記」 in upcoming tasks」）：digest 蓋「該句翻譯時 LLM 實際
  看到的輸入」（analyzer_id + overlay 後標注窗口 [i-N..i] 的 hash）；
  輸入變 → 戳記變 → 該句失效重譯。
- 消費端 skip 判定：``target 非空 AND segments[].meta.nlp_digest ==
  重算值`` → 保留；不符 → 重譯失效窗口（orchestrator 擴展）。

本模組為純函數（無 I/O、無依賴），可獨立單元測試。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any


def _annotation_payload(segment: dict[str, Any]) -> str:
    """把單段 overlay 後標注（tok/pos/ner）序列化為確定性字串。

    只取 tok/pos/ner（契約語：overlay 後標注），不取 source/sentences 等
    與翻譯輸入無關的欄位——保持「標注變 → 戳記變」的精確對應。
    """
    return json.dumps(
        [
            segment.get("tok") or [],
            segment.get("pos") or [],
            segment.get("ner") or [],
        ],
        ensure_ascii=False,
    )


# 渲染 schema 版本常數：``source_annotated`` 渲染格式（``<X-NER>`` 內聯標注）
# 改變時 bump 此常數，使舊戳記自然全失效一次（見 design.md「取捨」）。
RENDER_VERSION = "xner-v1"


def nlp_digest_for(
    analyzer_id: str | None,
    segments: Sequence[dict[str, Any]],
    i: int,
    n: int,
) -> str | None:
    """[LEGACY] 舊 tok/pos/ner 戳記（T04 原設計），保留供回滾；v2 用
    ``nlp_digest_for_v2``（source + source_annotated 基）。

    計算第 ``i`` 個翻譯 stance 的 nlp_digest（翻譯輸入戳記）。

    Parameters
    ----------
    analyzer_id: 分析器複合身分（MTL + 可選 dict 段；sidecar 校驗用
        的同一身分）。None 或空 → 回傳 None（無戳記語意）。
    segments: overlay 後標注序列（與 translator 消費的 text stances
        同序；每項含 ``tok``/``pos``/``ner``）。
    i: 目標 stance 的位置（0 起）。
    n: 前文標注窗口 N（``config.pipeline.rolling_context_segments``）。

    Returns
    -------
    sha256 hex digest；analyzer_id 或 segments 無效時回傳 None。
    窗口 = ``[max(0, i-n), i]``（含自己 + 前 N 段標注）——標注第 k 段變
    僅影響 digest[k..k+n]，digest[k-1] 不變（只 +N 語意）。
    """
    if not analyzer_id or not segments:
        return None
    window = segments[max(0, i - n) : i + 1]
    hasher = hashlib.sha256()
    hasher.update(analyzer_id.encode("utf-8"))
    for segment in window:
        hasher.update(b"\x00")
        hasher.update(_annotation_payload(segment).encode("utf-8"))
    return hasher.hexdigest()


def nlp_digest_for_v2(
    segments: Sequence[tuple[str, str]],
    i: int,
    n: int,
    render_version: str,
) -> str:
    """v2 翻譯輸入戳記：``sha256(render_version + window[i-N..i] of (source \\x00 annotated_or_empty))``。

    Parameters
    ----------
    segments: ``(source, annotated_or_empty)`` 序列（與 translator 消費的 text
        stances 同序；``annotated_or_empty`` 為 ``source_annotated or ""``）。
    i: 目標 stance 位置（0 起）。
    n: 前文窗口 N（``config.pipeline.rolling_context_segments``）。
    render_version: 渲染 schema 版本（``RENDER_VERSION``）。

    只 +N 語意：標注第 k 段變 → digest[k..k+n] 變、digest[k-1] 不變。
    長度前綴 + ``\\x00`` 分隔，防 ``<X-NER>`` 字面碰撞（雙欄編碼無歧義）。
    """
    window = segments[max(0, i - n) : i + 1]
    hasher = hashlib.sha256()
    hasher.update(render_version.encode("utf-8"))
    for source, annotated in window:
        # 每段：\x00 分隔 + 長度前綴，防 <X-NER> 字面碰撞
        hasher.update(b"\x00")
        hasher.update(f"{len(source)}:".encode("utf-8"))
        hasher.update(source.encode("utf-8"))
        hasher.update(f"{len(annotated)}:".encode("utf-8"))
        hasher.update(annotated.encode("utf-8"))
    return hasher.hexdigest()


__all__ = ["nlp_digest_for", "nlp_digest_for_v2", "RENDER_VERSION"]

"""NLP 標注渲染器 — T09 (translator-nlp-consume) 擁有。

將 overlay 後 sidecar 標注（tok/pos/ner）渲染為壓縮字串，
餵入 translator prompt 作為理解輔助。

契約 2（per-stance 標注）：sidecar ``segments[].{tok,pos,ner}``
為 per-stance 標注；T09 在此 render 進 translator prompt。
標注是拿來喂 LLM 的，不是存檔——render 職責單一化於此。
"""

from __future__ import annotations

from typing import Any


def render_source_annotations(segments: list[dict[str, Any]]) -> str:
    """把 overlay 後標注渲染為每段一行的壓縮格式字串。

    格式：``{index}: {tok}/{pos}``，ner 非空時附 ``[{ner}]``。
    無標注（空輸入）→ 回空串（byte 相同退化）。

    Parameters
    ----------
    segments: overlay 後段落列表，每項含 ``index`` / ``tok`` / ``pos`` / ``ner``。
        ``index`` 用於定位（T05：禁用數組位置，消費端以 index 配對）；
        ``tok``/``pos``/``ner`` 為標簽列表。

    Returns
    -------
    str: 每段一行 ``{index}: {tok}/{pos}`` 格式，ner span 附加 ``[{ner}]``；
        空輸入或無任何 tok/pos 時回空串。
    """
    if not segments:
        return ""
    lines: list[str] = []
    for seg in segments:
        index = seg.get("index", "")
        tok = seg.get("tok") or []
        pos = seg.get("pos") or []
        ner = seg.get("ner") or []
        pairs = " ".join(f"{t}/{p}" for t, p in zip(tok, pos))
        line = f"{index}: {pairs}" if pairs else f"{index}:"
        if ner:
            ner_spans = ", ".join(
                f"{n[0]}/{n[1]}"
                for n in ner
                if isinstance(n, (list, tuple)) and len(n) >= 2 and isinstance(n[0], str)
            )
            if ner_spans:
                line += f" [{ner_spans}]"
        lines.append(line)
    return "\n".join(lines)


__all__ = ["render_source_annotations"]

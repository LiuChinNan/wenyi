"""LLM 修正 POS/NER 標注核心（v12 閉環）。

- ``PosNerRefiner``：逐章把源文 + HanLP 標注送 LLM，取得修正建議
  （必帶 occurrence 四元定位：chapter/text_index/segment_index/token）。
- ``apply_fixes``：把建議寫入 corrections.json（**只寫 corrections，不動
  sidecar**）；confidence ≥ 門檻由消費端套用，低於門檻留檔帶 key 不套用
  （``--show-low`` 掃描）；from-match 驗證防錯位。
- ``apply_pos_ner_overlay``：**消費端即時純函數**——輸入 sidecar raw +
  corrections，回傳套用後的 sidecar 形狀 dict（**不寫檔、不寫 sidecar**）。

v12 硬改（2026-08-12，主上定案 A）：sidecar = 只讀 raw baseline（HanLP
runner 唯一寫入者）；修正只在 corrections.json（POS+NER 合一，entries 帶
``kind``）；overlay 不落盤。與 glossary.db 零耦合（corrections 是獨立
SSOT，見 ``ledger.py``）；Agent 契約：``_ask_json`` 失敗回退不中斷、stage
自動（類名）。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from ..agents import prompts
from ..agents.base import Agent
from ..ingest.models import Chapter
from . import ledger
from .runner import aggregate_chapter

#: occurrence 四元欄位（與 SegmentRef.ref = ch{N}:text{M}:seg{K} 同構）。
_OCCURRENCE_FIELDS = ("chapter", "text_index", "segment_index", "token")

#: NER 真實標籤空間（P1-1，以 runner 實測輸出為準）：sidecar span 標籤
#: （msra span 空間，非 BIO token 標籤）——實測 HanLP ner/msra 輸出
#: [surface, PERSON|LOCATION|ORGANIZATION|DATE|..., start, end]。
_MSRA_NER_HINT = (
    "NER 實體標籤（msra span 空間，與 sidecar 現有格式一致）：PERSON"
    "（人名）/ LOCATION（地名）/ ORGANIZATION（機構/組織）/ DATE（日期）"
    "/ TIME（時間）/ GPE（政治實體）；span 格式 [surface, 型別, start, "
    "end]。修正只能**改既有 span 的型別**（span 的第二個元素），不得新增"
    "或刪除 span（span 邊界無法僅憑 token index 重建；模型漏標的實體"
    "不在本次可修正範圍，記錄為 local 或直接不修）。"
)


class RefineOutputError(ValueError):
    """NLP 標注修正模型返回了結構無效的輸出（沿 reviewer.py 協議錯誤模式）。"""

    def __init__(self, reason: str):
        super().__init__(f"標注修正輸出協議錯誤：{reason}")
        self.reason = reason


def _tagset_hint(src: str) -> str:
    """依源語言返回可用 POS 標籤白名單提示（非窮舉，僅引導 LLM 選標籤）。

    實作不維護完整 tagset 表（repo 現況：runner 僅用 N 前綴判斷名詞）；
    提示收斂到常見標籤，避免 LLM 自創標籤名。
    """
    if src == "zh":
        return (
            "常見 CTB 詞性：NN（名詞）/ NR（專有名詞）/ NT（時間名詞）/ PN（代詞）/ "
            "VV（動詞）/ VA（形容詞）/ AD（副詞）/ P（介詞）/ DEC、DEG（的）/ "
            "SP（句末助詞）。" + _MSRA_NER_HINT
        )
    if src == "ja":
        return (
            "常見 NPCMJ 詞性：N（普通名詞）/ NPR（固有名詞）/ N-MENTION（被引述名詞）/ "
            "PN（代詞）/ V（動詞）/ AXD（形容詞）/ AD（副詞）/ P（助詞）/ "
            "AXD（助動詞）。" + _MSRA_NER_HINT
        )
    return "請沿用輸入標注的既有標籤體系，不要自創標籤名。"


def _render_segment_lines(segments: list[dict]) -> str:
    """把 sidecar segments 渲染為 LLM 可讀的逐段標注清單（壓縮格式）。"""
    lines: list[str] = []
    for seg in segments:
        seg_index = seg.get("index", "?")
        text_index = seg.get("text_index", "?")
        source = str(seg.get("source_text") or "")
        tok = seg.get("tok") or []
        pos = seg.get("pos") or []
        ner = seg.get("ner") or []
        pairs = " ".join(f"{t}/{p}" for t, p in zip(tok, pos)) or "（無 tok/pos）"
        body = f"【段 {text_index}】（seg{seg_index}）\n源文：{source}\ntok/pos：{pairs}"
        spans = [
            f"{n[0]}/{n[1]}"
            for n in ner
            if isinstance(n, (list, tuple)) and len(n) >= 2 and isinstance(n[0], str)
        ]
        if spans:
            body += f"\nner：{', '.join(spans)}"
        lines.append(body)
    return "\n\n".join(lines)


def annotate_text_indices(
    segments: list[dict], text_segment_indices: Sequence[int]
) -> list[dict]:
    """為 sidecar segments 注入 ``text_index``（text_segments 過濾後序）。

    ``text_segment_indices`` 為章內非空段（``chapter.text_segments``）的
    ``segment.index`` 值序列（依 text_segments 序）；text_index = 該 index
    在序列中的位置。

    **T05 index 同構（2026-08-13）**：sidecar segments 全量（含空段）或
    子集（舊檔）皆可正確計算——**消費端一律以 index 值查序，禁用數組
    位置**（過濾空段後數組位置 ≠ index 值）。空段（index 不在序列中）
    不注入 text_index。已帶 text_index 的段保持原值（scope 過濾後仍保留
    章內真實序）。回傳新 dict 清單，不 mutate 輸入。
    """
    order = {seg_index: pos for pos, seg_index in enumerate(text_segment_indices)}
    out: list[dict] = []
    for seg in segments:
        item = dict(seg)
        if "text_index" not in item:
            seg_index = item.get("index")
            pos = order.get(seg_index) if isinstance(seg_index, int) else None
            if pos is not None:
                item["text_index"] = pos
        out.append(item)
    return out


class PosNerRefiner(Agent):
    """把一章的源文 + HanLP 標注送 LLM，取得 POS/NER 修正建議。"""

    def refine_chapter(
        self,
        chapter: Chapter,
        sidecar: dict,
        kinds: list[str],
        confidence_upper: float,
    ) -> list[dict]:
        """審校一章的標注，回傳修正建議清單（結構驗證後）。

        Parameters
        ----------
        chapter: 章物件（提供源文；``chapter.text_segments`` 與 sidecar
            segments 依 ``segment.index`` 對齊）。
        sidecar: 該章 nlp sidecar（``{"chapter", "segments": [...]}``）；
            text_index 依 ``segment.index`` 在 ``chapter.text_segments`` 的位置
            注入，不能由 sidecar 陣列位置推斷。
        kinds: 本次要審校的類型（``["pos"]`` 或 ``["pos", "ner"]``）。
        confidence_upper: confidence 門檻（提示模型；套用判定在 apply_fixes）。

        單批（refine_batch_size 段）結構無效或 LLM 呼叫失敗 → 該批回退
        空清單，不中斷整章（Agent 契約）。
        """
        src_by_index = {seg.index: seg.source for seg in chapter.text_segments}
        segments = []
        for seg in annotate_text_indices(
            sidecar.get("segments") or [],
            [s.index for s in chapter.text_segments],
        ):
            seg_index = seg.get("index")
            source = src_by_index.get(seg_index, "") if isinstance(seg_index, int) else ""
            segments.append(dict(seg, source_text=source))
        batch_size = max(1, int(self.config.nlp.refine_batch_size))
        fixes: list[dict] = []
        for start in range(0, len(segments), batch_size):
            batch = segments[start : start + batch_size]
            if not any(seg.get("tok") for seg in batch):
                continue  # 無 tok 段不送 LLM（表紙/目次等，省 token）
            system = prompts.render("ner_pos_refine_system", src=self.src, tgt=self.tgt)
            user = prompts.render(
                "ner_pos_refine_user",
                src=self.src,
                tgt=self.tgt,
                tagset_hint=_tagset_hint(self.src),
                chapter=chapter.index,
                n=len(batch),
                segments=_render_segment_lines(batch),
            )
            items = self._ask_json(
                system,
                user,
                tier=self.config.nlp.refine_tier,
                key="fixes",
                default=[],
            )
            try:
                fixes.extend(self._validate_fixes(items, kinds))
            except RefineOutputError:
                continue  # 該批結構無效 → 捨棄整批，不中斷
        return fixes

    @staticmethod
    def _validate_fixes(items: Any, kinds: list[str]) -> list[dict]:
        """校驗模型回傳的 fixes（沿 reviewer.py 協議錯誤模式）。

        任一 fix 結構無效 → 拋 ``RefineOutputError``（整批捨棄，由呼叫方
        回退空清單）；全部合法 → 回傳正規化後的建議清單。

        ``from``：現標注（from-match 防錯位）。**POS 與 NER 皆必填**
        （P1-1：NER 修正只能改既有 span 型別，from:null 直接拒絕）。
        """
        if not isinstance(items, list):
            raise RefineOutputError("fixes_not_list")
        if any(not isinstance(item, dict) for item in items):
            raise RefineOutputError("fix_not_object")
        validated: list[dict] = []
        for item in items:
            kind = item.get("kind")
            if kind not in kinds:
                raise RefineOutputError("invalid_fix_kind")
            target = item.get("target")
            if not isinstance(target, str) or not target.strip():
                raise RefineOutputError("invalid_fix_target")
            to_tag = item.get("to")
            if not isinstance(to_tag, str) or not to_tag.strip():
                raise RefineOutputError("invalid_fix_to")
            from_tag = item.get("from")
            if not isinstance(from_tag, str) or not from_tag.strip():
                raise RefineOutputError("invalid_fix_from")
            confidence = item.get("confidence")
            if (
                isinstance(confidence, bool)
                or not isinstance(confidence, (int, float))
                or not 0 <= confidence <= 1
            ):
                raise RefineOutputError("invalid_fix_confidence")
            occurrences = item.get("occurrences")
            if not isinstance(occurrences, list) or not occurrences:
                raise RefineOutputError("invalid_fix_occurrences")
            for occ in occurrences:
                if not isinstance(occ, dict):
                    raise RefineOutputError("invalid_fix_occurrence")
                for field in _OCCURRENCE_FIELDS:
                    value = occ.get(field)
                    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                        raise RefineOutputError("invalid_fix_occurrence")
            scope = item.get("scope")
            if scope not in ("global", "local"):
                raise RefineOutputError("invalid_fix_scope")
            comment = item.get("comment")
            if not isinstance(comment, str):
                raise RefineOutputError("invalid_fix_comment")
            validated.append(
                {
                    "kind": kind,
                    "target": target.strip(),
                    "to": to_tag.strip(),
                    "from": from_tag.strip(),  # P1-1：from 必填（pos/ner 皆然），上方已拒絕 None
                    "occurrences": occurrences,
                    "scope": scope,
                    "confidence": float(confidence),
                    "comment": comment.strip(),
                }
            )
        return validated


def _occurrence_int(occ: dict, field: str) -> int:
    """讀取 occurrence 欄位並強制為非 bool 整數；非法拋 ValueError。"""
    value = occ.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"occurrence.{field} 須為非負整數")
    return value


def _now() -> str:
    """返回可讀的本地 ISO 時間戳（與 corrections 條目同格式）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def apply_fixes(
    segments: list[dict],
    fixes: list[dict],
    corrections: dict,
    *,
    chapter: int,
    kinds: list[str],
    confidence_upper: float,
    source: str = "prepare-nlp",
    mark_refined: bool = True,
    source_digest: str = "",
) -> tuple[list[dict], list[dict]]:
    """把 LLM 修正建議寫入 corrections（**只寫 corrections，不動 sidecar**）。

    Parameters
    ----------
    segments: 本次套用範圍的 sidecar segments（含 ``text_index``；由
        ``annotate_text_indices`` 注入）。不在範圍內的 segment 之修正
        不會被套用（scope 防護）。
    fixes: ``PosNerRefiner.refine_chapter`` 驗證後的建議。
    corrections: 被就地更新的 corrections dict（單檔、POS+NER 合一）。
    chapter: 本章編號。
    kinds: 本次允許的類型（prepare-nlp = ["pos"]；review-nlp = ["pos","ner"]）。
    confidence_upper: 套用門檻；``confidence >= 門檻`` 回傳列入 applied。
    source: provenance（"prepare-nlp" | "review-nlp"）。
    mark_refined: 是否記錄本章 refine provenance。全章 pass（prepare-nlp
        全書 / review-nlp 全章）為 True；scope 限定（--sentence/--paragraph）
        為 False——範圍 refine 不代表整章已完成全書 pass。
    source_digest: 本次 refine 所依的 sidecar raw digest（P1-2：寫入
        ``refined[chapter].source_digest``；源文變更 → digest 變 →
        is_refined 判 False → LLM refine 重跑）。

    Returns
    -------
    (applied, low_conf): 高 confidence（``>= confidence_upper``，消費端
    會套用）與低 confidence（``< confidence_upper``，留檔不套用）的條目
    清單，供 CLI 印 diff。
    """
    seg_by_index = {seg.get("index"): seg for seg in segments}
    applied: list[dict] = []
    low_conf: list[dict] = []
    for fix in fixes:
        entry = _build_entry(
            fix,
            segments,
            seg_by_index,
            chapter=chapter,
            kinds=kinds,
            source=source,
        )
        if entry is None:
            continue
        status = ledger.upsert_entry(corrections, entry)
        if status == "written":
            if entry.get("confidence", 0.0) >= confidence_upper:
                applied.append(entry)
            else:
                low_conf.append(entry)
    if mark_refined:
        ledger.mark_refined(
            corrections, chapter, kinds, source_digest=source_digest
        )
    return applied, low_conf


def _build_entry(
    fix: dict,
    segments: list[dict],
    seg_by_index: dict,
    *,
    chapter: int,
    kinds: list[str],
    source: str,
) -> dict | None:
    """把單條建議轉為 corrections 條目（防禦性驗證 + from-match）。

    任一 occurrence 無法驗證（segment 不在範圍 / text_index 不符 /
    from 不匹配 / token 越界）→ 該 occurrence 被丟棄；全部丟棄 →
    回傳 None（整條不寫）。
    """
    kind = fix.get("kind")
    if kind not in kinds or kind not in ("pos", "ner"):
        return None
    target = fix.get("target")
    to_tag = fix.get("to")
    from_tag = fix.get("from")
    confidence = fix.get("confidence")
    if not isinstance(target, str) or not target:
        return None
    if not isinstance(to_tag, str) or not to_tag:
        return None
    if not isinstance(from_tag, str) or not from_tag:
        return None  # P1-1：POS/NER from 皆必填（NER 只能改既有 span 型別）
    if from_tag == to_tag:
        return None  # 無效修正（to == from），不寫
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        return None
    scope = fix.get("scope")
    if scope not in ("global", "local"):
        return None
    occurrences = fix.get("occurrences")
    if not isinstance(occurrences, list) or not occurrences:
        return None

    valid: list[dict] = []
    for occ in occurrences:
        if not isinstance(occ, dict):
            continue
        try:
            chapter_i = _occurrence_int(occ, "chapter")
            text_i = _occurrence_int(occ, "text_index")
            seg_i = _occurrence_int(occ, "segment_index")
            token_i = _occurrence_int(occ, "token")
        except ValueError:
            continue
        if chapter_i != chapter:
            continue
        seg = seg_by_index.get(seg_i)
        if seg is None:
            continue
        if seg.get("text_index") is not None and text_i != seg.get("text_index"):
            continue
        if not _from_matches(seg, kind, target, from_tag, token_i):
            continue
        valid.append(
            {
                "chapter": chapter_i,
                "text_index": text_i,
                "segment_index": seg_i,
                "token": token_i,
            }
        )
    if not valid:
        return None
    return {
        "kind": kind,
        "target": target,
        "to": to_tag,
        "from": from_tag,
        "occurrences": valid,
        "scope": scope,
        "confidence": float(confidence),
        "comment": str(fix.get("comment") or ""),
        "source": source,
        "updated_at": _now(),
    }


def _from_matches(seg: dict, kind: str, target: str, from_tag: str, token_i: int) -> bool:
    """from-match 驗證：現標注 == from 才套用（防錯位，Oracle #3）。

    pos：token 表層 == target 且 ``seg.pos[token_i] == from``；ner：token
    表層 == target 且該段 ner span 中存在 surface == target 且型別 ==
    from 的 span（**P1-1：from 必填——只改既有 span 型別，from:null
    不套用**）。
    """
    if kind == "pos":
        tok_list = seg.get("tok") or []
        pos_list = seg.get("pos") or []
        return (
            token_i < len(tok_list)
            and tok_list[token_i] == target
            and token_i < len(pos_list)
            and pos_list[token_i] == from_tag
        )
    tok_list = seg.get("tok") or []
    if token_i >= len(tok_list) or tok_list[token_i] != target:
        return False
    ner_list = seg.get("ner") or []
    return any(
        isinstance(span, (list, tuple))
        and len(span) >= 2
        and span[0] == target
        and span[1] == from_tag
        for span in ner_list
    )


def _corrections_fixes_for_chapter(corrections: dict, chapter: int, kind: str) -> dict:
    """把 corrections 中高 confidence 條目依 ``segment_index`` 展開為可套用修正。

    ``kind`` 為 "pos" / "ner"（corrections 條目帶 ``kind`` 欄位，v12 合一）；
    低 confidence（``confidence < threshold`` 由呼叫方過濾）與缺 to 欄位的
    條目不套用。
    """
    fixes_by_segment: dict = {}
    for entry in corrections.get("entries", []):
        if entry.get("kind") != kind:
            continue
        tag = entry.get("to")
        if not isinstance(tag, str) or not tag:
            continue
        target = entry.get("target")
        from_tag = entry.get("from")
        if not isinstance(target, str):
            continue
        if from_tag is not None and not isinstance(from_tag, str):
            continue
        for occ in entry.get("occurrences", []):
            if not isinstance(occ, dict):
                continue
            if occ.get("chapter") != chapter:
                continue
            try:
                text_i = _occurrence_int(occ, "text_index")
                seg_i = _occurrence_int(occ, "segment_index")
                token_i = _occurrence_int(occ, "token")
            except ValueError:
                continue
            fixes_by_segment.setdefault(seg_i, []).append(
                {
                    "text_index": text_i,
                    "token": token_i,
                    "target": target,
                    "from": from_tag,
                    "to": tag,
                }
            )
    return fixes_by_segment


def apply_pos_ner_overlay(
    sidecar: dict,
    corrections: dict,
    *,
    threshold: float = 0.9,
    text_segment_indices: Sequence[int],
) -> dict:
    """消費端即時純函數：依 corrections 覆寫 sidecar segments 的 pos/ner 欄位。

    - **不寫檔、不寫 sidecar**（v12 硬改）；輸入 sidecar 不被 mutate；
    - 只套用 ``confidence >= threshold`` 的條目（低 confidence 不套用，
      與 ``--show-low`` 掃描同一門檻語意）；
    - 每個 occurrence 需 from-match（現標注 == entry.from 才改，防錯位；
      **P1-1：POS/NER from 皆必填**，from:null 不套用）；
    - occurrence 雙 key 驗證：``text_index`` 以 ``text_segment_indices``
      （章內非空段 index 值序列，與 ``annotate_text_indices`` 同序）查
      segment 的過濾後位置——**T05：禁用 sidecar 數組位置**（全量 sidecar
      含空段後位置 ≠ 過濾後序）；
    - 不寫 confidence/provenance 進 sidecar（V1 schema 不遷移，Oracle #1）；
    - ``lexical_evidence`` 依覆寫後 segments 重聚（runner 同源聚合），
      使 extractor 間接通道吃到修正後標注；
    - 回傳新 dict（套用後的 sidecar 形狀）。

    ``threshold`` 由消費端（translate）以 ``config.nlp.confidence_upper``
    傳入；缺省 0.9 與 config 預設一致。
    """
    if not isinstance(sidecar, dict):
        raise ValueError("invalid_sidecar")
    rebuilt = dict(sidecar)
    chapter = sidecar.get("chapter")
    segments = [dict(seg) for seg in (sidecar.get("segments") or [])]
    order = {seg_index: pos for pos, seg_index in enumerate(text_segment_indices)}
    if isinstance(chapter, int):
        applied_entries = [
            entry
            for entry in corrections.get("entries", [])
            if entry.get("confidence", 0.0) >= threshold
        ]
        pos_fixes = _corrections_fixes_for_chapter(
            {"entries": applied_entries}, chapter, "pos"
        )
        ner_fixes = _corrections_fixes_for_chapter(
            {"entries": applied_entries}, chapter, "ner"
        )
    else:
        pos_fixes, ner_fixes = {}, {}
    for seg in segments:
        seg_index = seg.get("index")
        text_index = order.get(seg_index) if isinstance(seg_index, int) else None
        pos_list = list(seg.get("pos") or [])
        tok_list = list(seg.get("tok") or [])
        ner_list = [
            list(span)
            for span in (seg.get("ner") or [])
            if isinstance(span, (list, tuple))
        ]
        for fix in pos_fixes.get(seg_index, []):
            if (
                fix["from"] is not None
                and text_index is not None
                and fix["text_index"] == text_index
                and fix["token"] < len(pos_list)
                and fix["token"] < len(tok_list)
                and tok_list[fix["token"]] == fix["target"]
                and pos_list[fix["token"]] == fix["from"]
            ):
                pos_list[fix["token"]] = fix["to"]
        for fix in ner_fixes.get(seg_index, []):
            if (
                fix["from"] is None  # P1-1：from:null 不套用（無法 from-match）
                or text_index is None
                or fix["text_index"] != text_index
                or fix["token"] >= len(tok_list)
                or tok_list[fix["token"]] != fix["target"]
            ):
                continue
            for span in ner_list:
                if len(span) >= 2 and span[0] == fix["target"] and span[1] == fix["from"]:
                    span[1] = fix["to"]
        seg["pos"] = pos_list
        seg["ner"] = ner_list
    rebuilt["segments"] = segments
    rebuilt["lexical_evidence"] = aggregate_chapter(segments)
    return rebuilt


__all__ = [
    "PosNerRefiner",
    "RefineOutputError",
    "annotate_text_indices",
    "apply_fixes",
    "apply_pos_ner_overlay",
]

"""LLM 修正 POS/NER 標注核心（REDESIGN 閉環）。

- ``PosNerRefiner``：逐章把源文 + HanLP 標注送 LLM，取得修正建議
  （必帶 occurrence 四元定位：chapter/text_index/segment_index/token）。
- ``apply_fixes``：把建議寫入 corrections.json（**只寫 corrections，不動
  sidecar**）；confidence ≥ 門檻由消費端套用，低於門檻留檔帶 key 不套用
  （``--show-low`` 掃描）；from-match 驗證防錯位。
- ``apply_pos_overlay``：**消費端即時純函數**——輸入 sidecar raw +
  corrections，回傳套用後的 sidecar 形狀 dict（**不寫檔、不寫 sidecar**）。

REDESIGN（2026-08-13）：sidecar = 只讀 raw baseline（HanLP runner 唯一
寫入者）；POS 修正只寫 ``corrections["pos"]`` 並由 overlay 消費；NER 修正
走 HanLP ``dict_tags`` 通道，不由 overlay 覆寫。與 glossary.db 零耦合
（corrections 是獨立 SSOT，見 ``ledger.py``）；Agent 契約：``_ask_json``
失敗回退不中斷、stage 自動（類名）。
"""

from __future__ import annotations

import re
import xml.sax.saxutils as _saxutils
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from ..agents import prompts
from ..agents.base import Agent
from ..ingest.epub_reader import ruby_clean_to_bearing, strip_ruby_markers
from ..ingest.models import Chapter
from . import ledger
from .runner import aggregate_chapter

#: occurrence 四元欄位（與 SegmentRef.ref = ch{N}:text{M}:seg{K} 同構）。
_OCCURRENCE_FIELDS = ("chapter", "text_index", "segment_index", "token")

#: BMESO 標注集（REDESIGN 契約 3，NER dict_tags 用）：O（非實體）|
#: [BMESI]-TYPE（實體；B/M/E/S + I 相容 IOBES，TYPE ∈ PERSON/LOCATION/...）。
#: **不是** corrections 的 msra span label——兩層別混（v12 語已 DEPRECATED）。
#: **A2（2026-08-16 主上裁示）**：TYPE 放寬自由 label——``PERSON:FEMALE``
#: （TYPE:SUBTYPE）與純字母 label（``BODY``）實錘可行，字元集
#: ``[A-Za-z0-9_:]+``（含冒號/底線/數字）。
_BMESO_TAG_RE = re.compile(r"^(?:O|[BMESI]-[A-Za-z0-9_:]+)$")

#: 髒 token 偵測（真實語料實錘：ZH ch4 出現 ``'&#8211'`` HTML 實體殘留被當
#: 實體）：target 不含任何 CJK/假名/拉丁字母 → 視為髒 token，derivation 跳過
#: 不崩潰（「註記跳過不崩潰」，2026-08-13 審查收斂）。
_DIRTY_TOKEN_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7afa-zA-Z]")


def escape_ner_attr(value: str) -> str:
    """XML 屬性值轉義（含外層引號），供直接嵌入 ``attr={escape_ner_attr(v)}``。

    使用 ``xml.sax.saxutils.quoteattr``——自動選擇單/雙引號避免值內引號衝突，
    並轉義 ``&``/``<``/``>`` 等。回傳值**已含引號**，嵌入時勿再加引號
    （如 ``f' attr={escape_ner_attr(extra)}'`` → `` attr="full name"`` 或
    `` attr='a"b'``）。
    """
    return _saxutils.quoteattr(value)


#: 内联 NER 标注标签（apply-nlp 写入 segment.source_annotated，F1/F2）。
#: 形如 ``<X-NER type="{TYPE}[/{SUBTYPE}]" gender="{GENDER}" extra="{EXTRA}" alias-to="{ALIAS_TO}">SURFACE</X-NER>``；空属性省略。
_XNER_RE = re.compile(r"<X-NER[^>]*>([^<]*)</X-NER>")
#: 残留裸标签（模型可能输出未闭合的 ``<X-NER ...>``）。
_XNER_BARE_RE = re.compile(r"<X-NER[^>]*>")
#: 残留裸闭标签（模型可能输出残缺的 ``</X-NER>``，或嵌套处理后留下的孤立闭标签）。
_XNER_CLOSE_RE = re.compile(r"</X-NER\s*>")


def strip_inline_ner(text: str) -> str:
    """剥除译文里残留的内联 NER 标注标签，保留实体本名（inner text）。

    用于 F2 泄漏安全网：源文（输入）含 ``<X-NER>`` 标注，但译文（输出）必须是
    纯中文、不含标签。模型偶尔会把标签照抄进译文，此函数强制剥离。

    - 完整 ``<X-NER ...>inner</X-NER>`` → ``inner``（inner 已 escape，不含原始 ``<``）。
    - 残留未闭合 ``<X-NER ...>`` → 直接删除（防模型输出残缺开标签）。
    - 残留未配对 ``</X-NER>`` → 直接删除（防模型输出残缺闭标签，或嵌套处理后
      留下的孤立闭标签，如 ``<X-NER A><X-NER B>甲</X-NER></X-NER>`` 最终只剩
      ``甲``）。
    - 不影响正常中文（仅匹配 ``<X-NER`` 前缀）。
    """
    text = _XNER_RE.sub(r"\1", text)
    text = _XNER_BARE_RE.sub("", text)
    text = _XNER_CLOSE_RE.sub("", text)
    return text


def escape_ner_text(value: str) -> str:
    """XML 文字內容轉義（``&``/``<``/``>``），用於 ``<X-NER>...</X-NER>`` 的實體內文。"""
    return _saxutils.escape(value)


def is_valid_ner_tag(tag: str) -> bool:
    """BMESO 標注是否為合法實體 tag（``O | [BMESI]-TYPE`` 且非 ``O``）。

    CLI（``nlp fix`` 術語 type 派生 label 經 ``S-`` 前綴套用）與
    ``validate_ner_dict_tag_items`` 共用同一規則；``O`` 是合法 BMESO 標注
    但**不是實體修正**（nlp fix 不接受標 O）。
    """
    return bool(_BMESO_TAG_RE.match(tag)) and tag != "O"


class RefineOutputError(ValueError):
    """NLP 標注修正模型返回了結構無效的輸出（沿 reviewer.py 協議錯誤模式）。"""

    def __init__(self, reason: str):
        super().__init__(f"標注修正輸出協議錯誤：{reason}")
        self.reason = reason


def _tagset_hint(src: str) -> str:
    """依源語言返回可用 POS 標籤白名單提示（非窮舉，僅引導 LLM 選標籤）。

    實作不維護完整 tagset 表（repo 現況：runner 僅用 N 前綴判斷名詞）；
    提示收斂到常見標籤，避免 LLM 自創標籤名。NER 標注空間提示在
    ``NER_REFINE_INSTRUCTION``（BMESO），不在此處（v12 msra span 語已
    DEPRECATED by REDESIGN 契約 3）。
    """
    if src == "zh":
        return (
            "常見 CTB 詞性：NN（名詞）/ NR（專有名詞）/ NT（時間名詞）/ PN（代詞）/ "
            "VV（動詞）/ VA（形容詞）/ AD（副詞）/ P（介詞）/ DEC、DEG（的）/ "
            "SP（句末助詞）。"
        )
    if src == "ja":
        return (
            "常見 NPCMJ 詞性：N（普通名詞）/ NPR（固有名詞）/ N-MENTION（被引述名詞）/ "
            "PN（代詞）/ V（動詞）/ AXD（形容詞）/ AD（副詞）/ P（助詞）/ "
            "AXD（助動詞）。"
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


def annotate_text_indices(segments: list[dict], text_segment_indices: Sequence[int]) -> list[dict]:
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
        """審校一章的 POS 標注，回傳修正建議清單（向後相容包裝）。

        NER dict_tags 修正（REDESIGN 契約 3）請用 ``refine_chapter_with_ner``；
        本方法維持既有簽名與回傳（``list[dict]`` = POS fixes），既有呼叫方
        （test_refine / test_nlp_real / 外部 API）不破。
        """
        pos_fixes, _ = self.refine_chapter_with_ner(chapter, sidecar, kinds, confidence_upper)
        return pos_fixes

    def refine_chapter_with_ner(
        self,
        chapter: Chapter,
        sidecar: dict,
        kinds: list[str],
        confidence_upper: float,
        context_sidecars: Sequence[dict] | None = None,
    ) -> tuple[list[dict], list[dict]]:
        """審校一章的標注，回傳 ``(pos_fixes, ner_dict_tag_entries)``。

        Parameters
        ----------
        chapter: 章物件（提供源文；``chapter.text_segments`` 與 sidecar
            segments 依 ``segment.index`` 對齊）。
        sidecar: 該章 nlp sidecar（``{"chapter", "segments": [...]}``）；
            text_index 依 ``segment.index`` 在 ``chapter.text_segments`` 的位置
            注入，不能由 sidecar 陣列位置推斷。
        kinds: 本次要審校的類型（``["pos"]`` 或 ``["pos", "ner"]``）；含
            ``"ner"`` 才解析 ``ner_dict_tags`` 通道（Oracle #4：prepare-nlp
            只修 POS，review-nlp 修 pos+ner）。
        confidence_upper: confidence 門檻（提示模型；套用判定在 apply_fixes）。

        回傳 ``(pos_fixes, ner_dict_tag_entries)``：POS fixes 走既有
        ``_validate_fixes`` 驗證（pos_fixes 條目維持 ``{kind:"pos", target,
        from, to, occurrences, scope, confidence, comment}`` 形狀）；NER
        dict_tags 走 ``validate_ner_dict_tag_items`` 最小規則 +
        ``derive_ner_dict_tag_entries`` N-gram derivation（on-disk 形狀
        ``{tokens, tags}``，供 CLI ``upsert_ner_dict_tag`` 分流；comment
        不落盤）。
        ``context_sidecars`` 是全書 sidecar；提供時 NER 建議會由本章錨段擴散至
        全書共享語境，未提供時保留只掃本章的向後相容行為。

        單批（refine_batch_size 段）結構無效或 LLM 呼叫失敗 → 該批回退
        空清單，不中斷整章（Agent 契約）；兩通道分流——POS 結構無效整批
        捨棄（既有語意），NER 結構無效只捨棄該批 NER、POS 不受影響。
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
        want_ner = "ner" in kinds
        ner_instruction = (
            prompts.NER_REFINE_INSTRUCTION if want_ner else prompts.NER_REFINE_DISABLED
        )
        fixes: list[dict] = []
        ner_entries: list[dict] = []
        for start in range(0, len(segments), batch_size):
            batch = segments[start : start + batch_size]
            if not any(seg.get("tok") for seg in batch):
                continue  # 無 tok 段不送 LLM（表紙/目次等，省 token）
            system = prompts.render(
                "ner_pos_refine_system",
                src=self.src,
                tgt=self.tgt,
                ner_instruction=ner_instruction,
            )
            user = prompts.render(
                "ner_pos_refine_user",
                src=self.src,
                tgt=self.tgt,
                tagset_hint=_tagset_hint(self.src),
                chapter=chapter.index,
                n=len(batch),
                segments=_render_segment_lines(batch),
            )
            data = self._ask_json(
                system,
                user,
                tier=self.config.nlp.refine_tier,
                key=None,
                default={},
            )
            if not isinstance(data, dict):
                data = {}
            # POS 通道（S-1，2026-08-15 ora-1）：只收 pos_fixes key——wire-format
            # fixes fallback 已刪，舊 kind=ner 形狀不得再穿過驗證靜默丟棄。
            pos_items = data.get("pos_fixes", [])
            try:
                fixes.extend(self._validate_fixes(pos_items))
            except RefineOutputError:
                continue  # 該批結構無效 → 捨棄整批（含 NER），不中斷
            if want_ner:
                try:
                    ner_items = validate_ner_dict_tag_items(data.get("ner_dict_tags", []))
                    ner_entries.extend(
                        derive_ner_dict_tag_entries(batch, ner_items, sidecars=context_sidecars)
                    )
                except RefineOutputError:
                    pass  # 該批 NER 結構無效 → 捨棄該批 NER，不中斷
        return fixes, ner_entries

    @staticmethod
    def _validate_fixes(items: Any) -> list[dict]:
        """校驗模型回傳的 POS fixes（沿 reviewer.py 協議錯誤模式）。

        **POS 通道專用**（P1-1）：只收 ``kind == "pos"``——review-nlp 的
        ``kinds=["pos","ner"]`` 也不得讓 kind=ner 偷渡（NER 走
        ``validate_ner_dict_tag_items`` 通道，此處不收）。任一 fix 結構無效
        → 拋 ``RefineOutputError``（整批捨棄，由呼叫方回退空清單）；全部
        合法 → 回傳正規化後的建議清單。

        ``from``：現標注（from-match 防錯位），必填（每 token 都有現 pos
        標注可對）。
        """
        if not isinstance(items, list):
            raise RefineOutputError("fixes_not_list")
        if any(not isinstance(item, dict) for item in items):
            raise RefineOutputError("fix_not_object")
        validated: list[dict] = []
        for item in items:
            kind = item.get("kind")
            if kind != "pos":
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


def validate_ner_dict_tag_items(items: Any) -> list[dict]:
    """驗證 LLM 回傳的 ``ner_dict_tags``（最小規則，獨立於 ``_validate_fixes``）。

    每條 = ``{"target": str, "tags": [str, ...], "comment": str?}``——LLM 只給
    target + 正確 BMESO tags，N-gram 前後文由 T08 依 sidecar 補齊（REDESIGN
    契約 3「N-gram 上下文取法」，**不由 LLM 自造**）。

    最小規則（T08 prd「驗證最小規則」，任一違反 → 拋 ``RefineOutputError``，
    整批捨棄、回退空清單，Agent 契約不中斷）：
    - items 必須是 list；
    - target 非空字串；
    - tags 非空字串陣列；
    - 每個 tag 匹配 ``_BMESO_TAG_RE``（O | [BMESI]-TYPE）；
    - 至少一個 tag 非 O。

    ``len(tokens) == len(tags)`` 的等長檢查在 ``derive_ner_dict_tag_entries``
    （tokens 由 T08 依 sidecar 產出後才可比對）。
    """
    if not isinstance(items, list):
        raise RefineOutputError("ner_dict_tags_not_list")
    if any(not isinstance(item, dict) for item in items):
        raise RefineOutputError("ner_dict_tag_not_object")
    validated: list[dict] = []
    for item in items:
        target = item.get("target")
        if not isinstance(target, str) or not target.strip():
            raise RefineOutputError("invalid_ner_target")
        tags = item.get("tags")
        if not isinstance(tags, list) or not tags:
            raise RefineOutputError("invalid_ner_tags")
        if any(not isinstance(tag, str) or not tag.strip() for tag in tags):
            raise RefineOutputError("invalid_ner_tag")
        if any(not _BMESO_TAG_RE.match(tag.strip()) for tag in tags):
            raise RefineOutputError("invalid_ner_tag")
        if all(tag.strip() == "O" for tag in tags):
            raise RefineOutputError("ner_tags_all_o")
        comment = item.get("comment")
        if comment is not None and not isinstance(comment, str):
            raise RefineOutputError("invalid_ner_comment")
        validated.append(
            {
                "target": target.strip(),
                "tags": [tag.strip() for tag in tags],
                "comment": comment if isinstance(comment, str) else "",
            }
        )
    return validated


def _ngram_window(tok: Sequence[str], i: int) -> tuple[list[str], str]:
    """依 token 位置取 N-gram 窗口與語境側。

    - i >= 2 → ``[tok[i-2], tok[i-1], tok[i]]``（2 prefix + target），
      語境側 = ``"prefix"``；
    - i < 2（段首 / 前文不足）→ ``[tok[i], tok[i+1], tok[i+2]]``（target +
      2 suffix，段尾不足取可用長度），語境側 = ``"suffix"``。
    """
    if i >= 2:
        return [tok[i - 2], tok[i - 1], tok[i]], "prefix"
    return [tok[i]] + list(tok[i + 1 : i + 3]), "suffix"


def _first_occurrence(segments: Sequence[dict], target: str) -> tuple[dict | None, int | None]:
    """在 segments 的 tok 序中找 target 首個出現，回傳 ``(segment, index)``。"""
    for seg in segments:
        tok = seg.get("tok") or []
        for i, token in enumerate(tok):
            if token == target:
                return seg, i
    return None, None


def scan_shared_context_ngrams(
    sidecars: Sequence[dict],
    anchor_segment: dict,
    term: str,
    *,
    anchor_token_index: int | None = None,
) -> list[list[str]]:
    """全書掃描：找「與錨共享相同 N-gram 語境」的所有出現（人工 + LLM 共用）。

    錨段（``anchor_segment``）是**消歧錨**：從錨段 tok 序列定位 ``term``
    的出現位置 i（**token 序號**，0 起），取錨 N-gram（i >= 2 →
    ``[tok[i-2], tok[i-1], term]``，語境側 = prefix；否則 →
    ``[term, tok[i+1], tok[i+2]]``，語境側 = suffix）。全書各段掃描：凡
    tok 序列中 ``term`` 出現處，依**錨的語境側**取等長候選 N-gram（suffix
    側取 term 之後、prefix 側取 term 之前的語境 token），比對**共享語境
    run**（suffix 側取共同前綴、prefix 側取共同後綴，逐 token 相等）——
    共享語境 ≥ 1 個 token（共享 N-gram 全長 ≥ 2：term + ≥1 語境 token）
    才加入結果。

    **錨定位規則（P1-2；實錘 ZH《那些年》ch4 seg3「杨辰」同段 2 次）**：
    - ``anchor_token_index`` 提供 → **只用該位置**為錨（越界或該位 token
      != term → 拋 ``RefineOutputError``，顯式錯誤非靜默）；
    - 未提供且錨段只出現一次 → 用該次；
    - 未提供且同段多次 → 拋 ``RefineOutputError("ner_anchor_ambiguous")``
      ——LLM/人工未給 token 序號時無法消歧，拒絕而非靜默取首個（避免
      混淆詞全書誤標）。

    **門檻不可降到 1-token**（真書實錘：JA《美人課長》ch4 錨「美佳は服」
    共享「美佳は」5 處標、8 處不標；若門檻只算 term 本身 → 「美佳が/の/
    を/に」全誤標）。**prefix 與 suffix 分開對比**：錨取 2 prefix 時候選
    也只比 prefix 語境；錨取 2 suffix 時候選也只比 suffix 語境，不混比。

    - 候選窗口與錨窗口**等長**（段尾/段首語境不足 → 跳過）；結果去重；
    - 首項恆為錨 N-gram 本身（錨出現必標）；
    - 錨無語境（窗口只有 term，len == 1）→ 回 []——單 token dict 會覆蓋
      全書所有出現，**無法安全擴散**，呼叫方不得寫入。
    """
    anchor_tok = list(anchor_segment.get("tok") or [])
    positions = [i for i, token in enumerate(anchor_tok) if token == term]
    if anchor_token_index is not None:
        # 顯式錨位：越界或該位 token != term → 拋錯（不靜默改取其他位置）
        if anchor_token_index < 0 or anchor_token_index >= len(anchor_tok):
            raise RefineOutputError("ner_anchor_index_out_of_range")
        if anchor_tok[anchor_token_index] != term:
            raise RefineOutputError("ner_anchor_index_mismatch")
        positions = [anchor_token_index]
    if not positions:
        return []  # term 不在錨段 → 無錨可擴散
    if len(positions) > 1:
        raise RefineOutputError("ner_anchor_ambiguous")
    anchor_window, side = _ngram_window(anchor_tok, positions[0])
    if len(anchor_window) < 2:
        return []  # 錨無語境（窗口只有 term）→ 無法安全擴散
    anchor_ctx = anchor_window[1:] if side == "suffix" else anchor_window[:-1]
    results = [anchor_window]
    seen = {tuple(anchor_window)}
    for sidecar in sidecars:
        for seg in sidecar.get("segments") or []:
            tok = list(seg.get("tok") or [])
            for j, token in enumerate(tok):
                if token != term:
                    continue
                if side == "suffix":
                    cand_ctx = tok[j + 1 : j + 1 + len(anchor_ctx)]
                    if len(cand_ctx) != len(anchor_ctx):
                        continue  # 等長窗口（段尾不足 → 跳過）
                    shared = 0
                    for a, c in zip(anchor_ctx, cand_ctx):
                        if a != c:
                            break
                        shared += 1
                    if shared < 1:
                        continue  # 門檻：共享 N-gram 全長 ≥ 2（term + ≥1 語境 token）
                    cand_window = [term] + list(cand_ctx)
                else:
                    if j < len(anchor_ctx):
                        continue  # 前文不足（等長窗口）→ 跳過
                    cand_ctx = tok[j - len(anchor_ctx) : j]
                    shared = 0
                    for a, c in zip(reversed(anchor_ctx), reversed(cand_ctx)):
                        if a != c:
                            break
                        shared += 1
                    if shared < 1:
                        continue
                    cand_window = list(cand_ctx) + [term]
                key = tuple(cand_window)
                if key in seen:
                    continue
                seen.add(key)
                results.append(cand_window)
    return results


def bmeso_tags_for_surface(label: str, width: int) -> list[str]:
    """依錯切窗口寬度產 BMESO tags（A2，nlp fix 術語 type 派生 label）。

    width==1 → ``["S-<label>"]``；width==2 → ``["B-<label>", "E-<label>"]``；
    width>=3 → ``["B-<label>", "M-<label>"..., "E-<label>"]``（BMESO 標注集，
    M = 中間 token）。
    """
    if width <= 0:
        raise ValueError("surface 錯切窗口寬度須 ≥ 1")
    if width == 1:
        return [f"S-{label}"]
    return [f"B-{label}"] + [f"M-{label}"] * (width - 2) + [f"E-{label}"]


def _token_index_at(offsets: Sequence[int], tok: Sequence[str], char_pos: int) -> int | None:
    """回傳涵蓋 ``char_pos`` 的 token index（tokens 分割源文；空 token 不涵蓋）。"""
    for i, off in enumerate(offsets):
        if off <= char_pos < off + len(tok[i]):
            return i
    return None


def segment_surface_spans(
    tok: Sequence[str],
    source: str,
    surface: str,
) -> list[dict]:
    """段內 surface 每次出現（A2，tokens-join 定位基礎；partial 錨定 v2）。

    **保真守則（2026-08-16 partial 放寬）**：不再要求 ``"".join(tok) ==
    source`` 嚴格相等才計算；改為**座標保守契約**——surface 每個出現要求
    ``source[:surface_end] == "".join(tok)[:surface_end]``（surface 結尾前
    source/join 逐字元相等）才接受。缺的是 surface 後方（エピローグ標題錯切
    缺結尾 ``】``）可接受；surface 前方缺字/插字/替換 → 安全跳過該出現
    （不靜默錯標）。每筆回傳
    ``{"offset", "start_tok", "end_tok", "window", "surface_offset"}``：

    - ``offset``：surface 在 source 的起始字元偏移；
    - ``start_tok``/``end_tok``：minimal covering token 窗口
      （``tok[start_tok:end_tok+1]``，surface 字元涵蓋的連續 token；型態 3
      的單 token 內嵌 surface（``……羽根田``）亦正確涵蓋，型態 2/4
      （``田先生……`` / ``田先生、す``）則與型態 1（``田``）各成不同窗口）；
    - ``window``：實際錯切 token 序列；
    - ``surface_offset``：surface 在 ``"".join(window)`` 內的起始字元偏移
      （0 = 從窗口首 token 開頭；型態 1 ``羽根/田`` → 0、型態 3 ``……羽根田``
      → 2、エピローグ ``\u3000与/野莉々/子ルー`` + surface ``与野莉々子`` → 1）。

    真書 ch4 型態 1-4（join==source）與エピローグ標題（join != source，
    缺結尾 ``】``）皆實錘。
    """
    if not surface:
        return []
    joined = "".join(tok)
    offsets: list[int] = []
    acc = 0
    for token in tok:
        offsets.append(acc)
        acc += len(token)
    # ruby-aware：source 可能帶 ``〘…〙`` 注音，匹配在剥离後的乾淨文本上做，
    # 最終 offset 還原回帶 ruby 原文（apply/render 需原文偏移）。
    clean_source = strip_ruby_markers(source)
    spans: list[dict] = []
    pos = clean_source.find(surface)
    while pos != -1:
        end = pos + len(surface)
        # 座標保守契約：surface 結尾前 clean_source/join 逐字元相等（缺的是
        # surface 後方；前方缺字/插字/替換 → 跳過該出現，不靜默錯標）。
        if clean_source[:end] != joined[:end]:
            pos = clean_source.find(surface, end)
            continue
        # token 查找在 clean/tok 空間（pos 為乾淨偏移）；offset 還原為原文偏移。
        start_tok = _token_index_at(offsets, tok, pos)
        end_tok = _token_index_at(offsets, tok, end - 1)
        if start_tok is not None and end_tok is not None and start_tok <= end_tok:
            window = list(tok[start_tok : end_tok + 1])
            spans.append(
                {
                    "offset": ruby_clean_to_bearing(source, pos),
                    "start_tok": start_tok,
                    "end_tok": end_tok,
                    "window": window,
                    "surface_offset": "".join(window).find(surface),
                }
            )
        pos = clean_source.find(surface, end)
    return spans


def collect_surface_variants(
    chapters: Sequence[Chapter],
    sidecars: Sequence[dict],
    surface: str,
) -> list[dict]:
    """掃全書 surface 出現 → 逐型態彙總（nlp fix occurrence 選集掃描，主上裁示 B）。

    每型態 = 一個 minimal covering token 窗口（``tok[start_tok:end_tok+1]``，
    **實際錯切 token 序列**）+ partial 偏移。回傳 ``[{tokens, surface_offset,
    is_partial, occurrences}]``：

    - ``tokens``：錯切窗口（dict_tags key 用實際錯切 token）；
    - ``surface_offset``：surface 在 ``"".join(tokens)`` 內的起始字元偏移
      （**型態分組 key 的一部分**——同 token 序列但不同 partial 偏移 →
      不同型態，避免 ``\u3000与`` 的 partial ``与`` 與其他型態混淆）；
    - ``is_partial``：該型態**任一出現所在段 ``"".join(tok) != source``**
      （錯切段，如エピローグ標題缺結尾 ``】``）→ True。**render-only 判準
      是段級 join 錯切、不是 surface_offset > 0**——型態 3 ``……羽根田``
      （join==source 但 offset=2）is_partial=False，維持 dict_tags 既有
      行為（flow-diagrams D2）；
    - ``occurrences``：該型態出現清單 ``[{chapter, segment, occurrence}]``
      ——``occurrence`` = 段內第 k 次 **surface 出現**（1 起，全 surface
      出現計序、非型態內計序；apply-nlp 以段內 surface 序號消歧，與
      nlp fix 收集同一語意）。

    保真：**座標保守契約**（surface 結尾前 source/join 逐字元相等）的段才
    列入；無 sidecar 章跳過；全書無出現 → ``[]``。回傳順序依 chapter →
    segment → 出現序，確定性。
    """
    sidecars_by_chapter = {
        sidecar.get("chapter"): sidecar
        for sidecar in sidecars
        if isinstance(sidecar, dict) and isinstance(sidecar.get("chapter"), int)
    }
    groups: dict[tuple[tuple[str, ...], int], dict] = {}
    for chapter in chapters:
        sidecar = sidecars_by_chapter.get(chapter.index)
        if sidecar is None:
            continue
        segs_by_index = {s.get("index"): s for s in (sidecar.get("segments") or [])}
        for seg in chapter.segments:
            sidecar_seg = segs_by_index.get(seg.index)
            if sidecar_seg is None:
                continue
            tok = list(sidecar_seg.get("tok") or [])
            source = seg.source or ""
            clean_source = strip_ruby_markers(source)
            spans = segment_surface_spans(tok, source, surface)
            # is_partial 判準為段級 join 錯切（非 ruby 注音）：ruby 原文
            # ``join(tok) != source`` 屬正常，須對乾淨文本比較。
            is_partial = "".join(tok) != clean_source
            for occurrence, span in enumerate(spans, start=1):
                key = (tuple(span["window"]), span["surface_offset"])
                group = groups.setdefault(
                    key,
                    {
                        "tokens": list(key[0]),
                        "surface_offset": key[1],
                        "is_partial": False,
                        "occurrences": [],
                    },
                )
                if is_partial:
                    group["is_partial"] = True
                group["occurrences"].append(
                    {
                        "chapter": chapter.index,
                        "segment": seg.index,
                        "occurrence": occurrence,
                    }
                )
    return list(groups.values())


def locate_surface_span(
    tok: Sequence[str],
    source: str,
    tokens: Sequence[str],
    surface: str,
    occurrence: int,
    *,
    surface_offset: int | None = None,
) -> tuple[int, int] | None:
    """tokens-join length 定位（D2，apply-nlp 用）：回傳 ``(bearing_start,
    bearing_end)`` 或 None。

    ruby-aware：``source`` 可能帶 ``〘…〙`` 注音，匹配在剥离後的乾淨文本上做，
    回傳的偏移為帶 ruby 原文的偏移（``render_source_annotated`` 需原文偏移，
    且 end 須涵蓋注音，否則替換會截斷注音、錯位後續 segment）。

    **partial 渲染（2026-08-16，``surface_offset`` 非 None）**：render-only
    entry 不依賴 sidecar tokenization（oracle P2：retokenization 後窗口
    不匹配即跳過，即使 HanLP NER 已正確）——直接對乾淨文本找第 ``occurrence``
    次 surface 出現，最後驗證乾淨文本命中，再還原為原文 ``(start, end)``。

    **完整 token entry（``surface_offset`` None）**：維持既有行為——
    1. 前置：``"".join(tok) == 乾淨(source)``（保真守則，不符 → None）；
    2. 段內 surface 第 ``occurrence`` 次出現（1 起）；不足 → None；
    3. 該次出現的 minimal covering window != ``tokens`` → None（型態不符）；
    4. ``abs_off = sum(len(t) for t in tok[:start_tok]) +
       "".join(tokens).find(surface)``（tokens-join length，D2）；
    5. 驗證乾淨文本命中，不符 → None；最終還原為原文 ``(start, end)``。
    """
    if not surface or occurrence < 1:
        return None
    clean_source = strip_ruby_markers(source)
    if surface_offset is not None:
        pos = -1
        for _ in range(occurrence):
            pos = clean_source.find(surface, pos + 1)
            if pos == -1:
                return None
        if clean_source[pos : pos + len(surface)] != surface:
            return None
        return (
            ruby_clean_to_bearing(source, pos),
            ruby_clean_to_bearing(source, pos + len(surface)),
        )
    if "".join(tok) != clean_source:
        return None
    spans = segment_surface_spans(tok, source, surface)
    if occurrence > len(spans):
        return None
    span = spans[occurrence - 1]
    if list(span["window"]) != list(tokens):
        return None
    prefix_len = sum(len(token) for token in tok[: span["start_tok"]])
    inner = "".join(tokens)
    inner_off = inner.find(surface)
    if inner_off < 0:
        return None
    clean_abs_off = prefix_len + inner_off
    if clean_source[clean_abs_off : clean_abs_off + len(surface)] != surface:
        return None
    return (
        ruby_clean_to_bearing(source, clean_abs_off),
        ruby_clean_to_bearing(source, clean_abs_off + len(surface)),
    )


def locate_surface_occurrence(
    tok: Sequence[str],
    source: str,
    tokens: Sequence[str],
    surface: str,
    occurrence: int,
    *,
    surface_offset: int | None = None,
) -> int | None:
    """``locate_surface_span`` 的相容薄包裝：回傳 bearing 起始偏移（原契約）。

    新呼叫端（apply-nlp）請直接用 ``locate_surface_span`` 取 ``(start, end)``
    以正確涵蓋 ruby 注音結尾。
    """
    span = locate_surface_span(
        tok, source, tokens, surface, occurrence, surface_offset=surface_offset
    )
    return span[0] if span else None


def _resolve_ner_overlaps(
    replacements: Sequence[tuple[int, int, str]],
) -> list[tuple[int, int, str]]:
    """重疊解析（D5，2026-08-17 強化）：包含→長者勝；交叉/等長重疊→報錯。

    同一 segment 內多 NER 可能重疊（如 ``波多江秀一`` 與其子串
    ``波多江`` / ``江秀一``）。先解析重疊再交給 ``render_source_annotated``
    組裝：

    - **包含關係 → 長者勝**：一條區間 ``[a,b)`` 包含另一條 → 保留較長者、
      丟棄較短者（子串實體視為長實體一部分，不雙標）；
    - **交叉重疊或等長重疊 → 報錯**：兩條互不包含且區間相交（或等長相交）→
      視為衝突，拋 ``ValueError``（不靜默丟失任一真實實體，交由人工
      ``nlp fix`` 消歧）；
    - 完全相同區間 → 去重保留一條。

    輸入先按 ``(start, -length)`` 排序：同 start 長者在前，使「長者勝」在
    單遍掃描中確定（較長者恆先處理，較短者隨後被辨識為被包含而丟棄）。
    """
    items = sorted(replacements, key=lambda r: (r[0], -(r[1] - r[0])))
    result: list[tuple[int, int, str]] = []
    for item in items:
        a0, a1, _ = item
        drop = False
        for i, kept in enumerate(result):
            b0, b1, _ = kept
            if a1 <= b0:
                break  # 已按 start 排序：後續 kept 更右，必不相交
            if b1 <= a0:
                continue
            # 相交
            if a0 <= b0 and a1 >= b1:
                result[i] = item  # 長者（同 start 已在前）取代較短者
                drop = True
                break
            if b0 <= a0 and b1 >= a1:
                drop = True  # 被既有較長者包含 → 丟棄本條
                break
            # 交叉重疊 / 等長重疊（互不包含）→ 衝突
            raise ValueError(
                f"NER 標註重疊衝突：區間 [{a0},{a1}) 與 [{b0},{b1}) 交叉或等長，"
                "無法依長度解析；請用 nlp fix 對該 segment 消歧。"
            )
        if not drop:
            result.append(item)
    return result


def render_source_annotated(
    source: str,
    replacements: Sequence[tuple[int, int, str]],
) -> str:
    """source 直接 string replace 渲染（主上裁示 2026-08-16，apply-nlp 用）。

    ``replacements`` = ``[(abs_off, end, tagged), ...]``——abs_off 為源文
    字元偏移、end = abs_off + surface 長度、tagged = ``<LABEL>surface</LABEL>``
    （完整 free label，D3）。

    **重疊解析（D5，2026-08-17 強化）**：先經 ``_resolve_ner_overlaps``
    處理——包含關係長者勝、交叉/等長重疊報錯（詳見該函式）。解析後組裝
    順序 = abs_off 降序（由後往前 replace，D5：同段多 NER 前面插入不偏移
    後續 offset——ch10 seg56 三 NER 實錘）。
    """
    items = sorted(
        _resolve_ner_overlaps(replacements),
        key=lambda item: (-item[0], -(item[1] - item[0])),
    )
    parts: list[str] = []
    cursor = len(source)
    for abs_off, end, tagged in items:
        if end > cursor:
            continue  # 防線：解析後正常不觸發（重疊已在 _resolve 處理）
        parts.append(source[end:cursor])
        parts.append(tagged)
        cursor = abs_off
    parts.append(source[:cursor])
    return "".join(reversed(parts))


def derive_ner_dict_tag_entries(
    segments: list[dict],
    items: list[dict],
    *,
    sidecars: Sequence[dict] | None = None,
) -> list[dict]:
    """依 sidecar tok 序把 LLM NER 建議補成最終 ``ner_dict_tags`` 條目。

    每條 LLM 建議（target + tags + comment）→ **每條共享語境 N-gram 一條**
    on-disk 形狀 ``{"tokens": [...], "tags": [...]}``（**不帶 comment**——
    ``upsert_ner_dict_tag`` 只存 tokens/tags，見 ledger.py）：

    - **錨 = 批內唯一出現**（P1-2）：target 在批內（``segments`` 全部 tok
      序）**恰出現一次**時以該次為錨，N-gram 語境由 ``scan_shared_context_ngrams``
      依 sidecar raw tok 補齊（2 prefix + target 或 target + 2 suffix；只讀
      sidecar，不由 LLM 自造）；**同段/跨段多次出現 → 拋
      ``RefineOutputError("ner_target_ambiguous")``**——LLM 未給 token 序號
      無法消歧，整批捨棄（Agent 契約：呼叫方捕獲後只棄該批 NER）；
    - **非 O tag 必須落在 target token slot**（P1-a）：prefix 形（2 前綴 +
      target）target 在窗口末位、suffix 形（target + 2 後綴）在首位；該 slot
      為 ``O`` → 拋 ``RefineOutputError("ner_target_tag_missing")``（錯位實體
      標到錯誤 token，整批捨棄）；
    - **全書共享語境擴散**（主上定案 2026-08-15，取代「取首個」）：錨窗口
       之外，凡與錨共享相同 N-gram 語境的出現也各產一條 entry（同 tags；
      tokens 各異）——不同 context 的出現由另給建議或人工白名單
      （``nlp fix --idx`` 單錨點 / 手編 manual dict，A2）處理，
      不屬靜默丟棄（主上原則）。``sidecars`` 由 CLI 傳入全書 sidecar；
      缺省時只掃 ``segments``，維持既有直接呼叫者相容；
    - 髒 token（``_DIRTY_TOKEN_RE`` 不匹配，如 HTML 實體 ``&#8211``）→
      該條跳過不崩潰；target 不在任何段 tok → 跳過；
    - ``len(tokens) != len(tags)`` → 拋 ``RefineOutputError``（整批捨棄，
      prd「驗證最小規則」等長要求）；等長窗口才可套用 LLM tags（保守跳過
      短窗口）。
    """
    entries: list[dict] = []
    for item in items:
        target = item["target"]
        if not _DIRTY_TOKEN_RE.search(target):
            continue  # 髒 token（HTML 實體殘留等）→ 跳過不崩潰
        anchor_seg, anchor_idx = _first_occurrence(segments, target)
        if anchor_seg is None:
            continue  # target 不在該批任何段 tok → 跳過
        assert anchor_idx is not None  # 與 anchor_seg 同源回傳，非 None
        occurrence_count = sum(
            1 for seg in segments for token in (seg.get("tok") or []) if token == target
        )
        if occurrence_count > 1:
            raise RefineOutputError("ner_target_ambiguous")
        anchor_window, side = _ngram_window(anchor_seg.get("tok") or [], anchor_idx)
        if len(anchor_window) != len(item["tags"]):
            raise RefineOutputError("ner_dict_tags_length_mismatch")
        # P1-a（ora-1 二輪）：非 O tag 必須落在 target token slot——prefix 形
        # （2 前綴 + target）target 在窗口末位、suffix 形（target + 2 後綴）
        # 在首位；錯位（如窗口頭標 S-PERSON 而 target 在尾部）→ 實體標到
        # 錯誤 token → 整批捨棄（prompt「target + 正確 tags」語意）。
        target_slot = len(anchor_window) - 1 if side == "prefix" else 0
        if item["tags"][target_slot] == "O":
            raise RefineOutputError("ner_target_tag_missing")
        search_sidecars = sidecars if sidecars is not None else [{"segments": segments}]
        for window in scan_shared_context_ngrams(
            search_sidecars, anchor_seg, target, anchor_token_index=anchor_idx
        ):
            if len(window) != len(item["tags"]):
                continue  # 等長窗口才可套用 LLM tags（保守跳過短窗口）
            entries.append({"tokens": window, "tags": item["tags"]})
    return entries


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
    corrections: 被就地更新的 corrections dict（POS 修正 SSOT）。
    chapter: 本章編號。
    kinds: 本次允許的類型；本輪只接受 ``["pos"]``。NER proposal 屬 T08 的
        ``ner_dict_tags`` workflow，不會由本函式持久化。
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
        # REDESIGN：NER proposal 屬 T08 ``ner_dict_tags`` workflow；本函式只收 POS。
        if entry.get("kind") != "pos":
            continue
        status = ledger.upsert_pos(
            corrections,
            {key: value for key, value in entry.items() if key != "kind"},
        )
        if status == "written":
            if entry.get("confidence", 0.0) >= confidence_upper:
                applied.append(entry)
            else:
                low_conf.append(entry)
    if mark_refined:
        ledger.mark_refined(corrections, chapter, kinds, source_digest=source_digest)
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


def _pos_fixes_for_chapter(corrections: dict, chapter: int) -> dict:
    """把 corrections 中高 confidence POS 條目依 ``segment_index`` 展開為可套用修正。

    REDESIGN（契約 3/4/5）：overlay 只讀 ``corrections["pos"]``（POS 通道，
    頂層 key 取代 kind）；**NER 不走 overlay**——NER 修正全走 HanLP
    ``dict_tags`` 注入 sidecar（契約 3），消費端不再覆寫 ner 欄位。
    低 confidence（``confidence < threshold`` 由呼叫方過濾）與缺 to 欄位的
    條目不套用。
    """
    fixes_by_segment: dict = {}
    for entry in corrections.get("pos", []):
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


def apply_pos_overlay(
    sidecar: dict,
    corrections: dict,
    *,
    threshold: float = 0.9,
    text_segment_indices: Sequence[int],
) -> dict:
    """消費端即時純函數：依 corrections 覆寫 sidecar segments 的 pos 欄位。

    REDESIGN（契約 3/4/5）：overlay 只消費 ``corrections["pos"]``（POS
    通道）——**NER 不走 overlay**（NER 修正全走 HanLP ``dict_tags`` 注入
    sidecar，契約 3；消費端不再覆寫 ner 欄位）。

    - **不寫檔、不寫 sidecar**（v12 硬改）；輸入 sidecar 不被 mutate；
    - 只套用 ``confidence >= threshold`` 的條目（低 confidence 不套用，
      與 ``--show-low`` 掃描同一門檻語意）；
    - 每個 occurrence 需 from-match（現標注 == entry.from 才改，防錯位；
      **P1-1：POS from 必填**，from:null 不套用）；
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
            for entry in corrections.get("pos", [])
            if entry.get("confidence", 0.0) >= threshold
        ]
        pos_fixes = _pos_fixes_for_chapter({"pos": applied_entries}, chapter)
    else:
        pos_fixes = {}
    for seg in segments:
        seg_index = seg.get("index")
        text_index = order.get(seg_index) if isinstance(seg_index, int) else None
        pos_list = list(seg.get("pos") or [])
        tok_list = list(seg.get("tok") or [])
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
        seg["pos"] = pos_list
    rebuilt["segments"] = segments
    rebuilt["lexical_evidence"] = aggregate_chapter(segments)
    return rebuilt


__all__ = [
    "PosNerRefiner",
    "RefineOutputError",
    "annotate_text_indices",
    "apply_fixes",
    "apply_pos_overlay",
    "bmeso_tags_for_surface",
    "collect_surface_variants",
    "derive_ner_dict_tag_entries",
    "is_valid_ner_tag",
    "locate_surface_occurrence",
    "locate_surface_span",
    "render_source_annotated",
    "scan_shared_context_ngrams",
    "segment_surface_spans",
    "validate_ner_dict_tag_items",
]

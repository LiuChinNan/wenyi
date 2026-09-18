"""對話歸屬 Agent（cheap 檔）。

對一章的 text 段做說話人初判：
- 輸入：章的 segments + 角色表（analysis.json characters）
- 輸出：每段 `meta = {speaker, conf, status}`
- 低 conf（< 0.7）→ `status="unresolved"`
- `status="confirmed"` 段跳過（冪等，人工最高權威）
- 候選段（含「」/『』/“”/‘’引號 或行首 ──/――）才送 LLM 判定；非候選段零 LLM 成本
- LLM 失敗回退預設值（Agent 契約），不中斷管線
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from ..ingest.models import Chapter
from ..llm.errors import OutputTruncationError
from . import prompts
from .base import Agent

# 置信度閾值：低於此值標 unresolved（不硬判）
CONFIDENCE_THRESHOLD = 0.7

# 每批段數上限（CJK 輸出預算實證：80 條 CJK JSON ≈ 3000+ tokens 會截斷，
# 40 條 ≈ 1500 tokens 安全）。與字元預算（config.segment.dialog_max_chars_per_batch）
# 共同決定分批。
MAX_SEGS_PER_BATCH = 40

# 候選段判定：含日語引號「」/『』、中文引號“”/‘’ 或行首 ──/――（U+2500 / U+2015 連續）。
# 〜（U+301C 波浪）與 …（U+2026 省略號）不是標記。en/zh 來源書休眠 → 零候選 → 零 LLM（src 閘不動）。
_QUOTE_RE = re.compile(r"[「」『』\u201c\u201d\u2018\u2019]")
_LEADING_DASH_RE = re.compile(r"^\s*(?:\u2500{2,}|\u2015{2,})")

# X-NER 標籤解析（與 nlp/refine.py 同一形狀）
_XNER_TAG_RE = re.compile(r"<X-NER([^>]*)>([^<]*)</X-NER>")
_XNER_TYPE_RE = re.compile(r'type="([^"]*)"')
_XNER_ALIAS_TO_RE = re.compile(r'alias-to="([^"]*)"')

__all__ = ["CONFIDENCE_THRESHOLD", "MAX_SEGS_PER_BATCH", "DialogAttributor"]


def _is_candidate(source: str, src: str) -> bool:
    """判定段是否為待判定候選（引號「」/『』/“”/‘’ 或行首破折號；en/zh 來源書休眠 → 零候選 → 零 LLM）。"""
    if src != "ja":
        return False
    if _QUOTE_RE.search(source):
        return True
    if _LEADING_DASH_RE.match(source):
        return True
    return False


def _build_speaker_whitelist(characters: list[dict[str, Any]] | None) -> set[str]:
    """從 characters 清單構建合法說話人白名單（source + aliases）。"""
    whitelist: set[str] = set()
    for c in (characters or []):
        src = c.get("source", "")
        if isinstance(src, str) and src:
            whitelist.add(src)
        for a in (c.get("aliases") or []):
            if isinstance(a, str) and a:
                whitelist.add(a)
    return whitelist


def _normalize_for_match(text: str) -> str:
    """NFKC + casefold 正規化（與 ``char_index.normalize_text`` 同口徑）。"""
    return unicodedata.normalize("NFKC", text or "").casefold()


def _char_keys_match(c: dict[str, Any], matched: set[str]) -> bool:
    """角色 source/target/aliases 正規化後與 matched 集合有交集即命中。"""
    keys: set[str] = set()
    src = c.get("source", "")
    if isinstance(src, str) and src:
        keys.add(_normalize_for_match(src))
    tgt = c.get("target", "")
    if isinstance(tgt, str) and tgt:
        keys.add(_normalize_for_match(tgt))
    for a in (c.get("aliases") or []):
        if isinstance(a, str) and a:
            keys.add(_normalize_for_match(a))
    return bool(keys & matched)


def _extract_batch_persons(
    segs: list, characters: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """從一批段的 eff 文本提取 X-NER PERSON 標籤命中的人物子集。

    掃描每段 ``seg.eff`` 中的 ``<X-NER type="PERSON..." ...>surface</X-NER>`` 標籤，
    提取 ``alias-to`` 屬性值 + 標籤內層 surface 文本，對 characters 的
    source/target/aliases 做 NFKC + casefold 正規化匹配（與 ``char_index.char_keys``
    同口徑）。

    - 有 PERSON 標籤且匹配到角色 → 回傳子集
    - 無 PERSON 標籤 / 匹配空 → 回傳全量 characters（無標籤時走 source-only 路徑）
    - characters 為空 → 回傳空列表
    """
    if not characters:
        return []
    matched: set[str] = set()
    for seg in segs:
        eff = seg.eff or ""
        for m in _XNER_TAG_RE.finditer(eff):
            attrs = m.group(1)
            surface = m.group(2)
            # 只處理 type 含 PERSON 的標籤（PERSON、PERSON/FEMALE 等）
            type_m = _XNER_TYPE_RE.search(attrs)
            if not type_m or "PERSON" not in type_m.group(1).upper():
                continue
            alias_to_m = _XNER_ALIAS_TO_RE.search(attrs)
            if alias_to_m:
                matched.add(_normalize_for_match(alias_to_m.group(1)))
            if surface.strip():
                matched.add(_normalize_for_match(surface))
    if not matched:
        return list(characters)
    # 用 char_keys 口徑（NFKC + casefold）匹配
    result: list[dict[str, Any]] = []
    for c in characters:
        if not isinstance(c, dict):
            continue
        if _char_keys_match(c, matched):
            result.append(c)
    return result if result else list(characters)


def _pack_contiguous(segs, budget: int, max_count: int) -> list[list]:
    """按 LLM 輸入字元預算 + 段數上限把段保序打包成若干連續塊。

    預算計算用 ``seg.eff``（實際送入 LLM 的文本），非 raw source。
    """
    chunks: list[list] = []
    cur: list = []
    size = 0
    for s in segs:
        if cur and (size + len(s.eff) > budget or len(cur) >= max_count):
            chunks.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += len(s.eff)
    if cur:
        chunks.append(cur)
    return chunks


def _roster_block(
    characters: list[dict[str, Any]] | None,
    fields: tuple[str, ...] = ("source",),
) -> str:
    """角色表 → 結構化 roster 塊。

    預設僅 ``source`` 欄位（最小必要集，09-17 source-only 修復）。
    傳入 ``fields`` 可擴充為含辨別欄位（aliases/gender/deixis/target_voice/register），
    用於 X-NER PERSON 子集路徑（09-17 主上決策 B）。

    未知占位過濾：``gender``/``deixis``/``target_voice``/``register`` 值為空白、
    以「不明」或「未知」開頭時視為 absence，不注入（守 §7 pragmatics 契約）。
    """
    if not characters:
        return "（無角色表）"
    roster: list[dict[str, Any]] = []
    for c in characters:
        if not isinstance(c, dict):
            continue
        entry: dict[str, Any] = {}
        for f in fields:
            if f == "source":
                v = c.get("source", "")
                if isinstance(v, str) and v:
                    entry["source"] = v
            elif f == "aliases":
                aliases = c.get("aliases") or []
                if isinstance(aliases, list):
                    filtered = [a for a in aliases if isinstance(a, str) and a]
                    if filtered:
                        entry["aliases"] = filtered
            elif f in ("gender", "deixis", "target_voice", "register"):
                if f == "gender":
                    v = c.get("gender", "")
                else:
                    prag = c.get("pragmatics") or {}
                    v = prag.get(f, "")
                if isinstance(v, str) and v.strip() and not v.startswith("不明") and not v.startswith("未知"):
                    entry[f] = v
        if entry:
            roster.append(entry)
    if not roster:
        return "（無角色表）"
    return json.dumps(roster, ensure_ascii=False, indent=2)


def _mandatory_chars(roster_text: str, digest: str, segs: list) -> int:
    """量測 mandatory payload 字元數（roster + digest + 本批 eff）。

    X-NER 身份證據隨 seg.eff 行內計入 segs 字元（2026-09-17：獨立 xner_block
    為純重複，已移除注入）。
    """
    return (
        len(roster_text)
        + len(digest or "")
        + sum(len(s.eff) for s in segs)
    )


def _preflight_split(
    batch: list, budget: int, roster_text: str, digest: str, src: str
) -> list[list] | None:
    """R5 preflight + split-only overflow。

    字元預算（budget）限製**段文本**部分；固定開銷（roster + digest）
    從預算中扣除，剩餘給段文本。固定開銷本身已超預算 → 回傳 None（中止）。
    段文本超剩餘預算 → 對半拆小；單候選段仍超 → 回傳 None。
    """
    if not batch:
        return []
    candidates = [seg for seg in batch if _is_candidate(seg.source, src)]
    if not candidates:
        return [batch]
    # 固定開銷：roster + digest（章級恆定，不隨 batch 變化）
    fixed_overhead = len(roster_text) + len(digest or "")
    available = budget - fixed_overhead
    if available <= 0:
        # 固定開銷已超預算，段文本無可用空間 → 中止
        return None
    seg_chars = sum(len(s.eff) for s in batch)
    if seg_chars > available and len(candidates) == 1:
        return None
    if seg_chars <= available:
        return [batch]
    mid = len(batch) // 2
    left = _preflight_split(batch[:mid], budget, roster_text, digest, src)
    right = _preflight_split(batch[mid:], budget, roster_text, digest, src)
    if left is None or right is None:
        return None
    return left + right


def _coerce_index(raw: Any) -> int | None:
    """把 LLM 回傳的段號轉為 int；bool/非整數浮點/非數字 → None（結構性反捏造）。"""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    return raw if isinstance(raw, int) else None


class DialogAttributor(Agent):
    """對話說話人歸屬 Agent。"""

    def _ask_attributions(
        self,
        system: str,
        segs: list,
        characters: list[dict[str, Any]] | None,
        digest: str = "",
        roster_text: str = "",
    ) -> tuple[list[dict[str, Any]], set[int]]:
        """對一批段做 LLM 判定，回傳 (attributions 清單（僅 dict 項）, non_dialog 段號集）。

        遇 OutputTruncationError 且批內 >1 段時對半拆小重試，避免整批歸屬全丟
        （大章截斷恢復）；單段截斷無法再拆 → 回退空清單（該段 unresolved 兜底）
        並記事件。其他例外 → `_log_fallback` 回退空清單（Agent 契約）。
        non_dialog 僅接受候選段號（結構性反捏造），供 host 跳寫 speaker key。
        roster_text 由呼叫端按批級策略傳入（X-NER PERSON 子集＋辨別欄位，或
        source-only 全量）；缺省時內部構建 source-only。
        """
        candidates = [seg for seg in segs if _is_candidate(seg.source, self.src)]
        if not candidates:
            return [], set()
        # 結構化 roster 塊；X-NER 身份證據隨 batch_text 的 eff 行內注入
        if not roster_text:
            roster_text = _roster_block(characters)
        # LLM 輸入用 eff（含 X-NER 標註），候選門控仍看原文（標點判定不受標籤干擾）
        batch_text = "\n".join(f"{seg.index}: {seg.eff}" for seg in segs)
        judge_ranges = ", ".join(str(seg.index) for seg in candidates)
        user = prompts.render(
            "dialog_attribution_user",
            src=self.src,
            tgt=self.tgt,
            roster=roster_text,
            chapter_digest=digest or "",
            batch_text=batch_text,
            judge_ranges=judge_ranges,
        )
        try:
            data = self.client.complete_json(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                tier="cheap",
                max_tokens=2000,
                stage=type(self).__name__,
            )
        except OutputTruncationError:
            if len(segs) <= 1:
                self._emit_event(
                    "dialog_truncation_unrecoverable",
                    tier="cheap",
                    stage=type(self).__name__,
                    segment_count=len(segs),
                )
                return [], set()
            mid = len(segs) // 2
            left, left_nd = self._ask_attributions(
                system, segs[:mid], characters, digest, roster_text
            )
            right, right_nd = self._ask_attributions(
                system, segs[mid:], characters, digest, roster_text
            )
            return left + right, left_nd | right_nd
        except Exception as error:
            self._log_fallback(error, "cheap")
            return [], set()
        if isinstance(data, dict):
            attributions = data.get("attributions")
            non_dialog_raw = data.get("non_dialog", [])
        else:
            attributions = data
            non_dialog_raw = []
        if not isinstance(attributions, list):
            return [], set()
        if not isinstance(non_dialog_raw, list):
            non_dialog_raw = []
        return [a for a in attributions if isinstance(a, dict)], {
            idx for raw in non_dialog_raw if isinstance((idx := _coerce_index(raw)), int)
        }

    def attribute_chapter(
        self,
        chapter: Chapter,
        characters: list[dict[str, Any]] | None = None,
        digest: str = "",
    ) -> list[dict[str, Any]]:
        """對一章的 text 段做說話人歸屬，結果寫入 segment.meta。

        - 跳過 `status="confirmed"` 段（人工已確認，最高權威）與 `status="mixed"` 段（一段多聲，走書級預設語域，不降級為 auto/unresolved）。
        - 候選段（含「」/『』/“”/‘’ 或行首 ──/――）才送 LLM 判定；非候選段零 LLM 成本。
        - 分批：字元預算（dialog_max_chars_per_batch，09-17 主上決策 B 對話專用）+ 段數上限（40）雙預算連續打包。
        - R5 preflight：量測 mandatory payload（roster + digest + 本批 eff；
          X-NER 身份證據隨 eff 行內計入）；
          超預算只拆小 batch（每候選段自身必留），單候選段仍超 → 中止該批並記
          `dialog_preflight_abort` 事件（chars/segment_count），禁靜默回退 names-only。
        - LLM 失敗 → 每段回退 `{speaker: None, conf: 0.0, status: "unresolved"}`。
        - 模型判非對話（non_dialog：術語引用/標題/第一人稱敘事）→ 不寫 speaker/conf/status，
          舊 key 一併清除（重跑冪等；09-06-speaker-null-fix 方案 A）。
        - 低 conf（< 0.7）→ `status="unresolved"`；高 conf → `status="auto"`。
        - 非候選段（敘事）不寫入 speaker/conf/status meta（保留既有其他 meta 鍵）。
        - speaker 白名單校驗：LLM 回傳的 speaker 必須在 characters source/aliases 中，
          否則置 None → unresolved（防模型捏造/回傳 "unresolved" 等字串）。
        - 回傳每段的歸屬結果列表（供管線層寫回 + 事件記錄）。
        """
        # 過濾：只處理 text 段 + 非 confirmed/mixed 段（mixed 視同 confirmed 跳過，不降級）
        targets = [
            seg
            for seg in chapter.segments
            if seg.kind == "text" and seg.meta.get("status") not in ("confirmed", "mixed")
        ]
        if not targets:
            return []

        # 候選段集合（含引號/行首破折號）——只有這些段才寫入 meta
        candidate_indices = {
            seg.index for seg in targets if _is_candidate(seg.source, self.src)
        }

        # 說話人白名單（characters source + aliases）
        speaker_whitelist = _build_speaker_whitelist(characters)
        system = prompts.render("dialog_attribution_system", src=self.src, tgt=self.tgt)
        # 記錄 roster 壓縮事件（禁靜默回退 names-only）
        if characters:
            full_roster = json.dumps(
                [
                    {k: v for k, v in c.items() if k != "illustrate_reference"}
                    for c in characters if isinstance(c, dict)
                ],
                ensure_ascii=False,
                indent=2,
            )
            self._emit_event(
                "dialog_roster_compressed",
                tier="cheap",
                stage=type(self).__name__,
                roster_chars_before=len(full_roster),
                dialog_budget=self.config.segment.dialog_max_chars_per_batch,
            )

        # 對話歸屬專用預算（09-17 主上決策 B）：獨立於翻譯的 max_chars_per_batch
        budget = self.config.segment.dialog_max_chars_per_batch
        llm_map: dict[int, dict[str, Any]] = {}
        non_dialog: set[int] = set()
        for batch in _pack_contiguous(targets, budget, MAX_SEGS_PER_BATCH):
            candidates = [seg for seg in batch if _is_candidate(seg.source, self.src)]
            if not candidates:
                continue  # 零候選批 → 零 LLM 成本
            # 批級 roster 策略：有 X-NER PERSON 標籤 → 子集＋辨別欄位；無標籤 → 全量 source-only
            subset = _extract_batch_persons(batch, characters)
            has_person_tags = len(subset) < len(characters or [])
            if has_person_tags:
                batch_roster = _roster_block(
                    subset,
                    fields=("source", "aliases", "gender", "deixis", "target_voice", "register"),
                )
                self._emit_event(
                    "dialog_roster_subset",
                    tier="cheap",
                    stage=type(self).__name__,
                    roster_total=len(characters or []),
                    roster_kept=len(subset),
                )
            else:
                batch_roster = _roster_block(characters)  # source-only 預設
            # R5 preflight + split-only overflow：超預算只拆小 batch（每候選段自身必留）
            sub_batches = _preflight_split(batch, budget, batch_roster, digest, self.src)
            if sub_batches is None:
                # 單候選段仍超預算 → 中止該批並記錄 chars/segment_count（禁靜默回退 names-only）
                chars = _mandatory_chars(batch_roster, digest, batch)
                self._emit_event(
                    "dialog_preflight_abort",
                    tier="cheap",
                    stage=type(self).__name__,
                    chars=chars,
                    segment_count=len(batch),
                )
                continue
            for sub in sub_batches:
                sub_candidates = [seg for seg in sub if _is_candidate(seg.source, self.src)]
                if not sub_candidates:
                    continue  # 純敘事子批 → 零 LLM 成本
                # 子批級 roster：split 後每 sub 重算子集＋roster（禁 parent-batch roster 一套到底）
                sub_subset = _extract_batch_persons(sub, characters)
                if len(sub_subset) < len(characters or []):
                    sub_roster = _roster_block(
                        sub_subset,
                        fields=("source", "aliases", "gender", "deixis", "target_voice", "register"),
                    )
                else:
                    sub_roster = _roster_block(characters)
                sub_attributions, sub_non_dialog = self._ask_attributions(
                    system, sub, characters, digest, sub_roster
                )
                candidate_idx = {seg.index for seg in sub_candidates}
                for item in sub_attributions:
                    idx = _coerce_index(item.get("index"))
                    if idx is None:
                        continue
                    if idx not in candidate_idx:
                        continue  # 結構性反捏造：只接受候選段號
                    llm_map[idx] = item
                # 結構性反捏造：non_dialog 只接受候選段號
                non_dialog |= {idx for idx in sub_non_dialog if idx in candidate_idx}

        attributions: list[dict[str, Any]] = []
        for seg in targets:
            # 非候選段（敘事）不寫 speaker/conf/status，保留既有 meta 其他鍵
            if seg.index not in candidate_indices:
                continue
            # 模型判定非對話（術語引用/標題/第一人稱敘事）：不帶 speaker key，
            # 舊 state 重跑一併清除既有 key（形狀口徑；09-06-speaker-null-fix 方案 A）。
            if seg.index in non_dialog:
                seg.meta.pop("speaker", None)
                seg.meta.pop("conf", None)
                seg.meta.pop("status", None)
                continue

            entry = llm_map.get(seg.index)
            if entry is not None:
                speaker = entry.get("speaker")
                # speaker 必須是非空字串（角色名）；null/非字串/空串 → None。
                if isinstance(speaker, str):
                    speaker = speaker.strip() or None
                else:
                    speaker = None
                # 白名單校驗：speaker 不在 characters source/aliases → 置 None
                if speaker is not None and speaker_whitelist and speaker not in speaker_whitelist:
                    speaker = None
                conf = entry.get("conf", 0.0)
                try:
                    conf = float(conf)
                except (TypeError, ValueError):
                    conf = 0.0
                # status=auto 語義 = AI 預填了 speaker（design.md D2）；無 speaker
                # 一律 unresolved，防模型回 null + 高 conf 產出「auto 無歸屬」矛盾態。
                status = (
                    "auto" if speaker is not None and conf >= CONFIDENCE_THRESHOLD else "unresolved"
                )
            else:
                speaker = None
                conf = 0.0
                status = "unresolved"

            # 寫入 segment.meta（僅候選段）
            seg.meta["speaker"] = speaker
            seg.meta["conf"] = conf
            seg.meta["status"] = status
            attributions.append(
                {"index": seg.index, "speaker": speaker, "conf": conf, "status": status}
            )

        return attributions

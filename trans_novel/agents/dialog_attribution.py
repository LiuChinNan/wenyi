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
from typing import Any

from ..ingest.models import Chapter
from ..llm.errors import OutputTruncationError
from . import prompts
from .base import Agent

# 置信度閾值：低於此值標 unresolved（不硬判）
CONFIDENCE_THRESHOLD = 0.7

# 每批段數上限（CJK 輸出預算實證：80 條 CJK JSON ≈ 3000+ tokens 會截斷，
# 40 條 ≈ 1500 tokens 安全）。與字元預算（config.segment.max_chars_per_batch）
# 共同決定分批。
MAX_SEGS_PER_BATCH = 40

# 候選段判定：含日語引號「」/『』、中文引號“”/‘’ 或行首 ──/――（U+2500 / U+2015 連續）。
# 〜（U+301C 波浪）與 …（U+2026 省略號）不是標記。en/zh 來源書休眠 → 零候選 → 零 LLM（src 閘不動）。
_QUOTE_RE = re.compile(r"[「」『』\u201c\u201d\u2018\u2019]")
_LEADING_DASH_RE = re.compile(r"^\s*(?:\u2500{2,}|\u2015{2,})")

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


def _pragmatics_field_text(val: Any) -> str:
    """pragmatics 欄值規整為可注入文本；未知占位（`不明…`/`未知…`/空白）回空串。

    與 prompts._pragmatics_field_text 同語意（未知占位視為 absence，不注入）；
    此處內聯前綴判定，避免 dialog_attribution 反向依賴 prompts 模組。
    """
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if not s or s.startswith("不明") or s.startswith("未知"):
        return ""
    return s


def _roster_block(characters: list[dict[str, Any]] | None) -> str:
    """角色表 → 結構化 roster 塊（FULL record 去 illustrate_reference；pragmatics 未知占位過濾）。

    只切除 illustrate_reference（唯一純視覺 subtree），其餘欄位全留（D3）；
    pragmatics 子字典各欄位經未知占位過濾（空白/不明/未知 → 空串）。
    """
    if not characters:
        return "（無角色表）"
    roster: list[dict[str, Any]] = []
    for c in characters:
        if not isinstance(c, dict):
            continue
        rec = {k: v for k, v in c.items() if k != "illustrate_reference"}
        prag = rec.get("pragmatics")
        if isinstance(prag, dict):
            rec["pragmatics"] = {
                k: _pragmatics_field_text(v) for k, v in prag.items()
            }
        roster.append(rec)
    if not roster:
        return "（無角色表）"
    return json.dumps(roster, ensure_ascii=False, indent=2)


# X-NER 標注解析（與 nlp/refine.py 同一形狀；attrs 原樣保留，禁硬編碼白名單）
_XNER_TAG_RE = re.compile(r"<X-NER([^>]*)>([^<]*)</X-NER>")
_XNER_ATTR_RE = re.compile(r"([\w-]+)=([\'\"])(.*?)\2")


def _parse_xner_attrs(attrs_str: str) -> dict[str, str]:
    """解析 X-NER 標籤屬性（原樣保留實際全部屬性；缺失即缺失，不補 null）。"""
    attrs: dict[str, str] = {}
    for m in _XNER_ATTR_RE.finditer(attrs_str or ""):
        attrs[m.group(1)] = m.group(3)
    return attrs


def _xner_block(segs: list, src: str) -> str:
    """從每段 eff（含 X-NER 標註）解析 X-NER 屬性塊（原樣保留，不補 null）。

    en/zh 來源書休眠 → 零 X-NER 塊（src 閘不動）。
    """
    if src != "ja":
        return "（無 X-NER 標註）"
    entries: list[dict[str, Any]] = []
    for seg in segs:
        entities: list[dict[str, Any]] = []
        for m in _XNER_TAG_RE.finditer(seg.eff):
            attrs = _parse_xner_attrs(m.group(1))
            surface = m.group(2)
            entities.append({"surface": surface, "attrs": attrs})
        if entities:
            entries.append({"index": seg.index, "entities": entities})
    if not entries:
        return "（無 X-NER 標註）"
    return json.dumps(entries, ensure_ascii=False, indent=2)


def _mandatory_chars(
    roster_text: str, digest: str, synopsis: str, segs: list, xner_text: str
) -> int:
    """量測 mandatory payload 字元數（roster + digest + synopsis + 本批 eff + X-NER 塊）。"""
    return (
        len(roster_text)
        + len(digest or "")
        + len(synopsis or "")
        + sum(len(s.eff) for s in segs)
        + len(xner_text or "")
    )


def _preflight_split(
    batch: list, budget: int, roster_text: str, digest: str, synopsis: str, src: str
) -> list[list] | None:
    """R5 preflight + split-only overflow。

    量測 mandatory payload；超預算只拆小 batch（每候選段自身必留），
    單候選段仍超預算 → 回傳 None（中止該批，host 記事件）。
    """
    if not batch:
        return []
    candidates = [seg for seg in batch if _is_candidate(seg.source, src)]
    if not candidates:
        return [batch]
    xner_text = _xner_block(batch, src)
    total = _mandatory_chars(roster_text, digest, synopsis, batch, xner_text)
    if total > budget and len(candidates) == 1:
        return None
    if total <= budget:
        return [batch]
    mid = len(batch) // 2
    left = _preflight_split(batch[:mid], budget, roster_text, digest, synopsis, src)
    right = _preflight_split(batch[mid:], budget, roster_text, digest, synopsis, src)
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
        synopsis: str = "",
    ) -> tuple[list[dict[str, Any]], set[int]]:
        """對一批段做 LLM 判定，回傳 (attributions 清單（僅 dict 項）, non_dialog 段號集）。

        遇 OutputTruncationError 且批內 >1 段時對半拆小重試，避免整批歸屬全丟
        （大章截斷恢復）；單段截斷無法再拆 → 回退空清單（該段 unresolved 兜底）
        並記事件。其他例外 → `_log_fallback` 回退空清單（Agent 契約）。
        non_dialog 僅接受候選段號（結構性反捏造），供 host 跳寫 speaker key。
        """
        candidates = [seg for seg in segs if _is_candidate(seg.source, self.src)]
        if not candidates:
            return [], set()
        # 結構化 roster 塊（FULL record 去視覺欄位）+ X-NER 屬性塊（身份證據）
        roster_text = _roster_block(characters)
        xner_text = _xner_block(segs, self.src)
        # LLM 輸入用 eff（含 X-NER 標註），候選門控仍看原文（標點判定不受標籤干擾）
        batch_text = "\n".join(f"{seg.index}: {seg.eff}" for seg in segs)
        judge_ranges = ", ".join(str(seg.index) for seg in candidates)
        user = prompts.render(
            "dialog_attribution_user",
            src=self.src,
            tgt=self.tgt,
            roster=roster_text,
            chapter_digest=digest or "",
            book_synopsis=synopsis or "",
            batch_text=batch_text,
            xner_block=xner_text,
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
            left, left_nd = self._ask_attributions(system, segs[:mid], characters, digest, synopsis)
            right, right_nd = self._ask_attributions(
                system, segs[mid:], characters, digest, synopsis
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
        synopsis: str = "",
    ) -> list[dict[str, Any]]:
        """對一章的 text 段做說話人歸屬，結果寫入 segment.meta。

        - 跳過 `status="confirmed"` 段（人工已確認，最高權威）與 `status="mixed"` 段（一段多聲，走書級預設語域，不降級為 auto/unresolved）。
        - 候選段（含「」/『』/“”/‘’ 或行首 ──/――）才送 LLM 判定；非候選段零 LLM 成本。
        - 分批：字元預算（max_chars_per_batch）+ 段數上限（40）雙預算連續打包。
        - R5 preflight：量測 mandatory payload（roster + digest + synopsis + 本批 eff + X-NER 塊）；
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
        # 結構化 roster 塊（章級恆定，全章一次構建）
        roster_text = _roster_block(characters)

        budget = self.config.segment.max_chars_per_batch
        llm_map: dict[int, dict[str, Any]] = {}
        non_dialog: set[int] = set()
        for batch in _pack_contiguous(targets, budget, MAX_SEGS_PER_BATCH):
            candidates = [seg for seg in batch if _is_candidate(seg.source, self.src)]
            if not candidates:
                continue  # 零候選批 → 零 LLM 成本
            # R5 preflight + split-only overflow：超預算只拆小 batch（每候選段自身必留）
            sub_batches = _preflight_split(batch, budget, roster_text, digest, synopsis, self.src)
            if sub_batches is None:
                # 單候選段仍超預算 → 中止該批並記錄 chars/segment_count（禁靜默回退 names-only）
                xner_text = _xner_block(batch, self.src)
                chars = _mandatory_chars(roster_text, digest, synopsis, batch, xner_text)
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
                sub_attributions, sub_non_dialog = self._ask_attributions(
                    system, sub, characters, digest, synopsis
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

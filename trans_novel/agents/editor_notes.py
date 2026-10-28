"""編者註記層（editor notes）：preset registry、註記模型與三閘校驗。

設計定位：譯文 `target` 之外的一層**平行註記**，存於 `Segment.meta["editor_notes"]`，
由 assemble 依輸出格式渲染（epub 腳注 / txt 段尾〔編注〕）。譯文契約（等長、潤色、
review 判準、標點規範化）完全不動，R-18 補充永不進正文。

命名空間：本模組是編者註（`editor_notes`）；與 `pipeline/annotations.py` +
`agents/annotation_aligner.py` 的 **A2 源文註釋定位**語義不同，互不依賴。

preset SSOT 在 code（`EDITOR_NOTE_PRESETS`）：新增註記類型 = registry 加一條
preset + config 加一行開關，不改 pipeline。config 只選 on/off，未知 key fail-loud。
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from ..ingest.models import Segment
from . import prompts
from .base import Agent

__all__ = [
    "EDITOR_NOTE_ATS",
    "EDITOR_NOTE_AT_SEGMENT_END",
    "EDITOR_NOTE_KINDS",
    "EDITOR_NOTE_KINDS_BY_KEY",
    "EDITOR_NOTE_PRESETS",
    "MAX_SEGS_PER_BATCH",
    "EditorNote",
    "EditorNoteAgent",
    "EditorNotePreset",
    "GenerationBatch",
    "kind_marker_label",
    "validate_editor_notes",
]

# 每批段數上限：偵測批（cheap）與生成批（strong）共用。CJK JSON 輸出預算實證
# 同 dialog_attribution.MAX_SEGS_PER_BATCH（40 條 ≈ 1500 tokens，安全）；
# 字元預算由呼叫端（pipeline/editor_notes_run.py）另行按 source+target 長度切分。
MAX_SEGS_PER_BATCH = 40

# 觸發位置白名單：首版唯一合法值為「段尾」。
EDITOR_NOTE_AT_SEGMENT_END = "segment_end"
EDITOR_NOTE_ATS = frozenset({EDITOR_NOTE_AT_SEGMENT_END})


class EditorNote(BaseModel):
    """一條編者註記。

    ``quote`` 必須是對應 segment 源文的字面子串（反捏造閘）；
    ``text`` 是編輯聲音第三人稱的註記正文。兩者**不設長度上限**
    （見 `llm-output-preservation.md`：除 glossary SSOT 鍵外不得因長度丟棄）。
    """

    kind: str
    preset: str
    at: str = EDITOR_NOTE_AT_SEGMENT_END
    quote: str
    text: str


@dataclass(frozen=True)
class GenerationBatch:
    """一批生成結果：``批內位置 → 註記`` 加上「本批是否生成成功」旗標。

    ``ok=False`` 代表沒拿到可信回應（LLM 失敗／JSON 壞形），呼叫端**不得**據此
    替換既有註記；``ok=True`` 且 ``notes_by_position`` 為空代表模型判定該批不需要
    註記，屬有效結論（既有語意：候選段舊註記移除）。
    """

    notes_by_position: dict[int, list["EditorNote"]]
    ok: bool


@dataclass(frozen=True)
class EditorNotePreset:
    """一個註記 preset 的完整定義（persona + kind + 渲染行為）。"""

    key: str
    kind: str
    persona_clause: str
    action_clause: str
    marker_label: str


# 首發 preset：語文教學註記 + 三個 R-18 視角 preset（男凝文學 / 實戰攻略 / legacy 學術）。
# persona/action 文案沿用 `prompts.py` 既有身份段風格（守序中立陣營 + 教授/資深編輯
# + 第一性原則句），身份句由生成端**就地替換、禁前置**（prompts-conventions §3）。
# 10-28-r18-preset-male-gaze-coach：兩個男凝創作 preset 的內容皆強制四段因果鏈
# （刺激→性開關→性感受→性反應）；legacy 學術 preset 的 key/kind/marker 不動，
# 既有 r18_supplement 語料在其開啟時仍渲染（已付費產物不廢）。
EDITOR_NOTE_PRESETS: dict[str, EditorNotePreset] = {
    "preset_translator_master": EditorNotePreset(
        key="preset_translator_master",
        kind="lang_teaching",
        persona_clause="守序中立陣營的資深$src_label文學翻譯教授與日本語教育（語法教學法）專家",
        action_clause=(
            "使用第一性原則、對抗性審查、思維鍊推理，為日語初學讀者撰寫語文教學註記"
            "（語法/慣用/文字遊戲/語用構式，含原文引例）"
        ),
        marker_label="編注",
    ),
    "preset_R18_literary_master": EditorNotePreset(
        key="preset_R18_literary_master",
        kind="r18_literary",
        persona_clause="守序中立陣營的資深性社會學教授、兩性心理學教授與男凝AV導演與資深官能小說家",
        action_clause=(
            "使用第一性原則、對抗性審查、思維鍊推理，為明確性描寫段落撰寫女角性反應補充註記；"
            "每條依固定因果鏈逐項寫足、不得跳步或籠統帶過——"
            "一、她接收到什麼刺激（身體：觸覺/溫度/節奏；或心理：視覺、聽覺、羞恥、"
            "權力差、被注視、被聽見）；二、觸發哪個性開關（部位與機制）；"
            "三、產生何種性感受（主觀質地，用可感的比喻落地，禁止無意義的裝飾性狀語；"
            "四、因此出現何種性反應或性衝動（呼吸、肌張力、分泌、充血發脹、發聲、肢體等可見身體表現以及卵子沖腦的心理活動）；"
            "越詳細越好；口吻為男凝描述體第三人稱——以鏡頭語言與感官詞彙用海明威风格描述她"
            "（特寫、運鏡、景別），不用第一人稱攻略口吻；僅註記層，嚴禁輸出正文改寫建議"
        ),
        marker_label="編描",
    ),
    "preset_R18_coach_master": EditorNotePreset(
        key="preset_R18_coach_master",
        kind="r18_coach",
        persona_clause="守序中立陣營的性社會學教授、兩性心理學教授與資深PUA大師與資深男凝AV編劇",
        action_clause=(
            "使用第一性原則、對抗性審查、思維鍊推理，為明確性描寫段落撰寫女性性反應實戰拆解註記；"
            "每條依固定因果鏈逐項寫足、不得跳步或籠統帶過——"
            "一、她接收到什麼刺激（身體或心理）；二、被觸發哪個性開關（部位/機制/成立條件）；"
            "三、產生何種性感受；四、出現何種性反應與強度訊號（如何從文字線索判讀）；"
            "可對男讀者點出「這個訊號意味著什麼、下一步會往哪去」的實戰含義，越詳細越好；"
            "全部屬註記層對原文的補充說明，嚴禁主張改寫正文"
        ),
        marker_label="攻略",
    ),
    # LEGACY（2026-10-29 降級為可選）：學術解說血統；新書推薦改用
    # preset_R18_literary_master / preset_R18_coach_master。Deprecated-by:
    # 10-28-r18-preset-male-gaze-coach（主上裁示男凝創作視角優先）。
    "preset_R18_female_master": EditorNotePreset(
        key="preset_R18_female_master",
        kind="r18_supplement",
        persona_clause="守序中立陣營的性社會學教授、兩性心理學教授與資深R-18女性情色文學編輯",
        action_clause=(
            "使用第一性原則、對抗性審查、思維鍊推理，為 R-18 場景撰寫女性生理/心理反應"
            "補充註記（僅註記層，永不建議改動正文）"
        ),
        marker_label="編補",
    ),
}


def _build_kinds_by_key(
    presets: dict[str, EditorNotePreset],
) -> dict[str, str]:
    """校验 registry 自洽：registry key 与 preset.key 一致、kind 在 preset 间唯一。"""
    kinds_by_key: dict[str, str] = {}
    seen: dict[str, str] = {}
    for key, preset in presets.items():
        if preset.key != key:
            raise ValueError(
                f"EDITOR_NOTE_PRESETS[{key!r}].key={preset.key!r} 不一致；registry key 必须同名"
            )
        if not preset.kind:
            raise ValueError(f"EDITOR_NOTE_PRESETS[{key!r}] 缺少 kind")
        if preset.kind in seen:
            raise ValueError(
                f"EDITOR_NOTE_PRESETS 中 kind={preset.kind!r} 重复"
                f"（{seen[preset.kind]!r} 与 {key!r}）；preset:kind 必须 1:1"
            )
        seen[preset.kind] = key
        kinds_by_key[key] = preset.kind
    return kinds_by_key


# preset key → kind（1:1）；重复 kind 于 import 时 fail-loud。
EDITOR_NOTE_KINDS_BY_KEY: dict[str, str] = _build_kinds_by_key(EDITOR_NOTE_PRESETS)
# 全部已注册 kind 白名单。
EDITOR_NOTE_KINDS: frozenset[str] = frozenset(EDITOR_NOTE_KINDS_BY_KEY.values())
# kind → 渲染标签（txt 段尾前缀；epub 脚注前缀共用）。
_KIND_MARKER_LABELS: dict[str, str] = {
    preset.kind: preset.marker_label for preset in EDITOR_NOTE_PRESETS.values()
}


def kind_marker_label(kind: str) -> str:
    """返回 kind 对应的渲染标签；未知 kind 回空串（渲染端过滤用）。"""
    return _KIND_MARKER_LABELS.get(kind, "")


def _has_control_char(text: str) -> bool:
    """判断文本是否含控制字符（C0/C1），防模型输出写入不可见字符。"""
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _enabled_kind_set(enabled_kinds: Iterable[str] | None) -> frozenset[str]:
    """把启用 kind 入参规整为集合；None 表示全部已注册 kind。"""
    if enabled_kinds is None:
        return EDITOR_NOTE_KINDS
    return frozenset(
        kind.strip()
        for kind in enabled_kinds
        if isinstance(kind, str) and kind.strip() in EDITOR_NOTE_KINDS
    )


def validate_editor_notes(
    raw: Any,
    source: str,
    enabled_kinds: Iterable[str] | None = None,
) -> list[EditorNote]:
    """把 LLM 回传的原始註記列表过三闸，返回可落盘的 `EditorNote` 列表。

    三闸（比照 `analyzer.normalize_chapter_evidence` 先例）：

    1. **source 命中**：`quote` 必须是 `source` 的字面子串（防捏造）；
    2. **控制字符**：`quote`/`text` 不得含控制字符（防不可见注入）；
    3. **schema 白名单**：`kind` 须在已注册 kind 且在当前启用集内、`preset` 须已注册、
       `kind` 与 preset 的 kind 必须一致、`at` 须为白名单值；越权欄位剥離不落盘。

    只做上述结构性校验，**不设长度上限**（LLM 输出保护原则）。任何一条不过即丢弃该条，
    其余条目照常返回（条目级丢弃，非整批 raise）。
    """
    if not isinstance(raw, list):
        return []
    source_text = source if isinstance(source, str) else ""
    kinds = _enabled_kind_set(enabled_kinds)

    notes: list[EditorNote] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        preset_key = item.get("preset")
        if not isinstance(kind, str) or not isinstance(preset_key, str):
            continue
        kind = kind.strip()
        preset_key = preset_key.strip()
        preset = EDITOR_NOTE_PRESETS.get(preset_key)
        if preset is None or preset.kind != kind:
            # 未注册 preset / preset 与 kind 不匹配：整条丢弃（1:1 契约）。
            continue
        if kind not in kinds:
            # 未启用的 kind（含 config 只开部分 preset 的情形）：不生成、不落盘。
            continue
        at_raw = item.get("at", EDITOR_NOTE_AT_SEGMENT_END)
        if not isinstance(at_raw, str) or at_raw.strip() not in EDITOR_NOTE_ATS:
            continue
        quote_raw = item.get("quote")
        text_raw = item.get("text")
        if not isinstance(quote_raw, str) or not isinstance(text_raw, str):
            continue
        quote = quote_raw.strip()
        text = text_raw.strip()
        # 闸 1：quote 必须字面命中源文；空 quote 或空正文无意义。
        if not quote or not text or quote not in source_text:
            continue
        # 闸 2：控制字符。
        if _has_control_char(quote) or _has_control_char(text):
            continue
        # 闸 3：只保留白名单欄位（越权欄位自然被丢弃）。
        notes.append(
            EditorNote(
                kind=kind,
                preset=preset_key,
                at=at_raw.strip(),
                quote=quote,
                text=text,
            )
        )
    return notes


def _coerce_index(raw: Any) -> int | None:
    """把 LLM 回傳的批內編號轉為 int；bool/非整數浮點/非數字 → None（結構性反捏造）。"""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    return raw if isinstance(raw, int) else None


def _kinds_text(kinds: Iterable[str]) -> str:
    """把啟用 kind 依 registry 順序渲染為人類可讀代號串（提示詞注入用，順序穩定）。"""
    wanted = set(kinds)
    return "、".join(
        preset.kind for preset in EDITOR_NOTE_PRESETS.values() if preset.kind in wanted
    )


class EditorNoteAgent(Agent):
    """編者註記產生 Agent：偵測批（cheap）→ 生成批（strong，按 preset 一次一 kind）。

    兩階段都以段在**本批內的位置**（0 起）作 index，呼叫端負責映射回
    ``Segment.index``；這使同一段落跨批重送時語義不受章內絕對編號影響。

    失敗語義（Agent 契約）：``_ask_json`` 回退空結果並記 ``llm_ask_fallback``
    事件，不中斷管線；結構白名單不過的條目由 :func:`validate_editor_notes`
    條目級丟棄（不 raise）。
    """

    def detect(
        self,
        segments: Sequence[Segment],
        kinds: Iterable[str],
    ) -> dict[int, list[str]]:
        """判定哪些段值得產出編者註記，回傳 ``批內位置 → 候選 kind 清單``。

        只接受在本次啟用集內的 kind（結構性白名單）；空候選段不出現在結果中。
        非法/不可解析的回應回空 dict 並記事件（不 raise）。
        """
        allowed = frozenset(k for k in kinds if isinstance(k, str) and k in EDITOR_NOTE_KINDS)
        if not segments or not allowed:
            return {}
        segments = list(segments)
        sources = [seg.source for seg in segments]
        targets = [seg.target or "" for seg in segments]
        system = prompts.render(
            "editor_note_detect_system",
            src=self.src,
            tgt=self.tgt,
            editor_note_kinds_allowed=_kinds_text(allowed),
        )
        user = prompts.render(
            "editor_note_detect_user",
            src=self.src,
            tgt=self.tgt,
            n=len(segments),
            pairs=prompts.numbered_pairs(sources, targets),
        )
        data = self._ask_json(system, user, tier="cheap", default={})
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not isinstance(candidates, list):
            self._emit_event(
                "editor_notes_detect_invalid",
                tier="cheap",
                stage=type(self).__name__,
                segment_count=len(segments),
                response_type=type(data).__name__,
            )
            return {}
        found: dict[int, list[str]] = {}
        for item in candidates:
            if not isinstance(item, dict):
                continue
            index = _coerce_index(item.get("index"))
            if index is None or not 0 <= index < len(segments):
                continue
            raw_kinds = item.get("kinds")
            if not isinstance(raw_kinds, list):
                continue
            picked: list[str] = []
            for raw_kind in raw_kinds:
                if not isinstance(raw_kind, str):
                    continue
                kind = raw_kind.strip()
                if kind in allowed and kind not in picked:
                    picked.append(kind)
            if picked:
                found.setdefault(index, [])
                for kind in picked:
                    if kind not in found[index]:
                        found[index].append(kind)
        return found

    def generate_batch(
        self,
        segments: Sequence[Segment],
        preset: EditorNotePreset,
    ) -> GenerationBatch:
        """按一個 preset 為一批段產生註記。

        回傳 :class:`GenerationBatch`：``notes_by_position`` 是 ``批內位置 → 已過三閘的
        註記``，``ok`` 表示**本批生成是否成功**（呼叫端據此決定要不要替換既有註記）。

        ``ok=False`` 的判定（三種都代表「沒拿到可信結果」，不是「模型說不需要」）：
        LLM 例外／JSON 解析失敗（``_ask_json`` 回 ``None``）、回應非 dict/list、
        ``notes`` 缺失或非 list。合法空結果 ``{"notes": []}`` 是 ``ok=True``。

        一段可有多條註記（模型可對同一段給多個說明點）。``kind`` 取模型回傳值、
        缺省時用 preset.kind；``preset`` 一律以 registry key 回填（provenance
        單一真相，模型自填值不採信）。任一條目不過閘即條目級丟棄。
        """
        if not segments:
            return GenerationBatch({}, ok=False)
        segments = list(segments)
        sources = [seg.source for seg in segments]
        targets = [seg.target or "" for seg in segments]
        system = prompts.render(
            "editor_note_generate_system",
            src=self.src,
            tgt=self.tgt,
            editor_note_persona_clause=preset.persona_clause,
            editor_note_action_clause=preset.action_clause,
            editor_note_kind=preset.kind,
            editor_note_marker_label=preset.marker_label,
        )
        user = prompts.render(
            "editor_note_generate_user",
            src=self.src,
            tgt=self.tgt,
            n=len(segments),
            pairs=prompts.numbered_pairs(sources, targets),
        )
        # default=None：LLM／解析失敗與「模型回空結果」必須可區分，否則失敗會被
        # 當成「判定不需要」而清掉既有註記（資料遺失，見 10-29 hardening P0）。
        data = self._ask_json(system, user, tier="strong", default=None)
        if data is None:
            self._emit_event(
                "editor_notes_generate_invalid",
                tier="strong",
                stage=type(self).__name__,
                preset=preset.key,
                segment_count=len(segments),
                response_type="None",
                reason="llm_fallback",
            )
            return GenerationBatch({}, ok=False)
        notes_raw = data.get("notes") if isinstance(data, dict) else data
        if not isinstance(notes_raw, list):
            self._emit_event(
                "editor_notes_generate_invalid",
                tier="strong",
                stage=type(self).__name__,
                preset=preset.key,
                segment_count=len(segments),
                response_type=type(data).__name__,
                reason="bad_shape",
            )
            return GenerationBatch({}, ok=False)
        # 逐段聚合原始條目，再整段過閘（一次驗證一段的全部候選，避免重複掃描）。
        raw_by_index: dict[int, list[dict[str, Any]]] = {}
        for item in notes_raw:
            if not isinstance(item, dict):
                continue
            index = _coerce_index(item.get("index"))
            if index is None or not 0 <= index < len(segments):
                continue
            kind = item.get("kind")
            raw_by_index.setdefault(index, []).append(
                {
                    "kind": kind.strip() if isinstance(kind, str) and kind.strip() else preset.kind,
                    "preset": preset.key,
                    "at": item.get("at", EDITOR_NOTE_AT_SEGMENT_END),
                    "quote": item.get("quote"),
                    "text": item.get("text"),
                }
            )
        validated: dict[int, list[EditorNote]] = {}
        for index, raw_items in raw_by_index.items():
            notes = validate_editor_notes(
                raw_items,
                segments[index].source,
                frozenset({preset.kind}),
            )
            if notes:
                validated[index] = notes
        if notes_raw and not validated:
            # 模型有回東西但全數被三閘／白名單擋掉 → 結構不可信（捏造 quote、kind 錯、
            # index 越界）。與「合法空結果」區分：不得據此清掉既有註記。
            self._emit_event(
                "editor_notes_generate_invalid",
                tier="strong",
                stage=type(self).__name__,
                preset=preset.key,
                segment_count=len(segments),
                response_type=type(data).__name__,
                reason="validation_dropped",
            )
            return GenerationBatch({}, ok=False)
        return GenerationBatch(validated, ok=True)

    def generate(
        self,
        segment: Segment,
        preset: EditorNotePreset,
    ) -> list[EditorNote]:
        """單段產生註記（批量為 1 的便捷入口；批路徑走 :meth:`generate_batch`）。"""
        return self.generate_batch([segment], preset).notes_by_position.get(0, [])

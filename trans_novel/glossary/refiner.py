"""glossary refine：用既有 LLM client 深度研究指定術語並回寫 glossary.db。

研究是輔助呼叫（失敗回退 None，不阻擋）；回寫走既有 ``upsert_term`` 的
conflict 機制——target 與現有不同時保留現有譯法並記入未決衝突，等待
人工用 ``glossary resolve`` 裁定。零新依賴、零外部研究能力。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from ..agents import prompts
from ..agents.base import Agent
from ..config import Config
from ..llm.base import LLMClient
from .store import GlossaryStore, GlossaryTerm

# 術語研議 note 雙軌：短落地注（進庫供 translator）硬截斷上限。
# 獨立於 SSOT 鍵長（_MAX_TERM_LEN=64 管 source/target/alias），語義不同故單獨定義。
NOTE_MAX_LEN = 64


@dataclass(frozen=True)
class RefineSuggestion:
    """一次 LLM 深度研究的結構化結果。"""

    source: str
    target: str
    reading: str = ""
    aliases: list[str] = field(default_factory=list)
    note: str = ""
    rationale: str = ""


def _text(value: object, default: str = "") -> str:
    """把模型返回的标量字段规整为字符串。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return default


def _load_analysis(run_dir: str | None) -> dict:
    """載 run_dir 內 analysis.json；失敗回空 dict（prompt 退單條/空 scope）。"""
    if not run_dir:
        return {}
    path = os.path.join(run_dir, "analysis.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _character_group(analysis: dict, term: str) -> list[str] | None:
    """從 analysis.json 的 characters 取 term 所屬 alias group。

    ``term`` 命中某 character 的 ``source`` 或 ``aliases`` → 回 ``[source] + aliases``；
    否則 None（單條 refine）。group 權威來源是 analysis.json，不掃 glossary.db。
    """
    for c in analysis.get("characters", []) or []:
        src = c.get("source")
        aliases = c.get("aliases") or []
        if term == src or term in aliases:
            return [src] + [a for a in aliases if a != src]
    return None


def _book_scope_text(analysis: dict) -> str:
    """從 analysis.json 頂層取 content_rating/genre/tone 組書級 scope 塊（含標頭）。"""
    parts: list[str] = []
    if analysis.get("content_rating"):
        parts.append(f"內容分級：{analysis['content_rating']}")
    if analysis.get("genre"):
        parts.append(f"類型：{analysis['genre']}")
    if analysis.get("tone"):
        parts.append(f"語調：{analysis['tone']}")
    if not parts:
        return ""
    return "【書級設定】\n" + "\n".join(parts)


def _carry_orig_spelling(existing_note: str | None, new_note: str) -> str:
    """FOREIGN_LANG 術語 note 雙軌：新 note 缺 `原語:` 而既有 note 有 → 提取片段前置。

    提取規則：從 `原語:` 起，到最靠近的分隔符（`；`/`。`/`，`/`,`/換行）或結尾為止
    （取**最早**出現位置——分隔符檢查順序不得影響截取結果）。
    若新 note 已含 `原語:` 則原樣返回；若既有 note 無 `原語:` 也原樣返回。
    合併形如 `原語: 英語 harem；<new_note>`，`原語:` 恆在最前，64 截斷永不先砍掉它。
    """
    if "原語:" in new_note:
        return new_note
    old = existing_note or ""
    if "原語:" not in old:
        return new_note
    rest = old[old.index("原語:"):]
    positions = [p for p in (rest.find(sep) for sep in ("；", "。", "，", ",", "\n")) if p != -1]
    fragment = rest[: min(positions)] if positions else rest
    if new_note:
        return fragment + "；" + new_note
    return fragment


class Refiner(Agent):
    """對單一術語做單次結構化研究並回寫術語庫。"""

    def __init__(self, client: LLMClient, config: Config, run_dir: str | None = None):
        super().__init__(client, config)
        # 出現文脈構造器所需的 run 目錄（構造器注入，避免共享物件上的每次呼叫賦值）；
        # None 時跳過出現文脈（零 hit 語義不變）。
        self.run_dir: str | None = run_dir

    def research(
        self,
        source: str,
        existing_entry_context: str = "",
        store: GlossaryStore | None = None,
    ) -> RefineSuggestion | None:
        """研究指定術語，回傳建議；服務異常或輸出不可用時回 None。

        ``source`` 是 glossary 的 PK（原文术语）；``existing_entry_context`` 為既有條目的
        可讀文本摘要（供模型參考），空串表示無既有條目。
        ``store`` 提供時，從 ``analysis.json`` 取 alias group 與書級 scope 充實 prompt
        （refine 為單 leaf 定向：組僅作上下文，確保本 leaf 譯名與組內其他成員可區分）。
        """
        from ..nlp.grep import build_occurrence_context, build_ruby_context

        # 出現文脈塊（SSOT 構造器）：run_dir 未注入時回 ""（零 hit 語義不變）。
        occurrences = (
            build_occurrence_context(self.run_dir, source) if self.run_dir else ""
        )
        # ruby 讀音文脈：章節中帶作者振假名標注的段（glossary.reading 欄不準，故取自 source）。
        ruby_block = (
            build_ruby_context(self.run_dir, source) if self.run_dir else ""
        )
        analysis = _load_analysis(self.run_dir)
        group = _character_group(analysis, source) or [source]
        group_lines: list[str] = []
        for surface in group:
            row = store.get_term(surface) if store is not None else None
            if row is not None:
                line = f"- {surface} → {row.target}"
                if row.reading:
                    line += f"（讀音：{row.reading}）"
            else:
                line = f"- {surface}（尚無譯名）"
            group_lines.append(line)
        alias_group = (
            "【alias group（本術語所屬，供區分翻譯）\n" + "\n".join(group_lines)
            if len(group) > 1
            else ""
        )
        book_scope = _book_scope_text(analysis)
        system = prompts.render("glossary_refine_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "glossary_refine_user",
            src=self.src,
            tgt=self.tgt,
            source=source,
            existing=existing_entry_context or "（無）",
            occurrences=occurrences,
            reading_occurrences=ruby_block,
            alias_group=alias_group,
            book_scope=book_scope,
        )
        data = self._ask_json(system, user, tier="strong", default=None)
        if not isinstance(data, dict):
            return None
        returned_source = _text(data.get("source"))
        target = _text(data.get("target"))
        # 指定術語是 CLI 的回寫身份；模型不得藉輸出換掉 glossary 的 source PK。
        if returned_source != source or not target:
            return None
        raw_aliases = data.get("aliases")
        aliases = [cleaned for alias in (raw_aliases or []) if (cleaned := _text(alias))]
        return RefineSuggestion(
            source=returned_source,
            target=target,
            reading=_text(data.get("reading")),
            aliases=aliases,
            note=_text(data.get("note")),
            rationale=_text(data.get("rationale")),
        )

    def apply(
        self,
        store: GlossaryStore,
        suggestion: RefineSuggestion,
        chapter: int | None = None,
    ) -> str:
        """把建議回寫 glossary.db，回傳 'inserted'|'unchanged'|'conflict'。

        note 雙軌：短落地注硬截斷到 NOTE_MAX_LEN（64 字）再組 GlossaryTerm；
        完整推理保留在 rationale（僅展示，不進庫）。簽名不變。
        """
        # 保留既有 type/type_secondary（空讓位有值），避免 refine 路徑洗掉已入庫分類。
        existing = store.get_term(suggestion.source)
        existing_note = existing.note if existing is not None else ""
        # FOREIGN_LANG 術語：新 note 缺 `原語:` 而既有 note 有 → 提取片段前置（09-28-frontend-missing-orig-spelling）。
        note = _carry_orig_spelling(existing_note, suggestion.note)
        # note 硬截斷到 64 字（超長仍入庫，由 web 層 note_truncated 警告告知）。
        note = note[:NOTE_MAX_LEN]
        term = GlossaryTerm(
            source=suggestion.source,
            target=suggestion.target,
            reading=suggestion.reading,
            type=existing.type if existing is not None else "TERM",
            type_secondary=existing.type_secondary if existing is not None else "",
            aliases=list(suggestion.aliases),
            note=note,
        )
        term = store.validate_term_claim(
            term,
            writer="refiner",
            expected_source=suggestion.source,
        )
        return store.upsert_term(term, chapter=chapter)


__all__ = ["NOTE_MAX_LEN", "RefineSuggestion", "Refiner"]

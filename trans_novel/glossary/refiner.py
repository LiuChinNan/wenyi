"""glossary refine：用既有 LLM client 深度研究指定術語並回寫 glossary.db。

研究是輔助呼叫（失敗回退 None，不阻擋）；回寫走既有 ``upsert_term`` 的
conflict 機制——target 與現有不同時保留現有譯法並記入未決衝突，等待
人工用 ``glossary resolve`` 裁定。零新依賴、零外部研究能力。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..agents import prompts
from ..agents.base import Agent
from ..config import Config
from ..llm.base import LLMClient
from .store import GlossaryStore, GlossaryTerm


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


class Refiner(Agent):
    """對單一術語做單次結構化研究並回寫術語庫。"""

    def __init__(self, client: LLMClient, config: Config, run_dir: str | None = None):
        super().__init__(client, config)
        # 出現文脈構造器所需的 run 目錄（構造器注入，避免共享物件上的每次呼叫賦值）；
        # None 時跳過出現文脈（零 hit 語義不變）。
        self.run_dir: str | None = run_dir

    def research(self, source: str, existing_entry_context: str = "") -> RefineSuggestion | None:
        """研究指定術語，回傳建議；服務異常或輸出不可用時回 None。

        ``source`` 是 glossary 的 PK（原文术语）；``existing_entry_context`` 為既有條目的
        可讀文本摘要（供模型參考），空串表示無既有條目。
        """
        from ..nlp.grep import build_occurrence_context

        # 出現文脈塊（SSOT 構造器）：run_dir 未注入時回 ""（零 hit 語義不變）。
        occurrences = (
            build_occurrence_context(self.run_dir, source) if self.run_dir else ""
        )
        system = prompts.render("glossary_refine_system", src=self.src, tgt=self.tgt)
        user = prompts.render(
            "glossary_refine_user",
            src=self.src,
            tgt=self.tgt,
            source=source,
            existing=existing_entry_context or "（無）",
            occurrences=occurrences,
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
        """把建議回寫 glossary.db，回傳 'inserted'|'unchanged'|'conflict'。"""
        # 保留既有 type/type_secondary（空讓位有值），避免 refine 路徑洗掉已入庫分類。
        existing = store.get_term(suggestion.source)
        term = GlossaryTerm(
            source=suggestion.source,
            target=suggestion.target,
            reading=suggestion.reading,
            type=existing.type if existing is not None else "TERM",
            type_secondary=existing.type_secondary if existing is not None else "",
            aliases=list(suggestion.aliases),
            note=suggestion.note,
        )
        term = store.validate_term_claim(
            term,
            writer="refiner",
            expected_source=suggestion.source,
        )
        return store.upsert_term(term, chapter=chapter)


__all__ = ["RefineSuggestion", "Refiner"]

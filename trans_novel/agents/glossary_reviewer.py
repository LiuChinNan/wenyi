"""术语合并裁決 Agent（fast 档）。

GlossaryMerger：把一组疑似同实体重述的术语送 LLM，按严格 JSON 协议判定
如何合并为单一 canonical 条目（噪音维度见 system 提示词），返回结构化合并建议。
整响应级协议错误抛出 GlossaryMergeError。
"""

from __future__ import annotations

from typing import Any

from ..glossary.store import GlossaryTerm
from ..llm.json_parser import parse_json_result
from . import prompts
from .base import Agent


class GlossaryMergeError(ValueError):
    """术语合并模型返回了违反协议的结构化输出错误。"""

    def __init__(self, reason: str):
        super().__init__(f"术语合并输出协议错误：{reason}")
        self.reason = reason


class GlossaryMerger(Agent):
    def __init__(self, client: Any, config: Any):
        """保存共享客户端和配置，并初始化丢弃组记录。"""
        super().__init__(client, config)
        self.dropped: list[tuple[str, str]] = []

    def merge_group(self, group: list[GlossaryTerm]) -> dict[str, Any] | None:
        """对一组候选术语送 LLM 裁決合并；返回校验通过的 merge dict，非法则 None。

        协议错误（缺 complete / 非对象 / merges 非法）抛 GlossaryMergeError；
        语义违例（canonical/members 不命中组内 source）整组丢弃并返回 None，
        原因记入 ``self.dropped``。
        """
        if len(group) < 2:
            return None
        self.dropped = []
        system = prompts.render("glossary_merge_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "glossary_merge_user",
            n=len(group),
            numbered_terms=self._numbered_terms(group),
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            text = self.client.complete(
                messages,
                tier="cheap",
                json_mode=True,
                stage=type(self).__name__,
            )
        except Exception:
            raise
        try:
            parsed = parse_json_result(text)
        except ValueError:
            raise GlossaryMergeError("malformed_json") from None
        data = parsed.value
        if not isinstance(data, dict):
            raise GlossaryMergeError("response_not_object")
        if data.get("complete") is not True:
            raise GlossaryMergeError("completion_marker_missing")
        merges = data.get("merges")
        if not isinstance(merges, list) or not merges:
            raise GlossaryMergeError("merges_not_list")
        m = merges[0]
        if not isinstance(m, dict):
            raise GlossaryMergeError("merge_not_object")
        return self._validate_merge(m, group)

    def _validate_merge(
        self, m: dict[str, Any], group: list[GlossaryTerm]
    ) -> dict[str, Any] | None:
        """校验 canonical/members 命中组内 source、无重复、无遗漏；违例整组丢弃。"""
        group_sources = [t.source for t in group]
        group_set = set(group_sources)
        canonical = m.get("canonical")
        members = m.get("members")
        if not isinstance(canonical, str) or canonical not in group_set:
            self.dropped.append(("canonical_not_in_group", str(canonical)))
            return None
        if not isinstance(members, list) or not members:
            self.dropped.append(("members_invalid", canonical))
            return None
        member_set: set[str] = set()
        for mem in members:
            if not isinstance(mem, str):
                self.dropped.append(("member_not_str", canonical))
                return None
            if mem in member_set:
                self.dropped.append(("member_duplicate", canonical))
                return None
            member_set.add(mem)
        if canonical in member_set:
            self.dropped.append(("canonical_in_members", canonical))
            return None
        if member_set != group_set - {canonical}:
            self.dropped.append(("members_mismatch", canonical))
            return None
        raw_aliases = m.get("aliases")
        aliases = (
            [a for a in raw_aliases if isinstance(a, str)]
            if isinstance(raw_aliases, list)
            else []
        )
        target = m.get("target")
        reading = m.get("reading")
        note = m.get("note")
        return {
            "canonical": canonical,
            "members": list(members),
            "target": target if isinstance(target, str) else None,
            "reading": reading if isinstance(reading, str) else None,
            "aliases": aliases,
            "note": note if isinstance(note, str) else "",
        }

    @staticmethod
    def _numbered_terms(terms: list[GlossaryTerm]) -> str:
        """把术语列表渲染为编号条目文本（供合并 prompt 列举候选组）。"""
        lines = []
        for i, t in enumerate(terms):
            meta = []
            if t.reading:
                meta.append(f"读音:{t.reading}")
            if t.type:
                meta.append(f"类型:{t.type}")
            if t.aliases:
                meta.append(f"别名:{','.join(t.aliases)}")
            tag = f"（{'; '.join(meta)}）" if meta else ""
            lines.append(f"[{i}] 原文：{t.source} → 译文：{t.target}{tag}")
        return "\n".join(lines)


__all__ = ["GlossaryMergeError", "GlossaryMerger"]

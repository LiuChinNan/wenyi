"""术语合并（glossary-merge 命令）：零 LLM 预分组 + 应用。

- ``pre_group_terms``：确定性预分组（子串包含 / 共享别名 / 相同 target），
  union-find 合并为 size>=2 的候选组，供 LLM 裁決。
- ``apply_merge_plan``：对通过校验的合并计划应用——canonical 吸收成员独有
  别名/reading/note，成员标记 retired 且 note 追加 merged→ 溯源；target 冲突
  走 term_conflicts 不直接覆写（由 ``GlossaryStore.merge_absorb`` 负责）。
"""

from __future__ import annotations

from typing import Any

from .store import GlossaryTerm, _match_text

# 敬稱/後綴（reading 校驗，2026-09-17 merge-prompt-kana-review）
# 漢字與假名形並列：state 證據顯示污染形多為假名（はねだせんせい、ひいらぎさん）。
_HONORIFIC_SUFFIXES = (
    "さん",
    "くん",
    "ちゃん",
    "先生",
    "せんせい",
    "教授",
    "女史",
)


def _strip_honorific(reading: str) -> str:
    """去除 reading 中的敬稱/後綴，返回純讀音。

    例：「ひいらぎさん」→「ひいらぎ」；「はねだせんせい」→「はねだ」。
    無後綴時原樣返回。
    """
    if not reading:
        return reading
    for suffix in _HONORIFIC_SUFFIXES:
        if reading.endswith(suffix):
            return reading[: -len(suffix)]
    return reading


def pre_group_terms(terms: list[GlossaryTerm]) -> list[list[GlossaryTerm]]:
    """零 LLM 确定性预分组：子串包含 / 共享别名 / 相同 target 合并为同组（size>=2）。

    归一化（NFKC + casefold）后做 union-find：任意两条满足「source 互为子串 /
    共享任一别名 / target 相同」即并入同组；最终只保留成员数 >=2 的组。
    """
    n = len(terms)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    norm_src = [_match_text(t.source) for t in terms]
    norm_tgt = [_match_text(t.target) for t in terms]
    norm_aliases = [{_match_text(a) for a in t.aliases} for t in terms]

    for i in range(n):
        si, ti, ai = norm_src[i], norm_tgt[i], norm_aliases[i]
        for j in range(n):
            if i == j:
                continue
            sj = norm_src[j]
            # 子串包含（双向）
            if si and sj and (si in sj or sj in si):
                union(i, j)
                continue
            # 相同 target
            if ti and ti == norm_tgt[j]:
                union(i, j)
                continue
            # 共享别名
            if ai and ai & norm_aliases[j]:
                union(i, j)

    groups: dict[int, list[GlossaryTerm]] = {}
    for idx, t in enumerate(terms):
        groups.setdefault(find(idx), []).append(t)
    return [g for g in groups.values() if len(g) >= 2]


def apply_merge_plan(store: Any, plan: dict[str, Any]) -> tuple[bool, int]:
    """应用一个通过校验的合并计划。

    canonical 吸收成员独有别名 / 缺失 reading / 合并理由 note 片段；target 与
    canonical 当前不同则记 term_conflicts（不覆写）。成员全部 retired，note
    追加 ``merged→<canonical>``。返回 (canonical 是否改动, 已 retired 成员数)。
    """
    note_append = "\n".join(f"{m}: {plan.get('note', '')}" for m in plan["members"]).strip()
    reading = _strip_honorific(plan.get("reading", ""))
    absorbed = store.merge_absorb(
        plan["canonical"],
        aliases=plan["aliases"],
        reading=reading or None,
        note_append=note_append or None,
        target=plan["target"],
    )
    retired = 0
    for m in plan["members"]:
        if store.retire_term(m, note_append=f"merged→{plan['canonical']}"):
            retired += 1
    return absorbed, retired


__all__ = ["apply_merge_plan", "pre_group_terms"]

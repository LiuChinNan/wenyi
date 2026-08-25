"""术语噪音审校 Agent（fast 档）。

GlossaryReviewer：分批把术语表送 LLM，按严格 JSON 协议逐条判定
keep / noise（噪音维度见 system 提示词），返回逐条结构化判定。整响应级协议
错误（缺 complete 标记 / 非对象 / reviews 非列表）抛出 GlossaryReviewError；
条目级畸形（非对象条目 / 未知 source / verdict 非法）丢弃并记录，不中断整批。
"""

from __future__ import annotations

from typing import Any

from ..glossary.store import GlossaryTerm
from ..llm.json_parser import parse_json_result
from . import prompts
from .base import Agent


class GlossaryReviewError(ValueError):
    """术语审校模型返回了违反协议的结构化输出错误。"""

    def __init__(self, reason: str):
        super().__init__(f"术语审校输出协议错误：{reason}")
        self.reason = reason


class GlossaryReviewer(Agent):
    def __init__(self, client: Any, config: Any):
        """保存共享客户端和配置，并初始化未知 source 丢弃记录。"""
        super().__init__(client, config)
        self.dropped_unknown: list[str] = []

    def review_terms(self, terms: list[GlossaryTerm]) -> list[dict[str, Any]]:
        """审校一批术语，返回逐条判定（仅含模型有效输出）。

        模型应返回本批全部条目的判定；条目级畸形（非对象 / 未知 source /
        verdict 非法）丢弃并记录到 ``dropped_unknown``；整响应级协议错误
        （缺 complete 标记 / 非对象 / reviews 非列表）抛出异常。
        """
        if not terms:
            return []
        self.dropped_unknown = []
        system = prompts.render("glossary_reviewer_system", src=self.src, tgt=self.tgt)
        user = prompts.render(
            "glossary_reviewer_user",
            n=len(terms),
            n_minus_1=str(len(terms) - 1),
            numbered_terms=self._numbered_terms(terms),
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        # 韌性（08-26-glossary-reviewer-retry）：fast-tier 模型偶發漏給 "complete"
        # 標記（或輸出偶發畸形），若直接 raise 會中止整輪審校。對這類「可能為瞬時」
        # 的協議錯誤重試，保留協議嚴格性（仍要求 complete），只加韌性。
        # response_not_object 為確定性錯誤（合法 JSON 但非物件），不重試。
        MAX_ATTEMPTS = 3
        last_err: GlossaryReviewError | None = None
        data: dict[str, Any] | None = None
        for _ in range(MAX_ATTEMPTS):
            try:
                text = self.client.complete(
                    messages,
                    tier="strong",
                    json_mode=True,
                    stage=type(self).__name__,
                )
            except Exception:
                raise
            try:
                parsed = parse_json_result(text)
            except ValueError:
                last_err = GlossaryReviewError("malformed_json")
                continue
            candidate = parsed.value
            if not isinstance(candidate, dict):
                raise GlossaryReviewError("response_not_object")
            # 不強制 complete 為最後一個欄位：術語審校無進度回執語義，位置要求純屬脆弱。
            # 只校驗標記存在且為真；模型可在 reviews 之外附加其它鍵（如 note）。
            if candidate.get("complete") is not True:
                last_err = GlossaryReviewError("completion_marker_missing")
                continue
            data = candidate
            break
        if data is None:
            raise last_err or GlossaryReviewError("completion_marker_missing")
        reviews = data.get("reviews")
        if not isinstance(reviews, list):
            raise GlossaryReviewError("reviews_not_list")

        batch_sources = {t.source for t in terms}
        results: list[dict[str, Any]] = []
        for item in reviews:
            if not isinstance(item, dict):
                # 条目级畸形（字符串/数字等）：丢弃并记录，不炸整批。
                self.dropped_unknown.append(f"review_not_object:{item!r}"[:120])
                continue
            source = item.get("source")
            if source not in batch_sources:
                # 记录并丢弃未知 source（模型编造 / 串批）
                self.dropped_unknown.append(str(source))
                continue
            verdict = item.get("verdict")
            if verdict not in ("keep", "noise"):
                # 条目级语义违例：丢弃并记录，不中断其余条目。
                self.dropped_unknown.append(f"invalid_verdict:{source}")
                continue
            reason = item.get("reason")
            if not isinstance(reason, str):
                reason = "" if reason is None else str(reason)
            suggested = item.get("suggested_type")
            # merge_into：仅当命中本批内另一条目 source（且非自身）时保留，否则丢弃并记录
            merge_into = item.get("merge_into")
            if merge_into is not None:
                if (
                    not isinstance(merge_into, str)
                    or merge_into not in batch_sources
                    or merge_into == source
                ):
                    self.dropped_unknown.append(f"merge_into:{merge_into}")
                    merge_into = None
            suggested_target = item.get("suggested_target")
            if suggested_target is not None and not isinstance(suggested_target, str):
                suggested_target = None
            results.append(
                {
                    "source": source,
                    "verdict": verdict,
                    "reason": reason,
                    "suggested_type": suggested if isinstance(suggested, str) else None,
                    "merge_into": merge_into,
                    "suggested_target": suggested_target,
                }
            )
        # 后置校验：merge_into 目标自身被判 noise 时该字段无意义（链式退役），
        # 丢弃并记录。需在全部条目判定收集完毕后统一裁决。
        verdict_by_source = {r["source"]: r["verdict"] for r in results}
        for r in results:
            target = r.get("merge_into")
            if target is not None and verdict_by_source.get(target) == "noise":
                self.dropped_unknown.append(f"merge_into_noise_target:{target}")
                r["merge_into"] = None
        return results

    @staticmethod
    def _numbered_terms(terms: list[GlossaryTerm]) -> str:
        """把术语列表渲染为带编号、含类型/性别/别名/备注的待审条目。"""
        lines: list[str] = []
        for i, t in enumerate(terms):
            meta: list[str] = []
            if t.type:
                meta.append(f"类型:{t.type}")
            if t.gender:
                meta.append(f"性别:{t.gender}")
            if t.aliases:
                meta.append(f"别名:{','.join(t.aliases)}")
            if t.note:
                meta.append(f"备注:{t.note}")
            tag = f"（{'; '.join(meta)}）" if meta else ""
            lines.append(f"[{i}] 原文：{t.source} → 译文：{t.target}{tag}")
        return "\n".join(lines)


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
        user = prompts.render(
            "glossary_merge_user",
            n=len(group),
            numbered_terms=GlossaryReviewer._numbered_terms(group),
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            text = self.client.complete(
                messages,
                tier="fast",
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


__all__ = ["GlossaryMergeError", "GlossaryMerger", "GlossaryReviewError", "GlossaryReviewer"]

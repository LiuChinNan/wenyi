"""润色 Agent（强档）。

在审校通过的直译稿上做中文文学性二次加工：不增删信息、保持段数不变。
polish / expand / drill 三种模式共用同一个严格等长 mutation 契约：结构化输出
错误（JSON 不可解析 / 数量不符 / 元素非字符串 / 空元素）一律上抛 PolisherError，
绝不静默原样返回当成功。
"""

from __future__ import annotations

from ..glossary.store import GlossaryTerm
from ..llm.json_parser import JsonParseError
from . import prompts
from .base import Agent

#: 章节级润色支持的三种模式；CLI --mode 与 Orchestrator 共用此常量。
POLISH_MODES = ("polish", "expand", "drill")


class PolisherError(ValueError):
    """润色模型返回了结构上不可用的输出（等长契约被破坏）。"""

    def __init__(self, reason: str, *, detail: str = ""):
        message = f"润色输出协议错误：{reason}"
        if detail:
            message += f"（{detail}）"
        super().__init__(message)
        self.reason = reason


class Polisher(Agent):
    def rewrite(
        self,
        mode: str,
        targets: list[str],
        *,
        sources: list[str] | None = None,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
    ) -> list[str]:
        """按指定 mode 执行一次严格等长润色，返回与输入一一对应的译文列表。

        - ``polish``：等长文学性润色（默认）。
        - ``expand``：沿 style/glossary 方向加概念与细节；段内多段以 \\n 分隔。
        - ``drill``：剃刀式收紧段内文字、不删段。

        传入 ``sources`` 时先验证与 targets 等长，并把对应原文注入提示词，
        让模型以原文语域为锚判断软化；``sources`` 为 None 时不注入（退化兼容）。

        大批次（D8）：按源文字符预算 ``int(max_chars_per_batch * 2/3)`` 连续分包，
        逐子批润色后按序拼接，降低单批段数——thinking 模式下模型对大批次等长
        JSON 输出不稳定（偶发多/少项），小批次更稳。**不新增 config**。

        拆半重试（D9）：子批结构化失败（PolisherError）且批 >1 段时对半递归重试，
        单段仍失败才上抛。任何结构化错误（JSON 不可解析 / 数量不符 / 元素非
        字符串 / 空白元素）→ PolisherError（snake_case 错误码），不静默原样返回。
        """
        if mode not in POLISH_MODES:
            raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")
        if not targets:
            return []
        if sources is not None and len(sources) != len(targets):
            raise PolisherError("source_target_mismatch")

        budget = int(self.config.segment.max_chars_per_batch * 2 / 3)
        chunks = self._pack_by_budget(targets, sources, budget)
        result: list[str] = []
        for sub_targets, sub_sources in chunks:
            result.extend(
                self._adaptive(
                    mode,
                    sub_targets,
                    sub_sources,
                    glossary_terms,
                    style,
                )
            )
        return result

    def _pack_by_budget(
        self,
        targets: list[str],
        sources: list[str] | None,
        budget: int,
    ) -> list[tuple[list[str], list[str] | None]]:
        """按源文字符预算把 targets（及对应 sources）保序打包成若干连续子批。

        预算口径优先用 source（原文）；sources 为 None 时退化用 targets 字符数。
        单段超预算仍独立成批（不能拆段），与 orchestrator._pack_contiguous 语义一致。
        """
        chunks: list[tuple[list[str], list[str] | None]] = []
        cur_t: list[str] = []
        cur_s: list[str] = []
        size = 0
        for i, target in enumerate(targets):
            length = len(sources[i]) if sources is not None else len(target)
            if cur_t and size + length > budget:
                chunks.append((cur_t, cur_s if sources is not None else None))
                cur_t, cur_s = [], []
                size = 0
            cur_t.append(target)
            if sources is not None:
                cur_s.append(sources[i])
            size += length
        if cur_t:
            chunks.append((cur_t, cur_s if sources is not None else None))
        return chunks

    def _adaptive(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
    ) -> list[str]:
        """对单个子批执行润色；mismatch/malformed 失败且批 >1 段时对半递归重试（D9）。

        只对「段数不符 / JSON 不可解析」这类可经缩小输入自愈的错误拆半；
        invalid/empty（元素质量错误）拆半无济于事，直接上抛。
        """
        try:
            return self._rewrite_once(mode, targets, sources, glossary_terms, style)
        except PolisherError as error:
            # 仅 malformed_json（解析失败）可经拆半自愈；polished_mismatch（段数不符）
            # 拆半无法修复（LLM 返回段数与批次大小无关），必须硬抛以维持等长契约
            # （不静默原样返回，见模块 docstring）。
            if error.reason != "malformed_json":
                raise
            if len(targets) <= 1:
                raise
            mid = len(targets) // 2
            self.client._emit_event(
                "polish_chunk_split",
                count=len(targets),
                left_count=mid,
                right_count=len(targets) - mid,
                reason=error.reason,
            )
            left = self._adaptive(
                mode,
                targets[:mid],
                sources[:mid] if sources is not None else None,
                glossary_terms,
                style,
            )
            right = self._adaptive(
                mode,
                targets[mid:],
                sources[mid:] if sources is not None else None,
                glossary_terms,
                style,
            )
            return left + right

    def _rewrite_once(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
    ) -> list[str]:
        """对单个子批执行一次润色并校验等长契约，返回译文列表。"""
        n = len(targets)
        # 模板命名：polish → polisher_system/user；expand/drill → polisher_<mode>_system/user
        if mode == "polish":
            system_name, user_name = "polisher_system", "polisher_user"
        else:
            system_name = f"polisher_{mode}_system"
            user_name = f"polisher_{mode}_user"
        system = prompts.render(system_name, src=self.src, tgt=self.tgt)
        user = prompts.render(
            user_name,
            src=self.src,
            tgt=self.tgt,
            glossary=prompts.render_glossary(glossary_terms or []),
            style=style or "（无）",
            n=n,
            numbered_target=prompts.numbered(targets),
            numbered_source=(
                "【对应原文（供語域守恆參考）】\n" + prompts.numbered(sources)
                if sources is not None
                else ""
            ),
        )
        try:
            items = self._ask_json(system, user, tier="strong", key="polished")
        except JsonParseError as error:
            raise PolisherError("malformed_json") from error
        # 一次校验通过全部契约：等长 + 元素必须为字符串 + 去空白后非空。
        # 不做 str() 强转——null/0 等非法元素直接报错，防止把正文写坏。
        if not isinstance(items, list):
            raise PolisherError("polished_mismatch", detail="items 非 list")
        if len(items) != n:
            raise PolisherError(
                "polished_mismatch", detail=f"items={len(items)}, n={n}"
            )
        for item in items:
            if not isinstance(item, str):
                raise PolisherError("invalid_polished_item")
            if not item.strip():
                raise PolisherError("empty_polished_item")
        return list(items)


__all__ = ["POLISH_MODES", "Polisher", "PolisherError"]

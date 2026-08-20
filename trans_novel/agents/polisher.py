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

        任何结构化错误（JSON 不可解析 / 数量不符 / 元素非字符串 / 空白元素）
        → PolisherError（snake_case 错误码），不静默原样返回。
        """
        if mode not in POLISH_MODES:
            raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")
        if not targets:
            return []
        if sources is not None and len(sources) != len(targets):
            raise PolisherError("source_target_mismatch")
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

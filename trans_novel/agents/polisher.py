"""润色 Agent（强档）。

在审校通过的直译稿上做中文文学性二次加工：不增删信息、保持段数不变。
polish / expand / drill 三种模式共用同一个严格等长 mutation 契约：结构化输出
错误（JSON 不可解析 / 数量不符 / 元素非字符串 / 空元素）一律上抛 PolisherError，
绝不静默原样返回当成功。

恢复策略（推翻旧版「拆半无法修复 mismatch」的空想假设——项目 D8 已证明小批次
段数更稳定，故 mismatch 同样可经缩小输入自愈）：
  - malformed_json / polished_mismatch：先整批「纠偏重投」（把应返回段数明确回灌
    模型，常自愈 off-by-one），失败且批 >1 段时对半递归；单段仍失败才上抛。
  - invalid_polished_item / empty_polished_item：元素质量错误，重投/拆半均改不了
    值，直接上抛以维持等长契约（不静默原样返回）。
"""

from __future__ import annotations

import datetime
import json
import os

from ..glossary.store import GlossaryTerm
from ..llm.json_parser import JsonParseError, parse_json_loose
from . import prompts
from .base import Agent

#: 章节级润色支持的三种模式；CLI --mode 与 Orchestrator 共用此常量。
POLISH_MODES = ("polish", "expand", "drill")

#: 整批纠偏重投上限：同一子批在拆半前最多重投几次（防无限重试）。
MAX_RECOVERY_ROUNDS = 2


def _corrective_note(error: PolisherError | None, n: int) -> str:
    """构造「纠偏重投」提示段：把失败原因、应返回段数、以及模型实际返回的内容回灌。"""
    if error is None:
        return ""
    lines = ["\n【纠偏重投】上一次输出未满足等长契约（" + error.reason + "）。"]
    if error.got is not None:
        excerpt = json.dumps(error.got, ensure_ascii=False)
        if len(excerpt) > 2000:
            excerpt = excerpt[:2000] + "…(截断)"
        got_len = len(error.got) if isinstance(error.got, list) else "非列表"
        lines.append(
            f"你实际返回了 {got_len} 项（应为 {n} 项）。你的输出如下，请逐段比对上方"
            f"编号输入，补全/拆分/修正使得恰好 {n} 项：\n{excerpt}"
        )
    elif error.raw:
        excerpt = error.raw
        if len(excerpt) > 2000:
            excerpt = excerpt[:2000] + "…(截断)"
        lines.append(
            f"你上次的输出无法解析为合法 JSON。原始输出（前 2000 字）如下，请只输出"
            f"合法 JSON，形如 {{\"polished\":[...]}}：\n{excerpt}"
        )
    lines.append(
        f"修正后重新输出完整 JSON：polished 数组长度必须恰好为 {n}，"
        "与上方输入段一一对应，不得合并、拆分或遗漏任何一段。\n"
    )
    return "\n".join(lines)


class PolisherError(ValueError):
    """润色模型返回了结构上不可用的输出（等长契约被破坏）。"""

    def __init__(self, reason: str, *, detail: str = "", raw: str = "", got: object = None):
        message = f"润色输出协议错误：{reason}"
        if detail:
            message += f"（{detail}）"
        super().__init__(message)
        self.reason = reason
        self.detail = detail
        self.raw = raw  # 模型原始输出（malformed_json / 日志用）
        self.got = got  # 解析后但违反契约的内容（mismatch/invalid 用）


class Polisher(Agent):
    def __init__(self, client, config):
        super().__init__(client, config)
        # 书籍状态目录（由 Orchestrator 在每次运行时注入）；非空时把润色失败时的
        # 完整模型输出持久化到该目录下的 polish_errors.jsonl 供事后排查。
        self.run_dir: str | None = None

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

    def _log_structural_error(
        self,
        reason: str,
        n: int,
        *,
        got: object = None,
        raw: str = "",
        index: int | None = None,
        system: str = "",
        user: str = "",
    ) -> None:
        """把结构化失败（模型实际返回 + 错误模式 + 当时输入）写入运行事件与书籍错误日志。"""
        got_excerpt = None
        got_len = None
        if got is not None:
            got_len = len(got) if isinstance(got, list) else None
            try:
                got_excerpt = json.dumps(got, ensure_ascii=False)[:500]
            except (TypeError, ValueError):
                got_excerpt = str(got)[:500]
        raw_excerpt = raw[:500] if raw else None
        self.client._emit_event(
            "polish_structural_error",
            reason=reason,
            expected=n,
            got_len=got_len,
            index=index,
            got_excerpt=got_excerpt,
            raw_excerpt=raw_excerpt,
        )
        # 完整原始输出（不截断）与当时输入持久化到书籍状态目录，便于事后排查
        if self.run_dir:
            self._append_error_log(
                {
                    "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "reason": reason,
                    "expected": n,
                    "got_len": got_len,
                    "index": index,
                    "got": got,
                    "raw": raw,
                    "input": {"system": system, "user": user},
                }
            )

    def _append_error_log(self, record: dict) -> None:
        """追加一行完整错误记录到 <run_dir>/polish_errors.jsonl。"""
        if not self.run_dir:
            return
        path = os.path.join(self.run_dir, "polish_errors.jsonl")
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            # 日志写入失败不得影响润色主流程
            pass

    def _adaptive(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        depth: int = 0,
    ) -> list[str]:
        """对单个子批执行润色；可自愈的结构化错误先整批纠偏重投、再拆半递归。

        恢复分级（见模块 docstring）：
          - malformed_json / polished_mismatch：先整批纠偏重投（廉价，常自愈
            off-by-one），失败且批 >1 段时对半递归；单段仍失败才上抛。
          - invalid_polished_item / empty_polished_item：元素质量错误，重投/拆半
            均无法修复，直接上抛以维持等长契约（不静默原样返回）。
        """
        try:
            return self._rewrite_once(mode, targets, sources, glossary_terms, style)
        except PolisherError as error:
            # 元素质量错误：重投与拆半都改不了值，硬抛（维持非静默契约）
            if error.reason in ("invalid_polished_item", "empty_polished_item"):
                raise
            # 已到单段仍不符契约 → 真正的模型失败，无法再拆，上抛
            if len(targets) <= 1:
                raise
            # 1) 整批纠偏重投（廉价优先）：把失败原因与实际返回内容回灌，常能自愈
            if depth < MAX_RECOVERY_ROUNDS:
                try:
                    recovered = self._rewrite_once(
                        mode,
                        targets,
                        sources,
                        glossary_terms,
                        style,
                        corrective=error,
                    )
                except PolisherError:
                    pass  # 落到拆半
                else:
                    self.client._emit_event(
                        "polish_recovered",
                        reason=error.reason,
                        via="corrective_retry",
                        count=len(targets),
                    )
                    return recovered
            # 2) 拆半递归：规模是大批次段数漂移主因，缩小后更稳定（见 D8）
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
                depth=0,
            )
            right = self._adaptive(
                mode,
                targets[mid:],
                sources[mid:] if sources is not None else None,
                glossary_terms,
                style,
                depth=0,
            )
            return left + right

    def _rewrite_once(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        corrective: PolisherError | None = None,
    ) -> list[str]:
        """对单个子批执行一次润色并校验等长契约，返回译文列表。

        corrective 非 None 时表示这是一次「纠偏重投」：把上一次的失败原因与应
        返回段数明确回灌给模型，常能自愈 off-by-one 这类段数漂移。
        """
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
            corrective=_corrective_note(corrective, n),
        )
        text = self.client.complete(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            tier="strong",
            json_mode=True,
            stage=type(self).__name__,
        )
        try:
            data = parse_json_loose(text)
        except JsonParseError:
            self._log_structural_error("malformed_json", n, raw=text, system=system, user=user)
            raise PolisherError("malformed_json", raw=text) from None
        items = data.get("polished") if isinstance(data, dict) else data
        # 一次校验通过全部契约：等长 + 元素必须为字符串 + 去空白后非空。
        # 不做 str() 强转——null/0 等非法元素直接报错，防止把正文写坏。
        if not isinstance(items, list):
            self._log_structural_error(
                "polished_mismatch", n, got=items, raw=text, system=system, user=user
            )
            raise PolisherError(
                "polished_mismatch", detail="items 非 list", got=items, raw=text
            )
        if len(items) != n:
            self._log_structural_error(
                "polished_mismatch", n, got=items, raw=text, system=system, user=user
            )
            raise PolisherError(
                "polished_mismatch", detail=f"items={len(items)}, n={n}", got=items, raw=text
            )
        for idx, item in enumerate(items):
            if not isinstance(item, str):
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError("invalid_polished_item", got=items, raw=text)
            if not item.strip():
                self._log_structural_error(
                    "empty_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError("empty_polished_item", got=items, raw=text)
        return list(items)


__all__ = ["POLISH_MODES", "Polisher", "PolisherError"]

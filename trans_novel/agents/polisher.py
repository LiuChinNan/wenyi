"""润色 Agent（强档）。

在审校通过的直译稿上做中文文学性二次加工：不增删信息、保持段数不变。
polish / expand / drill 三种模式共用同一个严格等长 mutation 契约：结构化输出
错误（JSON 不可解析 / 索引对象缺失或重复 / 元素非字符串 / 空元素）一律上抛
PolisherError，绝不静默原样返回当成功。

输出契约（2026-08-24 由纯数组改为带索引对象数组）：模型须返回
  {"polished":[{"i":0,"text":"第0段"},{"i":1,"text":"第1段"},…]}
其中 i 为 0..n-1 的整数、text 为非空白字符串；索引集合必须恰为 {0..n-1}
（缺/重皆拒）。乱序返回由本地按 i 升序重排，不需重投。

恢复策略（主上定案：不缩小批次上下文）：
  - malformed_json / polished_mismatch / empty_polished_item：先整批「纠偏重投」
    （把失败原因与应返回形状回灌模型，常自愈 off-by-one / 段合并位移），最多
    MAX_RECOVERY_ROUNDS 轮；仍失败才上抛 abort。
  - invalid_polished_item：i/text 型别错误属协议违例，值不可信，直接上抛以维持
    等长契约（不静默原样返回）。
  - empty_content（EmptyContentError）：thinking 模型烧尽输出预算、正文为空；
    原输入重投已证无效且昂贵，故不纠偏，批 >1 段且未砍过 → 对半拆两份各重投
    一次（缩短思考长度），砍半后仍空或单段则上抛。
  - fractional_polished_index（PolisherError）：伪造真分数索引（如 10.5），属段复制
    漂移；不纠偏重投，批 >1 段且未砍过 → 对半拆两份各重投一次，单段或已砍过则上抛
    （与 empty_content 共用 empty_splits 上限）。
  - duplicate_polished_item（PolisherError）：按 i 升序后相邻两段 text 去空白后相同且
    对应原文不同，属段复制漂移；同样走对半重投一次，单段或已砍过则上抛。
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Any

from ..glossary.store import GlossaryStore, GlossaryTerm
from ..llm.budget import CLAMP_FLOOR, input_budget_for, split_batch_by_budget
from ..llm.errors import EmptyContentError
from ..llm.json_parser import JsonParseError, parse_json_loose
from . import prompts
from .base import Agent

#: 章节级润色支持的三种模式；CLI --mode 与 Orchestrator 共用此常量。
POLISH_MODES = ("polish", "expand", "drill")

#: 整批纠偏重投上限：同一子批最多重投几轮（防无限重试；不缩小上下文）。
MAX_RECOVERY_ROUNDS = 2


def _corrective_note(error: PolisherError | None, n: int) -> str:
    """构造「纠偏重投」提示段：把失败原因、应返回形状、以及模型实际返回的内容回灌。"""
    if error is None:
        return ""
    lines = ["\n【纠偏重投】上一次输出未满足等长契约（" + error.reason + "）。"]
    if error.detail:
        lines.append(f"具体问题：{error.detail}。")
    if error.got is not None:
        excerpt = json.dumps(error.got, ensure_ascii=False)
        if len(excerpt) > 2000:
            excerpt = excerpt[:2000] + "…(截断)"
        got_len = len(error.got) if isinstance(error.got, list) else "非列表"
        lines.append(
            f"你实际返回了 {got_len} 项（应为 {n} 项，索引恰为 0..{n - 1}）。"
            f"你的输出如下，请逐段比对上方编号输入，修正使得索引恰为 0..{n - 1}：\n{excerpt}"
        )
    elif error.raw:
        excerpt = error.raw
        if len(excerpt) > 2000:
            excerpt = excerpt[:2000] + "…(截断)"
        lines.append(
            f"你上次的输出无法解析为合法 JSON。原始输出（前 2000 字）如下，请只输出"
            f"合法 JSON，形如 {{\"polished\":[{{\"i\":0,\"text\":\"…\"}},…]}}：\n{excerpt}"
        )
    lines.append(
        f"修正后重新输出完整 JSON：polished 必须是对象数组，每项含整数 \"i\"（恰为"
        f" 0..{n - 1}，不得缺漏或重复）与字符串 \"text\"（非空白），"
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
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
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

        恢复（见模块 docstring）：子批结构化失败（PolisherError）走整批纠偏重投，
        最多 MAX_RECOVERY_ROUNDS 轮，不缩小上下文；单段仍失败才上抛。任何结构化
        错误（JSON 不可解析 / 索引缺失或重复 / 元素非字符串 / 空白元素）→
        PolisherError（snake_case 错误码），不静默原样返回。
        """
        if mode not in POLISH_MODES:
            raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")
        if not targets:
            return []
        if sources is not None and len(sources) != len(targets):
            raise PolisherError("source_target_mismatch")

        budget = int(self.config.segment.max_chars_per_batch * 2 / 3)
        chunks = self._pack_by_budget(targets, sources, budget, speakers, statuses)
        # Option A 总帐口径（2026-10-25 review-budget-glossary-bloat）：真实的请求
        # 粒度是 _pack_by_budget 切出的子批，故预算折半与术语命中子集都在此落地
        # （contract：glossary_terms 是候选池，最终注入按子批命中子集渲染）。
        ledger = self.config.llm.max_tokens
        budget_tokens = input_budget_for(ledger, CLAMP_FLOOR) if ledger is not None else None
        result: list[str] = []
        for group in chunks:
            for piece in self._split_pieces_by_budget(
                group, mode, glossary_terms, style, characters, budget_tokens
            ):
                sub_targets, sub_sources, sub_glossary, sub_speakers, sub_statuses = piece
                result.extend(
                    self._adaptive(
                        mode,
                        sub_targets,
                        sub_sources,
                        sub_glossary,
                        style,
                        characters=characters,
                        speakers=sub_speakers,
                        statuses=sub_statuses,
                    )
                )
        return result

    def _split_pieces_by_budget(
        self,
        group: tuple,
        mode: str,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        characters: list[dict] | None,
        budget_tokens: int | None,
    ) -> list[tuple]:
        """把一个子批按单请求总帐折半，并按最终批源文取术语命中子集。

        ``budget_tokens is None``（ledger 未配置）→ 原样返回单一子批且术语不裁剪，
        维持 LEGACY 行为字节等价。估算与实送共用 ``build_messages``，禁第二份渲染。
        单段仍超预算 → ``split_batch_by_budget`` 的 ``ValueError`` fail-loud。
        """
        sub_targets, sub_sources, sub_speakers, sub_statuses = group
        total = len(sub_targets)

        def slice_of(indexes: list[int]) -> tuple:
            """按索引切片四并列数组（sources/speakers/statuses 允许 None）。"""
            srcs = [sub_sources[i] for i in indexes] if sub_sources is not None else None
            sps = [sub_speakers[i] for i in indexes] if sub_speakers is not None else None
            sts = [sub_statuses[i] for i in indexes] if sub_statuses is not None else None
            return srcs, sps, sts

        def piece_terms(indexes: list[int]) -> list[GlossaryTerm] | None:
            """最终批术语命中子集（SSOT terms_in）；LEGACY 原样返回候选池。"""
            if budget_tokens is None or glossary_terms is None:
                return glossary_terms
            srcs, _sps, _sts = slice_of(indexes)
            text = "\n".join(srcs if srcs is not None else [sub_targets[i] for i in indexes])
            return GlossaryStore.terms_in(list(glossary_terms), text)

        def render(indexes: list[int]) -> tuple[str, str]:
            """渲染批级润色请求（估算侧与实送同源）。"""
            srcs, sps, sts = slice_of(indexes)
            messages = self.build_messages(
                mode,
                [sub_targets[i] for i in indexes],
                srcs,
                piece_terms(indexes),
                style,
                None,
                characters=characters,
                speakers=sps,
                statuses=sts,
            )
            return messages[0]["content"], messages[1]["content"]

        indexes = list(range(total))
        batches = (
            [indexes]
            if budget_tokens is None
            else split_batch_by_budget(indexes, render, budget_tokens, item_label="潤色批")
        )
        pieces: list[tuple] = []
        for batch_indexes in batches:
            srcs, sps, sts = slice_of(batch_indexes)
            pieces.append(
                (
                    [sub_targets[i] for i in batch_indexes],
                    srcs,
                    piece_terms(batch_indexes),
                    sps,
                    sts,
                )
            )
        return pieces

    def _pack_by_budget(
        self,
        targets: list[str],
        sources: list[str] | None,
        budget: int,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[tuple[list[str], list[str] | None, list[str | None] | None, list[str | None] | None]]:
        """按源文字符预算把 targets（及对应 sources / speakers / statuses）保序打包成若干连续子批。

        预算口径优先用 source（原文）；sources 为 None 时退化用 targets 字符数。
        单段超预算仍独立成批（不能拆段），与 orchestrator._pack_contiguous 语义一致。
        speakers/statuses 与 targets 等长时按同一切口切片，否则子批取 None（回退旧行为）。
        """
        chunks: list[
            tuple[list[str], list[str] | None, list[str | None] | None, list[str | None] | None]
        ] = []
        cur_t: list[str] = []
        cur_s: list[str] = []
        cur_sp: list[str | None] = []
        cur_st: list[str | None] = []
        has_sp = speakers is not None and len(speakers) == len(targets)
        has_st = statuses is not None and len(statuses) == len(targets)
        size = 0
        for i, target in enumerate(targets):
            length = len(sources[i]) if sources is not None else len(target)
            if cur_t and size + length > budget:
                chunks.append(
                    (
                        cur_t,
                        cur_s if sources is not None else None,
                        cur_sp if has_sp else None,
                        cur_st if has_st else None,
                    )
                )
                cur_t, cur_s, cur_sp, cur_st = [], [], [], []
                size = 0
            cur_t.append(target)
            if sources is not None:
                cur_s.append(sources[i])
            if has_sp:
                assert speakers is not None
                cur_sp.append(speakers[i])
            if has_st:
                assert statuses is not None
                cur_st.append(statuses[i])
            size += length
        if cur_t:
            chunks.append(
                (
                    cur_t,
                    cur_s if sources is not None else None,
                    cur_sp if has_sp else None,
                    cur_st if has_st else None,
                )
            )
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

    def _halve_retry(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        depth: int,
        empty_splits: int,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[str]:
        """对半拆两份各重投一次（缩短思考长度）；调用方须先确认批 >1 且未砍过。"""
        mid = len(targets) // 2
        left = self._adaptive(
            mode,
            targets[:mid],
            sources[:mid] if sources is not None else None,
            glossary_terms,
            style,
            depth=depth,
            empty_splits=empty_splits + 1,
            characters=characters,
            speakers=speakers[:mid] if speakers is not None else None,
            statuses=statuses[:mid] if statuses is not None else None,
        )
        right = self._adaptive(
            mode,
            targets[mid:],
            sources[mid:] if sources is not None else None,
            glossary_terms,
            style,
            depth=depth,
            empty_splits=empty_splits + 1,
            characters=characters,
            speakers=speakers[mid:] if speakers is not None else None,
            statuses=statuses[mid:] if statuses is not None else None,
        )
        return left + right

    def _adaptive(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        depth: int = 0,
        corrective: PolisherError | None = None,
        empty_splits: int = 0,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[str]:
        """对单个子批执行润色；可自愈的结构化错误走整批纠偏重投（不缩小上下文）。

        恢复分级（见模块 docstring）：
          - malformed_json / polished_mismatch / empty_polished_item：先整批纠偏
            重投（廉价，常自愈 off-by-one / 段合并位移），最多 MAX_RECOVERY_ROUNDS
            轮（depth 逐轮 +1）；仍失败才上抛。
          - invalid_polished_item：i/text 型别错误属协议违例，重投改不了值，直接
            上抛以维持等长契约（不静默原样返回）。
          - empty_content（EmptyContentError）：thinking 模型烧尽预算、正文为空。
            原输入重投已证无效且昂贵，故不纠偏；批 >1 段且未砍过 → 对半拆两份
            各重投一次（缩短思考长度，唯一有依據的干預）；单段或已砍过 → 上抛。
          - fractional_polished_index / duplicate_polished_item（PolisherError）：段复制
            漂移（伪造真分数索引 / 相邻重复段），不纠偏重投；批 >1 段且未砍过 → 对半
            拆两份各重投一次（与 empty_content 共用 empty_splits 上限）；单段或已砍过 → 上抛。
        单段批无法再纠偏（无上下文可借），任何结构化错误直接上抛。
        """
        try:
            return self._rewrite_once(
                mode,
                targets,
                sources,
                glossary_terms,
                style,
                corrective=corrective,
                characters=characters,
                speakers=speakers,
                statuses=statuses,
            )
        except EmptyContentError:
            # thinking 模型烧尽预算、正文为空：不纠偏重投（原输入重投已证无效且
            # 昂贵），批 >1 段且未砍过 → 对半拆两份各重投一次；单段或已砍过 → 上抛。
            if len(targets) <= 1 or empty_splits >= 1:
                raise
            return self._halve_retry(
                mode,
                targets,
                sources,
                glossary_terms,
                style,
                depth,
                empty_splits,
                characters=characters,
                speakers=speakers,
                statuses=statuses,
            )
        except PolisherError as error:
            # 元素真值错误（型别违例）：重投改不了值，硬抛（维持非静默契约）
            if error.reason == "invalid_polished_item":
                raise
            # 段复制漂移（伪造分数索引 / 相邻重复段）：不纠偏重投（原输入重投已证
            # 无效），批 >1 段且未砍过 → 对半拆两份各重投一次；单段或已砍过 → 上抛。
            # 与 empty_content 共用 empty_splits 上限（每子批最多砍半一次）。
            if error.reason in ("fractional_polished_index", "duplicate_polished_item"):
                if len(targets) <= 1 or empty_splits >= 1:
                    raise
                return self._halve_retry(
                    mode,
                    targets,
                    sources,
                    glossary_terms,
                    style,
                    depth,
                    empty_splits,
                    characters=characters,
                    speakers=speakers,
                    statuses=statuses,
                )
            # 已到单段仍不符契约 → 真正的模型失败，无法再纠偏，上抛
            if len(targets) <= 1:
                raise
            # 整批纠偏重投（廉价优先）：把失败原因与实际返回内容回灌，常能自愈；
            # 递归传 depth+1，使 MAX_RECOVERY_ROUNDS 真正生效（每节点初投+最多
            # 2 次纠偏 = 3 次呼叫）。仍失败则落到下方硬抛。
            if depth < MAX_RECOVERY_ROUNDS:
                try:
                    recovered = self._adaptive(
                        mode,
                        targets,
                        sources,
                        glossary_terms,
                        style,
                        depth=depth + 1,
                        corrective=error,
                        characters=characters,
                        speakers=speakers,
                        statuses=statuses,
                    )
                except PolisherError:
                    pass  # 仍失败 → 下方硬抛
                else:
                    self.client._emit_event(
                        "polish_recovered",
                        reason=error.reason,
                        via="corrective_retry",
                        count=len(targets),
                    )
                    return recovered
            raise

    def build_messages(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        corrective: PolisherError | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[dict[str, Any]]:
        """渲染一次润色请求的 messages（估算与实送共用同一份，禁第二份渲染逻辑）。

        Option A 总帐口径（2026-10-25 review-budget-glossary-bloat）：调用方需在送出前
        按 ``estimate_messages_tokens`` 预算折半，故 prompt 组装只此一处，避免估算侧
        另写渲染造成漂移。
        """
        n = len(targets)
        # 模板命名：polish → polisher_system/user；expand/drill → polisher_<mode>_system/user
        if mode == "polish":
            system_name, user_name = "polisher_system", "polisher_user"
        else:
            system_name = f"polisher_{mode}_system"
            user_name = f"polisher_{mode}_user"
        system = prompts.render(
            system_name,
            src=self.src,
            tgt=self.tgt,
            emotion_gain_clause=prompts.emotion_gain_clause(self.config.emotion_gain),
        )
        system = self._with_regional_system(system)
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
            pragmatics_lock=prompts.render_pragmatics_lock(characters, speakers, statuses),
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _rewrite_once(
        self,
        mode: str,
        targets: list[str],
        sources: list[str] | None,
        glossary_terms: list[GlossaryTerm] | None,
        style: str,
        corrective: PolisherError | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[str]:
        """对单个子批执行一次润色并校验带索引对象契约，返回按 i 升序的译文列表。

        corrective 非 None 时表示这是一次「纠偏重投」：把上一次的失败原因与应
        返回形状明确回灌给模型，常能自愈 off-by-one / 段合并位移。
        """
        messages = self.build_messages(
            mode,
            targets,
            sources,
            glossary_terms,
            style,
            corrective,
            characters=characters,
            speakers=speakers,
            statuses=statuses,
        )
        # 结构错误日志需要原始 prompt 与批大小；直接取实送 messages，避免再渲染一次。
        n = len(targets)
        system = messages[0]["content"]
        user = messages[1]["content"]
        try:
            text = self.client.complete(
                messages,
                tier="strong",
                json_mode=True,
                stage=type(self).__name__,
            )
        except EmptyContentError:
            # 正文为空（thinking 烧尽预算）：落盘供排查，再上抛由 _adaptive 决定砍半/上抛。
            self._log_structural_error("empty_content", n, raw="", system=system, user=user)
            raise
        try:
            data = parse_json_loose(text)
        except JsonParseError:
            self._log_structural_error("malformed_json", n, raw=text, system=system, user=user)
            raise PolisherError("malformed_json", raw=text) from None
        items = data.get("polished") if isinstance(data, dict) else data
        # 带索引对象契约：polished 必须是对象数组，每项含整数 i 与字符串 text。
        # 不做 str() 强转——null/0 等非法元素直接报错，防止把正文写坏。
        if not isinstance(items, list):
            self._log_structural_error(
                "polished_mismatch", n, got=items, raw=text, system=system, user=user
            )
            raise PolisherError(
                "polished_mismatch", detail="polished 非 list", got=items, raw=text
            )
        parsed: list[tuple[int, str]] = []
        seen: list[int] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError(
                    "invalid_polished_item", detail=f"第 {idx} 项非对象", got=items, raw=text
                )
            if "i" not in item:
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError(
                    "invalid_polished_item", detail=f"第 {idx} 项缺 i", got=items, raw=text
                )
            i = item["i"]
            # 整數浮點寬容：JSON 數字無 int/float 語義區分，10.0 無損轉 int 接受
            if isinstance(i, float) and i.is_integer():
                i = int(i)
            # bool 是 int 子类，须显式排除，避免 True/False 被当索引
            if not isinstance(i, int) or isinstance(i, bool):
                # 真分數索引（如 10.5）屬段複製漂移，可砍半恢復，不硬拋
                if isinstance(i, float):
                    self._log_structural_error(
                        "fractional_polished_index", n, got=items, raw=text, index=idx,
                        system=system, user=user,
                    )
                    raise PolisherError(
                        "fractional_polished_index",
                        detail=f"第 {idx} 项 i 非整数（真分数）：{i!r}",
                        got=items, raw=text,
                    )
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError(
                    "invalid_polished_item",
                    detail=f"第 {idx} 项 i 非整数：{i!r}",
                    got=items, raw=text,
                )
            if "text" not in item:
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError(
                    "invalid_polished_item", detail=f"第 {idx} 项(i={i})缺 text",
                    got=items, raw=text,
                )
            text_val = item["text"]
            if not isinstance(text_val, str):
                self._log_structural_error(
                    "invalid_polished_item", n, got=items, raw=text, index=idx,
                    system=system, user=user,
                )
                raise PolisherError(
                    "invalid_polished_item",
                    detail=f"第 {idx} 项(i={i}) text 非字符串",
                    got=items, raw=text,
                )
            if not text_val.strip():
                self._log_structural_error(
                    "empty_polished_item", n, got=items, raw=text, index=i,
                    system=system, user=user,
                )
                raise PolisherError(
                    "empty_polished_item", detail=f"第 {i} 段 text 空白", got=items, raw=text
                )
            if i in seen:
                self._log_structural_error(
                    "polished_mismatch", n, got=items, raw=text, index=i,
                    system=system, user=user,
                )
                raise PolisherError(
                    "polished_mismatch", detail=f"重复索引 {i}", got=items, raw=text
                )
            seen.append(i)
            parsed.append((i, text_val))
        # 索引集合必须恰为 {0..n-1}：重复已在循环中拦截，此处拒绝缺失和越界索引。
        expected = set(range(n))
        actual = set(seen)
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        if missing or unexpected:
            self._log_structural_error(
                "polished_mismatch", n, got=items, raw=text, system=system, user=user
            )
            detail_parts = []
            if missing:
                detail_parts.append(f"缺索引 {missing}")
            if unexpected:
                detail_parts.append(f"越界索引 {unexpected}")
            raise PolisherError(
                "polished_mismatch", detail="；".join(detail_parts), got=items, raw=text
            )
        # 通过：按 i 升序排序返回 text 列表（乱序自动重排，不需重投）
        parsed.sort(key=lambda kv: kv[0])
        # 相鄰重複段偵測（嚴格定義）：按 i 升序後，相鄰兩項 text 去空白後相同，
        # 且對應輸入原文不同（sources[k] != sources[k-1]）→ 段複製漂移，砍半恢復。
        # 原文相同（小說合法重複）/ 不相鄰重複 / sources 缺失 → 不觸發。
        if sources is not None:
            for k in range(1, len(parsed)):
                if (
                    parsed[k][1].strip() == parsed[k - 1][1].strip()
                    and sources[k] != sources[k - 1]
                ):
                    self._log_structural_error(
                        "duplicate_polished_item", n, got=items, raw=text, index=k,
                        system=system, user=user,
                    )
                    raise PolisherError(
                        "duplicate_polished_item",
                        detail=f"相邻段 {k - 1} 与 {k} 文本相同但原文不同",
                        got=items, raw=text,
                    )
        return [t for _, t in parsed]


__all__ = ["POLISH_MODES", "Polisher", "PolisherError"]

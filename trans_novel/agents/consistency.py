"""跨章一致性 QA（廉价档）。

汇总术语表 + 各章译文摘要，让模型扫描术语译法漂移、代词性别不一致、语气文体漂移。
摘要只取每章首尾若干段并截断，控制 token。
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..glossary.store import GlossaryStore
from ..llm.budget import CLAMP_FLOOR, estimate_prompt_tokens, input_budget_for
from ..storage import STATUS_DONE, RunStore
from . import prompts
from .base import Agent


class ConsistencyChecker(Agent):
    @staticmethod
    def _chapter_label(title: str, index: int) -> str:
        """返回适合报告展示的章节名，无标题时按序号生成。"""
        title = (title or "").strip()
        return title or f"章节 {index + 1}"

    def _chapter_blocks(
        self, store: RunStore, max_chars_each: int = 600
    ) -> list[tuple[int, str, str]]:
        """提取已完成章节的首尾译文，产出 ``(章号, 章节标签, 摘要片段)`` 三元组。

        单一块来源（SSOT）：分块检测面与 re-entry 摘要都从这里取；600 字上限/章
        不变；空摘要章跳过（旧 `_chapter_digests` 会保留空标签块，此处收紧）。
        """
        m = store.load_manifest()
        blocks: list[tuple[int, str, str]] = []
        for c in m["chapters"]:
            if c["status"] != STATUS_DONE:
                continue
            ch = store.load_chapter(c["index"])
            targets = [s.target or "" for s in ch.text_segments]
            head = targets[:3]
            tail = targets[-2:] if len(targets) > 3 else []
            snippet = "……".join([t for t in head + tail if t])[:max_chars_each]
            if not snippet:
                continue
            ci = int(c["index"])
            blocks.append(
                (ci, self._chapter_label(str(c.get("title", "")), ci), snippet)
            )
        return blocks

    def _chapter_digest_blocks(
        self, store: RunStore, max_chars_each: int = 600
    ) -> list[tuple[str, str]]:
        """结构化摘要块列表（R1 分块检测面）：``(章节标签, 摘要片段)``。

        保留二元形状给分块渲染层；来源是 ``_chapter_blocks``（同一 SSOT）。
        """
        return [
            (label, snippet)
            for _ci, label, snippet in self._chapter_blocks(store, max_chars_each)
        ]

    @staticmethod
    def qa_block_digest(label: str, snippet: str) -> str:
        """章級 QA 輸入摘要：唯一影響該章檢出面的兩項（標籤 + 摘要片段）。"""
        return hashlib.md5(
            f"{label}\x00{snippet}".encode("utf-8")
        ).hexdigest()

    def chapter_qa_digests(self, store: RunStore) -> dict[int, str]:
        """章號 → 章級 QA 輸入摘要；re-entry 閘以它比對 ``meta["qa_digest"]``。"""
        return {
            ci: self.qa_block_digest(label, snippet)
            for ci, label, snippet in self._chapter_blocks(store)
        }

    def _render_chunk_request(
        self, system: str, chunk: list[tuple[str, str]], subset_text: str
    ) -> tuple[str, str]:
        """渲染一个摘要块的 system/user prompt（子集与摘要按块重算）。"""
        user = (
            "【专有名词对照表】\n"
            + subset_text
            + "\n\n【各章译文摘要】\n"
            + "\n\n".join(f"[{label}]\n{snippet}" for label, snippet in chunk)
            + '\n请输出 JSON：{"issues":[...]}。'
        )
        return system, user

    def _split_chunks(
        self,
        blocks: list[tuple[str, str]],
        render_chunk: Any,
        budget_tokens: int,
    ) -> list[list[tuple[str, str]]]:
        """摘要块按章序连续成块、相邻块 1 章重叠（R1 检测面）。

        单块仍超预算 → fail-loud ValueError（配置/数据错误，不静默截断）。
        """
        chunks: list[list[tuple[str, str]]] = []
        current: list[tuple[str, str]] = []
        for block in blocks:
            tentative = current + [block]
            if current and self._chunk_over_budget(render_chunk, tentative, budget_tokens):
                chunks.append(current)
                current = []
                tentative = [block]
                # 重叠：尽量带上前块末章（跨块边界章对在相邻块同框可见）
                previous = chunks[-1][-1]
                if not self._chunk_over_budget(
                    render_chunk, [previous, block], budget_tokens
                ):
                    current = [previous]
                    tentative = [previous, block]
            if self._chunk_over_budget(render_chunk, tentative, budget_tokens):
                label, _snippet = block
                system, user = render_chunk([block])
                raise ValueError(
                    "单章摘要块仍超预算："
                    f"章节={label}，chars={len(system) + len(user)}，"
                    f"budget_tokens={budget_tokens}"
                )
            current = tentative
        if current:
            chunks.append(current)
        return chunks

    @staticmethod
    def _chunk_over_budget(
        render_chunk: Any, chunk: list[tuple[str, str]], budget_tokens: int
    ) -> bool:
        """试算块渲染 est 是否超预算（子集随块重算，与真实请求同口径）。"""
        system, user = render_chunk(chunk)
        return estimate_prompt_tokens(system, user) > budget_tokens

    def system_digest(self) -> str:
        """系統提示摘要：prompt 模板變更須使 QA re-entry 失效（與章摘要合構成輸入）。"""
        system = prompts.render("consistency_system", src=self.src, tgt=self.tgt)
        return hashlib.sha256(system.encode("utf-8")).hexdigest()

    def check(self, store: RunStore, glossary: GlossaryStore) -> list[dict[str, Any]]:
        """结合术语表和各章摘要扫描跨章一致性问题。"""
        blocks = self._chapter_digest_blocks(store)
        if not blocks:
            return []
        ledger = self.config.llm.max_tokens
        if ledger is None:
            # LEGACY（ledger 未配置）：单请求旧行为逐字节不变。
            return self._check_single(store, glossary, blocks)
        terms = glossary.all_terms()
        try:
            budget_tokens = input_budget_for(ledger, CLAMP_FLOOR)
        except ValueError:
            self._emit_event(
                "consistency_budget_invalid", ledger=ledger, output_need=CLAMP_FLOOR
            )
            raise
        system = prompts.render("consistency_system", src=self.src, tgt=self.tgt)

        def render_chunk(chunk: list[tuple[str, str]]) -> tuple[str, str]:
            subset = GlossaryStore.terms_in(
                terms, "\n".join(snippet for _, snippet in chunk)
            )
            return self._render_chunk_request(
                system, chunk, prompts.render_glossary(subset)
            )

        try:
            chunks = self._split_chunks(blocks, render_chunk, budget_tokens)
        except ValueError:
            self._emit_event("consistency_scan_failed", reason="single_block_over_budget")
            raise
        if len(chunks) > 1:
            self._emit_event(
                "consistency_scan_split",
                before=1,
                after=len(chunks),
                blocks=len(blocks),
            )
        issues: list[dict[str, Any]] = []
        failures: list[Exception] = []
        for index, chunk in enumerate(chunks):
            chunk_system, chunk_user = render_chunk(chunk)
            self._emit_event(
                "consistency_scan_chunk",
                chunk_index=index,
                chapters=[label for label, _ in chunk],
                est_tokens=estimate_prompt_tokens(chunk_system, chunk_user),
            )
            try:
                # 无 default → 异常照常抛出（fail-loud 由本层统一收敛）
                data = self._ask_json(chunk_system, chunk_user, tier="cheap", key="issues")
            except Exception as error:  # noqa: BLE001 - 块级失败记事件后继续，最终统一 raise
                self._emit_event(
                    "consistency_scan_chunk_failed", chunk_index=index, error=repr(error)
                )
                failures.append(error)
                continue
            issues.extend(self.dict_items(data))
        if failures:
            raise failures[0]
        return self._dedup_issues(issues)

    @staticmethod
    def _dedup_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """重叠块边界章重复检出合并（key=(where,type,detail) 精确三元组，保序首胜）。

        非 dict 条目无法定 key，原样保留。措辞不同的近似重复不合并（诚实残留）。
        """
        seen: set[tuple[Any, Any, Any]] = set()
        merged: list[dict[str, Any]] = []
        for issue in issues:
            if not isinstance(issue, dict):
                merged.append(issue)
                continue
            key = (issue.get("where"), issue.get("type"), issue.get("detail"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(issue)
        return merged

    def _check_single(
        self,
        store: RunStore,
        glossary: GlossaryStore,
        blocks: list[tuple[str, str]],
    ) -> list[dict[str, Any]]:
        """LEGACY 单请求路径（ledger 未配置）。

        唯一偏差：全空摘要直接返回 []（旧 `_chapter_digests` 会保留空标签块
        并发一次空请求；此处跳过，无调用方依赖该形状）。
        """
        digests = "\n\n".join(f"[{label}]\n{snippet}" for label, snippet in blocks)
        system = prompts.render("consistency_system", src=self.src, tgt=self.tgt)
        user = (
            "【专有名词对照表】\n"
            + prompts.render_glossary(glossary.terms_active())
            + "\n\n【各章译文摘要】\n"
            + digests
            + '\n\n请输出 JSON：{"issues":[...]}。'
        )
        return self.dict_items(self._ask_json(system, user, tier="cheap", key="issues", default=[]))

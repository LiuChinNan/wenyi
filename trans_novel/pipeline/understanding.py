"""全书理解服务（v0.4 style layer）：逐章证据 map + 书级 scope reduce + 终局归并。

自 Orchestrator 迁入（merge-v04-commands B3）的方法群：

  * ``build``（原 ``_build_understanding``）：逐章证据（digest + chapter_analysis）
    存入 chapter.meta，终局归并出全书 rich 角色圣经/术语/风格投票存入 analysis，
    并生成全书概览（注入各章翻译 prompt）；
  * digest 驱动的归并核心：``_reconcile_bible`` / ``_finalize_bible`` /
    ``_finalize_style`` / ``_reduce_terms_v2`` / ``_build_canonical_maps`` 等；
  * ``purge_meta_evidence``：元文本章存量 purge（独立维护入口）；
  * ``_translate_titles``：标题/目录翻译（风格 + 相邻章梗概注入，独立维护入口）。

经 ``PreparationService.understanding_fn`` 缝默认接入 prepare 流程；Agent 一律
经 ``self._runtime`` 取用（PipelineRuntime 唯一持有，不新建）。
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..agents.analyzer import _STYLE_KEYS, _is_unknown_value, _source_matches
from ..agents.char_index import select_chapter_characters
from ..errors import error_record
from ..glossary.store import (
    GlossaryStore,
    GlossaryTerm,
    is_speech_mark,
    source_matches_text,
)
from ..ingest.models import Chapter
from . import character_identity
from .runstore import RunStore

if TYPE_CHECKING:
    from .runtime import PipelineRuntime

ProgressFn = Callable[[int, int, str], None]


@dataclass
class UnderstandingRunOptions:
    """build() 運行選項（P0-1 修訂：translate/prepare 路徑不顯式傳 False）。

    - ``chapter_indices``：限定 recovery epoch 範圍（understand 命令用）；None = 全書。
    - ``retry_empty_confirmed``：是否重試已標記 ``empty_confirmed`` 的章。
    - ``run_extract``：是否執行逐章證據提取（digest + chapter_analysis）。
    - ``run_dialog``：是否執行對話預填（說話人歸屬）。
    - ``run_reduce``：是否執行終局歸併（canonical + bible + glossary + synopsis）。
    """

    chapter_indices: list[int] | None = None
    retry_empty_confirmed: bool = False
    run_extract: bool = True
    run_dialog: bool = True
    run_reduce: bool = True


def _classify_chapter_analysis(outcome: dict[str, Any]) -> str:
    """純函數：依 outcome 判定分析結果狀態。

    輸入：``failure_kind`` + ``submitted_claim_count`` + ``accepted_claim_count`` +
    ``meaningful_style_count`` + ``style_note``。

    判定規則（design.md §2.4 P1 修訂 + P0-4）：
    - ``failure_kind`` 非空（含 ``all_claims_rejected``）→ ``failed``
    - 風格鍵有實值 或 style_note 有值 → ``valid``（角色/術語可空）
    - 可解析 + 准入後全空（submitted==0）→ ``suspect_empty``
    - submitted>0 且 accepted==0 → ``failure_kind="all_claims_rejected"`` → ``failed``
    """
    failure_kind = outcome.get("failure_kind")
    if failure_kind:
        return "failed"
    scope = outcome.get("scope") or {}
    # 風格鍵有實值
    meaningful_style_count = sum(1 for k in _STYLE_KEYS if (scope.get(k) or "").strip())
    style_note = (scope.get("style_note") or "").strip()
    accepted_claim_count = len(scope.get("characters", [])) + len(scope.get("terms", []))
    if meaningful_style_count > 0 or style_note:
        return "valid"
    if accepted_claim_count == 0 and meaningful_style_count == 0:
        return "suspect_empty"
    return "valid"


def action_fingerprint(
    input_text: str,
    messages: list[dict],
    profile: dict[str, Any] | None = None,
) -> str:
    """单一 action fingerprint = MD5(输入文字 + 静态 rendered prompt + LLM profile)。

    取代旧双轨 SHA-256（``_source_window_fingerprint`` + ``_analyzer_profile_fingerprint``）。
    ``input_text`` = 实际送入的章原文窗口；``messages`` = 静态 rendered prompt
    （system + user，动态 book_brief/known_context 置空排除，避免 cascade 失效）；
    ``profile`` = 实际 Analyzer 请求 profile（provider / base_url / tier model /
    tier options / tier+global sampling 七键 / max_tokens / src / tgt）。
    MD5 只当 cache/recompute gate（非加密），碰撞可接受。
    """
    parts = [input_text]
    if messages:
        parts.append(json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if profile:
        parts.append(json.dumps(profile, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    canonical = "\n".join(parts)
    return hashlib.md5(canonical.encode("utf-8")).hexdigest()


def _analyzer_profile(runtime: "PipelineRuntime") -> dict[str, Any]:
    """构建 analyzer 请求 profile（P0-2：指纹须含 LLM profile 维度）。

    含 provider / base_url / tier model / tier options（thinking/reasoning_effort）/
    tier+global sampling 七键 / max_tokens / src / tgt。动态 book_brief/known_context
    明确排除（避免 cascade 失效）。
    """
    cfg = runtime.config
    llm = cfg.llm
    tier_cfg = llm.tiers.get("cheap")
    profile: dict[str, Any] = {
        "provider": llm.provider,
        "base_url": llm.base_url,
        "tier_model": tier_cfg.model if tier_cfg else None,
        "tier_options": dict(tier_cfg.options) if tier_cfg else {},
        "tier_sampling": tier_cfg.sampling.model_dump() if tier_cfg and tier_cfg.sampling else {},
        "global_sampling": llm.sampling.model_dump() if llm.sampling else {},
        "max_tokens": llm.max_tokens,
        "src": cfg.source_lang,
        "tgt": cfg.target_lang,
    }
    return profile


def _fingerprint_messages(analyzer, source_text: str, window: int) -> list[dict]:
    """構建指紋用的 rendered prompt messages（非靜態模板標識）。

    - system prompt **完整渲染**（含 prompt 模板實際內容 + src/tgt 語言 +
      NER 內聯規則），使 prompt 版本變更 → 指紋變 → 舊分析失效。
    - user prompt 渲染時將 ``book_brief`` / ``known_context`` 置空——
      依 design.md §2.2 P1 修訂：動態上下文明定不因 context 變更重跑
      （避免 cascade 失效），但 ``source`` 欄位保留實際窗口文字。
    - ``window`` 必須與實際送入 LLM 的窗口一致（retry 章 4000，非 retry 8000）。
    """
    from ..agents import prompts as _prompts

    system = _prompts.render(
        "analyzer_chapter_system", src=analyzer.src, tgt=analyzer.tgt
    )
    if "<X-NER" in source_text:
        system += "\n" + _prompts.INLINE_ANNOTATION_RULE
    user = _prompts.render(
        "analyzer_chapter_user",
        src=analyzer.src,
        tgt=analyzer.tgt,
        book_brief="",
        known_context="",
        source=source_text[:window],
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

class UnderstandingService:
    """全书理解（style layer）领域服务：逐章证据 → 圣经/术语/风格归并 → 全书概览。"""

    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime
        # M1a（2026-10-22 llm-redundancy-fix）：輪級單飛閘——同輪 in-flight
        # 同輸入 canonicalize → 後來者複用首次提案（不二次送 LLM；失敗/逾時重入）。
        self._canonicalize_inflight: dict[str, dict] = {}
        self._canonicalize_inflight_lock = threading.Lock()

    @staticmethod
    def _canonicalize_fingerprint(
        sampling_chars: dict,
        sampling_terms: dict,
        char_sources: list[str],
        term_sources: list[str],
        aliases: dict,
        existing: dict | None,
        book_brief: str,
        drop_speech_marks: bool,
    ) -> str:
        """canonicalize 全量輸入指紋（MD5，同輪同輸入 → 同 key，確定性）。"""
        payload = json.dumps(
            {
                "sampling_chars": sampling_chars,
                "sampling_terms": sampling_terms,
                "char_sources": char_sources,
                "term_sources": term_sources,
                "aliases": aliases,
                "existing": existing,
                "book_brief": book_brief,
                "drop_speech_marks": drop_speech_marks,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.md5(payload.encode("utf-8")).hexdigest()

    def _canonicalize_single_flight(
        self,
        sampling_chars: dict,
        sampling_terms: dict,
        char_sources: list[str],
        term_sources: list[str],
        aliases: dict,
        *,
        existing: dict | None = None,
        book_brief: str = "",
        drop_speech_marks: bool = False,
    ) -> dict | None:
        """M1a 輪級單飛閘：同輪 in-flight 同輸入的 canonicalize → 後來者複用首次提案。

        - 先手：登記 in-flight Event → 執行 `analyzer.canonicalize_sources` → 記錄
          結果 → 釋放 Event（失敗也 set，後到者見結果為 None 即重入自行重打，
          不連坐）。
        - 後到者：等待 Event → 完成且結果非空 → 直接複用首次提案（零額外 LLM）。
        - 等待逾時或首次失敗（結果 None）→ 本呼叫者接管：移除 in-flight 記錄、
          set 喚醒其他等待者、自行重入 `analyzer.canonicalize_sources`（loop 重入，
          不遞迴；先手 finally 會 pop key，保證終止）。
        - 與 client 層 in-flight coalescing 同語意：錯誤回應不被複用（only-success）。
        """
        key = self._canonicalize_fingerprint(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            aliases,
            existing,
            book_brief,
            drop_speech_marks,
        )
        # check-and-act 原子化（TOCTOU）：兩線程同時通過 None 檢查時，只允許
        # 一個成為先手、另一個改走等待路徑——否則各自打 provider，恰是要擋的重複。
        with self._canonicalize_inflight_lock:
            holder = self._canonicalize_inflight.get(key)
            if holder is None:
                holder = {"event": threading.Event(), "result": [None]}
                self._canonicalize_inflight[key] = holder
                first_mover = True
            else:
                first_mover = False
        if first_mover:
            try:
                result = self._runtime.analyzer.canonicalize_sources(
                    sampling_chars,
                    sampling_terms,
                    char_sources,
                    term_sources,
                    aliases,
                    existing=existing,
                    book_brief=book_brief,
                    drop_speech_marks=drop_speech_marks,
                )
                holder["result"][0] = result
                return result
            finally:
                with self._canonicalize_inflight_lock:
                    self._canonicalize_inflight.pop(key, None)
                holder["event"].set()
        # 同 key 已有 in-flight 呼叫 → 等待其完成。
        completed = holder["event"].wait(timeout=self._canonicalize_wait_timeout())
        if completed and holder["result"][0] is not None:
            return holder["result"][0]
        # 逾時或首次失敗（結果 None）→ 本呼叫者接管：移除 in-flight 記錄、
        # 喚醒其他等待者，自行重入 LLM 呼叫（不連坐，重試語意照舊）。
        # identity guard：兩個逾時等待者併發接管時只移除自己持有的 holder。
        with self._canonicalize_inflight_lock:
            if self._canonicalize_inflight.get(key) is holder:
                self._canonicalize_inflight.pop(key, None)
        holder["event"].set()
        return self._runtime.analyzer.canonicalize_sources(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            aliases,
            existing=existing,
            book_brief=book_brief,
            drop_speech_marks=drop_speech_marks,
        )

    def _canonicalize_wait_timeout(self) -> float:
        """輪級單飛閘等待超時：provider HTTP 超時 + 30s slack（同 client 層 M1a）。"""
        client = self._runtime.client
        base = client.provider_timeout if client.provider_timeout else 600
        return base + 30

    # ── 全书理解预扫（逐章证据 map + 书级 scope reduce + 全书概览）─────────────

    def build(
        self,
        store: RunStore,
        progress: ProgressFn | None = None,
        options: UnderstandingRunOptions | None = None,
    ) -> str:
        """翻译前预扫源文：逐章证据（digest + chapter_analysis）存入 chapter.meta，
        终局归并出全书 rich 角色圣经/术语存入 analysis。

        幂等、可续跑：已有证据的章跳过（不重复消费 LLM）；终局归并由 digest 驱动，
        证据不变 → 不重跑 LLM merge、analysis.json 逐位元不变。返回全书概览
        （注入各章翻译 prompt）。关闭 book_understanding 时直接返回空串。

        ``options`` 控制 recovery 范围（``chapter_indices``）与 ``retry_empty_confirmed``。
        ``translate``/``prepare`` 路徑不顯式傳 options（保持 byte-identical）。
        """
        if not self._runtime.config.pipeline.book_understanding:
            store.log_event("book_understanding_skipped", reason="disabled")
            return ""
        manifest = store.load_manifest()
        chapters = manifest.get("chapters", [])

        loaded = {
            c.get("index", i): store.load_chapter(c.get("index", i)) for i, c in enumerate(chapters)
        }
        # 逐章 map（wave 并行 + 全回馈 + 逐章暂存 + 状态机 + 指纹 + 有界恢复）
        if options and not options.run_extract:
            store.log_event("extract_skipped")
        else:
            self._map_chapter_evidence(loaded, chapters, store, progress, options)
        # 終局歸併（reduce）先於 dialog：canonicalize 後 dialog 才讀到 canonicalized
        # characters，確保 nlp-fix fix 改 canonical 當次即傳播到對話歸屬
        # （09-12-dialog-filter-reentry，A-01）。
        if options and not options.run_reduce:
            store.log_event("reduce_skipped")
        else:
            # 老书迁移：已有 chapter_analysis 但无暂存文件 → 从 chapter_analysis 建暂存。
            self._migrate_staging_if_needed(store, loaded, chapters)

            analysis = store.load_analysis() or {}
            book_brief = self._runtime.analyzer.style_brief(analysis)
            # 终局归并（digest 驱动）：逐角色 strong LLM merge + terms 纯 Python reduce。
            self._finalize_bible(store, analysis, loaded, chapters, book_brief)

            analysis = store.load_analysis() or {}
            # 以汇总结果重 seed 术语库（FINAL，覆写抽样 PROVISIONAL，不覆写人工/已核准）。
            has_analysis = any(
                isinstance((ch := loaded.get(c.get("index", i))), Chapter)
                and isinstance(ch.meta.get("chapter_analysis"), dict)
                for i, c in enumerate(chapters)
            )
            if has_analysis:
                glossary = GlossaryStore(store.glossary_path)
                try:
                    self._runtime.analyzer.seed_glossary(glossary, analysis, final=True)
                finally:
                    glossary.close()
                # R5 最終同步（F2）：seed 後 canonical 主列齊全，單一 checkpoint
                # 補 aliases ∪（保留被併入行，不覆寫既 target，R6 過濾口癖/敬語）。
                self._sync_glossary_aliases(
                    store,
                    store.load_canonical(),
                    analysis.get("terms"),
                    drop_speech_marks=self._runtime.config.canonical.drop_speech_marks,
                    analysis=analysis,
                )

            # 按 manifest 章序组装（与并发完成顺序无关）
            digests = []
            for i, c in enumerate(chapters):
                ch = loaded.get(c.get("index", i))
                digest = ch.meta.get("source_digest", "") if isinstance(ch, Chapter) else ""
                digests.append(digest or "")

            synopsis = analysis.get("book_synopsis", "")
            if not synopsis and any(d.strip() for d in digests):
                if progress:
                    progress(0, 0, "生成全书概览…")
                synopsis = self._runtime.synopsizer.book_synopsis(
                    digests, self._runtime.analyzer.style_brief(analysis)
                )
                analysis["book_synopsis"] = synopsis
                store.save_analysis(analysis)
                store.log_event("book_synopsis_saved", synopsis=synopsis)
        # 對話預填（02）：存章後對每章 text 段做說話人歸屬，寫入 segment.meta。
        if options and not options.run_dialog:
            store.log_event("dialog_skipped")
        else:
            self._prefill_dialog(loaded, chapters, store)
        return (store.load_analysis() or {}).get("book_synopsis", "")

    def _map_chapter_evidence(
        self,
        loaded: dict,
        chapters: list,
        store: RunStore,
        progress: ProgressFn | None = None,
        options: UnderstandingRunOptions | None = None,
    ) -> None:
        """逐章 map（wave 并行 + 状态机 + 指纹 + 有界恢复）。

        wave 内 LLM 调用进线程池（``ThreadPoolExecutor`` + ``as_completed``）；
        wave 末主线程落盘 + 增量归并（全回馈到 wave 粒度）。
        ``chapter_analysis_concurrency=1`` 时与循序行为 byte-identical。

        状态机（R1）：每章 ``meta["chapter_analysis_status"]`` 记录
        ``valid`` / ``suspect_empty`` / ``empty_confirmed`` / ``failed``；
        指纹（``source_window_fingerprint`` + ``analyzer_profile_fingerprint``）
        变化 → 旧分析失效重投；``empty_confirmed`` 且指纹未变 → 跳过（0 请求）。
        有界恢复：``suspect_empty`` → 换设定重投 1 次（4000 窗口），仍空 →
        ``empty_confirmed``（attempts=2）。每 recovery epoch 最多 2 个 HTTP 请求。
        """
        # 元文本章（<1000 字）不分析、不落 chapter_analysis（design.md 3.2）。
        # 保底：若全书章皆元文本（如测试夹具短章），全跳过会丢失全部证据，
        # 此时退化为不排除（仍按叙事处理）。
        def _all_meta() -> bool:
            if not chapters:
                return False
            for i, c in enumerate(chapters):
                ch = loaded.get(c.get("index", i))
                if ch is None or not self._is_meta_chapter(ch):
                    return False
            return True

        all_meta = _all_meta()
        # options 过滤：understand 路径限定 recovery 范围
        chapter_indices = options.chapter_indices if options else None
        todo: list[tuple[int, str, str, bool]] = []
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            if not all_meta and self._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）
            # options 路径：只处理指定章
            if chapter_indices is not None and ci not in chapter_indices:
                continue
            ca = ch.meta.get("chapter_analysis")
            ca_complete = isinstance(ca, dict) and all(k in ca for k in _STYLE_KEYS)
            has_digest = bool(ch.meta.get("source_digest") or "")
            # F2：6 风格键齐全且 digest 已存在 → 跳过（0 请求，byte-identical）；
            # digest 缺失 → 重新入 todo 并标 digest-only（統掃遷移後：走 analyzer
            # 統掃補 digest，既有 chapter_analysis 不覆写，見 wave 末落盘 F2 分支）。
            if ca_complete and has_digest:
                if options is None:
                    # P0-1：translate/prepare 路径（options is None）：直接跳过。
                    continue
                # P0-2：understand 路径（options 非空）：指纹 + 状态机。
                # 指纹含 LLM profile（provider/base_url/tier/sampling/max_tokens/src/tgt），
                # 切 provider/model/thinking 时指纹变 → 旧分析失效重投。
                src_check = "\n".join(s.eff for s in ch.text_segments)
                # 指紋須與落盤值用同一窗口重構：retry 章（attempts==2）記 4000 窗口，
                # 非 retry 章記 8000 窗口（ora-3 缺口 #2：指紋記實際用的窗口）。
                attempts = ch.meta.get("attempts", 1)
                window = 4000 if attempts == 2 else 8000
                current_fp = action_fingerprint(
                    src_check[:window],
                    _fingerprint_messages(self._runtime.analyzer, src_check, window),
                    _analyzer_profile(self._runtime),
                )
                stored_fp = ch.meta.get("action_fingerprint")
                status = ch.meta.get("chapter_analysis_status")
                if stored_fp == current_fp:
                    if status == "valid":
                        continue  # valid 且指纹未变 → 跳过（幂等）
                    if status == "empty_confirmed" and not options.retry_empty_confirmed:
                        continue  # empty_confirmed 且指纹未变 → 跳过（0 请求）
                # 指纹变 / failed / suspect_empty / empty_confirmed+retry → 重投
            src = "\n".join(s.eff for s in ch.text_segments)
            raw_src = "\n".join(s.source for s in ch.text_segments)
            digest_only = ca_complete and not has_digest
            todo.append((ci, src, raw_src, digest_only))
        if not todo:
            return
        analysis = store.load_analysis() or {}
        book_brief = self._runtime.analyzer.style_brief(analysis)
        store.log_event(
            "book_understanding_chapter_analysis_started",
            chapters=[ci for ci, _, _, _ in todo],
        )
        if progress:
            progress(0, len(todo), "预扫章节证据")

        workers = max(1, self._runtime.config.pipeline.chapter_analysis_concurrency)
        # wave 切分：每 wave 最多 workers 个章；wave 内 LLM 调用进线程池，
        # wave 末主线程落盘 + 增量归并（全回馈到 wave 粒度）。
        for wave_start in range(0, len(todo), workers):
            wave = todo[wave_start : wave_start + workers]
            # wave 起点的 known_context 快照（全回馈：wave 内各章用同一快照）。
            known_context = self._render_accumulated(store)

            # wave 内：LLM 调用进线程池。統掃合併後 digest 與 analyze 合為 1 次
            # analyzer 請求（取代舊 digest(fast) + analyze(cheap) 並行支）。
            # options 路径用 analyze_chapter_once（状态机 + 有界恢复）；
            # translate/prepare 路径用 analyze_chapter（byte-identical）。
            results: dict[int, tuple[str, dict]] = {}
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {}
                for ci, src, raw_src, digest_only in wave:
                    def _run(ci=ci, src=src, raw_src=raw_src, digest_only=digest_only):
                        if digest_only:
                            # 分析已完成，只補 digest：走統掃（analyzer 產 digest+scope），
                            # 統掃 digest 空 → 回退 digest_chapter 單請（stop rule）。
                            if options is not None:
                                outcome = self._runtime.analyzer.analyze_chapter_once(
                                    src,
                                    window=8000,
                                    profile=None,
                                    book_brief=book_brief,
                                    known_context=known_context,
                                    raw_source_text=raw_src,
                                )
                                scope = outcome["scope"]
                                digest = outcome.get("digest", "")
                                if not digest:
                                    digest = self._runtime.synopsizer.digest_chapter(src)
                            else:
                                result = self._runtime.analyzer.analyze_chapter(
                                    src, book_brief, known_context=known_context,
                                    raw_source_text=raw_src,
                                )
                                scope = result["scope"]
                                digest = result["digest"]
                                if not digest:
                                    digest = self._runtime.synopsizer.digest_chapter(src)
                            return digest, scope
                        if options is not None:
                            # 統掃路徑：analyze_chapter_once 一次呼叫產 digest + scope
                            # （取代舊 digest_chapter 並行支）。
                            outcome = self._runtime.analyzer.analyze_chapter_once(
                                src,
                                window=8000,
                                profile=None,
                                book_brief=book_brief,
                                known_context=known_context,
                                raw_source_text=raw_src,
                            )
                            status = _classify_chapter_analysis(outcome)
                            digest = outcome.get("digest", "")
                            # 有界恢复：suspect_empty → 换设定重投 1 次（4000 窗口）
                            if status == "suspect_empty":
                                # 換設定重投：縮短輸入 8000→4000（design §2.3「縮短輸入
                                # 或關 thinking」擇一即滿足；_ask_json 契約暫無 thinking
                                # 透傳，profile 僅承載 tier/max_tokens）。
                                retry_profile = {"tier": "cheap"}
                                outcome2 = self._runtime.analyzer.analyze_chapter_once(
                                    src,
                                    window=4000,
                                    profile=retry_profile,
                                    book_brief=book_brief,
                                    known_context=known_context,
                                    raw_source_text=raw_src,
                                )
                                status2 = _classify_chapter_analysis(outcome2)
                                if status2 == "suspect_empty":
                                    status = "empty_confirmed"
                                    scope = outcome2["scope"]
                                    digest = outcome2.get("digest", "")
                                    attempts = 2
                                elif status2 == "failed":
                                    status = "failed"
                                    scope = outcome2["scope"]
                                    digest = outcome2.get("digest", "")
                                    attempts = 2
                                else:
                                    status = status2
                                    scope = outcome2["scope"]
                                    digest = outcome2.get("digest", "")
                                    attempts = 2
                                # 事件名按最終狀態區分：empty_confirmed / failed / valid
                                _event = (
                                    "analyzer_empty_confirmed" if status == "empty_confirmed"
                                    else "analyzer_retry_failed" if status == "failed"
                                    else "analyzer_recovered"
                                )
                                store.log_event(
                                    _event,
                                    chapter=ci,
                                    status=status,
                                    attempts=attempts,
                                )
                            else:
                                scope = outcome["scope"]
                                attempts = 1
                            # 統掃 digest 空 → 回退 digest_chapter 單請（stop rule）
                            if not digest:
                                digest = self._runtime.synopsizer.digest_chapter(src)
                            # 写状态机 + 单一 action fingerprint（MD5）
                            loaded[ci].meta["chapter_analysis_status"] = status
                            # 指纹记实际用的窗口（retry 用 4000 时记 4000，ora-3 缺口 #2）
                            # 指纹 messages 使用实际渲染的 prompt（含新 _UNIFIED_DIGEST_FIELD 模板）
                            used_window = 4000 if attempts == 2 else 8000
                            fp_input = src[:used_window]
                            loaded[ci].meta["action_fingerprint"] = action_fingerprint(
                                fp_input,
                                _fingerprint_messages(self._runtime.analyzer, src, used_window),
                                _analyzer_profile(self._runtime),
                            )
                            loaded[ci].meta["attempts"] = attempts
                        else:
                            result = self._runtime.analyzer.analyze_chapter(
                                src, book_brief, known_context=known_context,
                                raw_source_text=raw_src,
                            )
                            scope = result["scope"]
                            digest = result["digest"]
                            # 統掃 digest 空 → 回退 digest_chapter 單請（stop rule）
                            if not digest:
                                digest = self._runtime.synopsizer.digest_chapter(src)
                            # 落盘 action_fingerprint（MD5，ora-3 缺口 #1：prepare/translate
                            # 路径也做指纹比對，續跑 0 請求）。窗口 8000（此路徑無 retry）。
                            # 指纹 messages 使用实际渲染的 prompt（含新 _UNIFIED_DIGEST_FIELD 模板），
                            # profile 含 LLM 配置维度（P0-2）。
                            loaded[ci].meta["action_fingerprint"] = action_fingerprint(
                                src[:8000],
                                _fingerprint_messages(self._runtime.analyzer, src, 8000),
                                _analyzer_profile(self._runtime),
                            )
                        return digest, scope

                    futs[ex.submit(_run)] = ci
                for fut in as_completed(futs):
                    results[futs[fut]] = fut.result()

            # wave 末（主线程）：落盘 + 暂存。按章序遍历（与线程完成顺序无关，
            # 产物/事件序确定）。
            saved_scopes: list[tuple[int, dict]] = []
            for ci, _, _, digest_only in wave:
                digest, scope = results[ci]
                if digest:
                    loaded[ci].meta["source_digest"] = digest
                # F2：digest-only 章只回填 digest，不覆写既有 chapter_analysis（保持
                # 「证据不变重跑 → 零 LLM、analysis.json 逐位元不变」幂等契约）。
                if not digest_only:
                    loaded[ci].meta["chapter_analysis"] = {
                        "characters": scope.get("characters", []),
                        "terms": scope.get("terms", []),
                        "style_note": scope.get("style_note", ""),
                        **{k: scope.get(k, "") for k in _STYLE_KEYS},
                    }
                store.save_chapter(loaded[ci])
                if not digest_only:
                    store.save_character_evidence(ci, scope.get("characters", []))
                    store.save_term_evidence(ci, scope.get("terms", []))
                saved_scopes.append((ci, scope))
            # 增量归并（digest 门控，零全量重 merge）；saved 事件在归并后记录，
            # 与旧循序实现的事件序一致（concurrency=1 byte-identical）。
            self._incremental_reconcile(store, book_brief)
            for ci, scope in saved_scopes:
                store.log_event(
                    "book_understanding_chapter_analysis_saved",
                    chapter=ci,
                    characters=len(scope.get("characters", [])),
                    terms=len(scope.get("terms", [])),
                )
            if progress:
                done = min(wave_start + workers, len(todo))
                progress(done, len(todo), "预扫章节证据")

    def _prefill_dialog(self, loaded: dict, chapters: list, store: RunStore) -> None:
        """對話預填（02）：存章後對每章 text 段做說話人歸屬，寫入 segment.meta。

        - 指紋驅動 re-entry：章級存 dialog_fingerprint（eff 文本 + 實際候選角色表）；
          指紋未變且全部已審段皆 confirmed/mixed → 跳過（0 LLM）；指紋變 / 缺失 /
          有 auto/unresolved 段 → 重跑（auto 段重算收斂，confirmed/mixed 人工鎖定）。
          canonical 變動經 reduce 摺入 analysis.characters（reduce 先於 dialog 執行），
          故角色表變即指紋變，nlp-fix fix 改 canonical 當次即傳播。
        - 章級角色過濾：複用 select_chapter_characters（SSOT，與 translation 共用
          fallback/event/invariant），不再各自持有一份。
        - 元文本章不預填；但全书皆 meta 時回退不排除（與 _map_chapter_evidence 一致）。
        - LLM 失敗由 Agent 契約回退預設值（unresolved），不中斷管線。
        """
        analysis = store.load_analysis() or {}
        characters = analysis.get("characters") or []
        # 元文本章不預填；全书皆 meta 時回退不排除。
        # （canonical hash 已不需要：reduce 先於 dialog 執行，analysis.characters
        #  已摺入 canonical 變動，故指紋直接以真實候選角色表為依據。）
        all_meta = bool(chapters) and all(
            (ch := loaded.get(c.get("index", i))) is not None and self._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        # 章序 → 源文梗概（meta.source_digest）；缺章不在此表，取摘要時回退空串。
        # 對話上下文 = 本章及前章（N-1 + N，過去式，不含 N+1 未來劇透）。
        digest_by_chapter: dict[int, str] = {}
        for ci_key, ch_key in loaded.items():
            if isinstance(ch_key, Chapter):
                dg = ch_key.meta.get("source_digest", "") if isinstance(ch_key.meta, dict) else ""
                if dg:
                    digest_by_chapter[ci_key] = dg
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and self._is_meta_chapter(ch):
                continue

            # W1：章級角色過濾（SSOT：select_chapter_characters，與 translation 共用
            # fallback/event/invariant；不再各自持有一份，見 09-12 A-03）
            filtered, matched = select_chapter_characters(
                store.log_event, ci, characters, ch.text_segments
            )
            # W3：觀測事件（記錄 fallback 前匹配數，非回退後值）
            store.log_event(
                "dialog_char_filter",
                chapter=ci,
                total=len(characters),
                filtered=matched,
            )

            # W2：指紋驅動 re-entry（指紋 = eff 文本 + 實際候選角色表；canonical 變動
            # 已經由 reduce 摺入 analysis.characters，無需獨立 canonical hash）
            char_sig = json.dumps(
                [{"source": c.get("source"), "aliases": c.get("aliases")} for c in filtered],
                sort_keys=True,
                ensure_ascii=False,
            )
            dialog_input = "\n".join(s.eff for s in ch.text_segments) + "\n" + char_sig
            dialog_fp = action_fingerprint(dialog_input, [], _analyzer_profile(self._runtime))
            stored_fp = ch.meta.get("dialog_fingerprint")
            # 指紋未變且全部已審段皆鎖定（confirmed/mixed）→ 跳過（0 LLM）。
            # auto/unresolved 段即使指紋未變也重算（09-12 re-entry 語意：auto 是
            # AI 暫定歸屬，可重算收斂；confirmed/mixed 人工鎖定，由
            # attribute_chapter 段級守衛保護，外層不需第二層）。
            # 無 status 的段（非對話候選）不觸發重跑。
            needs_rerun = any(
                seg.meta.get("status") in ("auto", "unresolved")
                for seg in ch.text_segments
            )
            if stored_fp == dialog_fp and not needs_rerun:
                continue
            # 指紋變 / 指紋缺失 / 有 auto/unresolved 段 → 重跑
            # 章級上下文：本章及前章（N-1 + N）源文梗概，缺章跳行；
            # 書級 book_synopsis 已移除，僅傳章級 digest（單一 digest 參數，不新增參數）。
            parts: list[str] = []
            for d in (ci - 1, ci):
                dg = digest_by_chapter.get(d)
                if dg:
                    parts.append(f"第{d}章：{dg}")
            digest = "\n".join(parts)
            attributions = self._runtime.dialog_attributor.attribute_chapter(
                ch, filtered, digest=digest
            )
            ch.meta["dialog_fingerprint"] = dialog_fp
            store.save_chapter(ch)
            # 診斷：只記總數看不出預填是否有效，下鑽 auto/unresolved 分布
            # （全 unresolved 即 LLM 失敗回退，如 max_tokens 截斷）。
            resolved = sum(1 for a in attributions if a.get("status") == "auto")
            store.log_event(
                "dialog_prefill",
                chapter=ci,
                segments=len(attributions),
                auto=resolved,
                unresolved=len(attributions) - resolved,
            )

    def _migrate_staging_if_needed(
        self,
        store: RunStore,
        loaded: dict,
        chapters: list,
    ) -> None:
        """老书迁移：把尚未暂存的 ``meta["chapter_analysis"]`` 逐章写入暂存。

        旧版或中断运行可能只留下部分暂存；按章节 key 补齐，不能因任一已有条目
        跳过其余章节。digest 缺失会让终局重 merge 一次后写入。
        """
        characters = store.load_character_evidence()
        terms = store.load_term_evidence()
        migrated = False
        for i, c in enumerate(chapters):
            ch = loaded.get(c.get("index", i))
            if not isinstance(ch, Chapter):
                continue
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            ci = c.get("index", i)
            if str(ci) not in characters:
                store.save_character_evidence(ci, ca.get("characters", []) or [])
                characters[str(ci)] = ca.get("characters", []) or []
                migrated = True
            if str(ci) not in terms:
                store.save_term_evidence(ci, ca.get("terms", []) or [])
                terms[str(ci)] = ca.get("terms", []) or []
                migrated = True
        if migrated:
            store.log_event("staging_migrated_from_chapter_analysis")

    def _incremental_reconcile(self, store: RunStore, book_brief: str) -> None:
        """逐章后增量归并：仅合并本章新 source / 证据变化 source 回 bible。

        复用 ``_reconcile_bible`` 的 digest 门控逻辑；既有 bible 条目冻结（rich 字段
        不覆写）。每章调用一次，使下一章的 known_context 读到已归并的规范名字。
        """
        self._reconcile_bible(store, store.load_analysis() or {}, book_brief)

    def _finalize_bible(
        self,
        store: RunStore,
        analysis: dict,
        loaded: dict,
        chapters: list,
        book_brief: str,
    ) -> None:
        """终局归并（Phase 3，digest 驱动）：逐角色 strong LLM merge + terms 纯 Python reduce。

        - ``characters_digest`` = {source: hash}（逐 source；hash = 抽样 entry + 该角色
          全部章证据）；``terms_digest`` = 全体 hash。
        - 证据不变（所有 digest 命中且 source 集合一致）→ 不重 merge、不 save，
          analysis.json 逐位元不变。
        - 证据变 → 只重 merge 受影响角色（其余保留既有 merged entry）；terms 纯
          Python reduce（零 LLM）；style_notes 维持纯 Python 聚合（不动 style 主栏位）。
        - 逐角色 merge 失败 → 回退该角色抽样 entry（error-handling.md 契约）。
        - 逐章已增量归并，此处通常 digest 命中（幂等）。
        """
        analysis, merged = self._reconcile_bible(store, analysis, book_brief)
        self._finalize_style(store, analysis, loaded, chapters, book_brief)
        style_notes = self._collect_style_notes(loaded, chapters)
        if (analysis.get("style_notes") or []) != style_notes:
            analysis["style_notes"] = style_notes
            store.save_analysis(analysis)
        store.log_event(
            "bible_finalized",
            characters=len(analysis.get("characters") or []),
            terms=len(analysis.get("terms") or []),
            style_notes=len(style_notes),
            merged_characters=merged,
        )

    # ── 用户分支：标题翻译（风格 + 相邻章梗概注入）──────────────────────

    def _translate_titles(
        self,
        store: RunStore,
        glossary: GlossaryStore,
        progress: ProgressFn | None = None,
    ) -> None:
        """翻译所有逻辑章标题和 NCX/NAV 目录节点并写回 manifest。

        目录节点若已定位到正文 heading Segment，直接复用完整译文，
        使正文与目录严格一致；其它标题再分批调用标题翻译器。每批立即
        落盘，续跑只处理尚未完成的项。书名始终保持原文。
        """
        from ..agents import prompts

        # 书级风格简报（含内容分级/语域/角色表），注入标题翻译提示词。
        analysis = store.load_analysis() or {}
        style = self._runtime.analyzer.style_brief(analysis)

        m = store.load_manifest()
        chapters = m.get("chapters", [])

        # 标题压成单行，避免内嵌换行破坏 numbered 对齐
        def _flat(s: object) -> str:
            """把标题压缩为不含换行和连续空白的单行文本。"""
            return " ".join(str(s or "").split())

        raw_meta = m.get("meta")
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        raw_toc_entries = meta.get("toc_entries", [])
        toc_entry_items = raw_toc_entries if isinstance(raw_toc_entries, list) else []
        toc_entries = [
            entry
            for entry in toc_entry_items
            if isinstance(entry, dict) and _flat(entry.get("title", ""))
        ]

        # 长 heading 可能在摄取后被拆成首段 + cont；按 anchor 重新并回完整
        # 译文，且只允许 heading 被目录复用。
        anchor_targets: dict[str, tuple[str, str, str]] = {}
        loaded_chapters = {
            chapter.get("index"): store.load_chapter(chapter["index"])
            for chapter in chapters
            if isinstance(chapter.get("index"), int)
        }

        # anchor → 章序：把目录项标题关联到正文章，用于取相邻章摘要。
        anchor_to_chapter: dict[str, int] = {}
        for _ci, _ch in loaded_chapters.items():
            for _seg in _ch.text_segments:
                if _seg.anchor:
                    anchor_to_chapter[_seg.anchor] = _ci
        # 章序 → 源文梗概（meta.source_digest）；缺章不在此表，取摘要时回退空串。
        digest_by_chapter: dict[int, str] = {}
        for _ci, _ch in loaded_chapters.items():
            _dg = _ch.meta.get("source_digest", "") if isinstance(_ch.meta, dict) else ""
            if _dg:
                digest_by_chapter[_ci] = _dg

        def flush_anchor(
            active_anchor: str | None,
            active_kind: str,
            complete: bool,
            source_parts: list[str],
            parts: list[str],
        ) -> None:
            """把一个 anchor 的续段译文合并进索引。"""
            if active_anchor and active_kind == "heading" and complete and parts:
                anchor_targets[active_anchor] = (
                    active_kind,
                    "".join(source_parts),
                    "".join(parts),
                )

        for chapter in loaded_chapters.values():
            active_anchor: str | None = None
            active_kind = ""
            parts: list[str] = []
            source_parts: list[str] = []
            complete = True

            for segment in chapter.text_segments:
                if segment.anchor:
                    flush_anchor(
                        active_anchor,
                        active_kind,
                        complete,
                        source_parts,
                        parts,
                    )
                    active_anchor = segment.anchor
                    active_kind = segment.kind
                    parts = [segment.target] if segment.target else []
                    source_parts = [segment.source]
                    complete = bool(segment.target and segment.target.strip())
                elif segment.cont and active_anchor:
                    source_parts.append(segment.source)
                    if segment.target and segment.target.strip():
                        parts.append(segment.target)
                    else:
                        complete = False
                else:
                    flush_anchor(
                        active_anchor,
                        active_kind,
                        complete,
                        source_parts,
                        parts,
                    )
                    active_anchor = None
                    active_kind = ""
                    parts = []
                    source_parts = []
                    complete = True
            flush_anchor(
                active_anchor,
                active_kind,
                complete,
                source_parts,
                parts,
            )

        changed = False
        for entry in toc_entries:
            if entry.get("title_translated"):
                continue
            anchor = entry.get("segment_anchor")
            linked = anchor_targets.get(anchor) if isinstance(anchor, str) else None
            can_reuse = bool(linked and _flat(linked[1]) == _flat(entry.get("title")))
            target = linked[2] if linked and can_reuse else ""
            if target.strip():
                entry["title_translated"] = target.strip()
                changed = True

        entry_by_id = {
            entry.get("entry_id"): entry
            for entry in toc_entries
            if isinstance(entry.get("entry_id"), str)
        }

        def sync_chapter_titles() -> None:
            """让逻辑 Chapter 复用其起始目录节点的同一译名。"""
            nonlocal changed
            for manifest_chapter in chapters:
                if manifest_chapter.get("title_translated"):
                    continue
                entry = entry_by_id.get(manifest_chapter.get("toc_entry_id"))
                translated = entry.get("title_translated") if isinstance(entry, dict) else None
                if isinstance(translated, str) and translated.strip():
                    manifest_chapter["title_translated"] = translated.strip()
                    changed = True

        sync_chapter_titles()

        # spine 回退章没有 toc_entry_id；若章名就是首个 heading，同样复用
        # 正文译文，避免独立翻译后与页内标题不一致。
        for manifest_chapter in chapters:
            if manifest_chapter.get("title_translated"):
                continue
            chapter = loaded_chapters.get(manifest_chapter.get("index"))
            if chapter is None:
                continue
            first_heading = next(
                (segment for segment in chapter.text_segments if segment.kind == "heading"),
                None,
            )
            if (
                first_heading is not None
                and first_heading.anchor
                and _flat(first_heading.source) == _flat(manifest_chapter.get("title"))
            ):
                target = anchor_targets.get(first_heading.anchor, ("", "", ""))[2]
                if target.strip():
                    manifest_chapter["title_translated"] = target.strip()
                    changed = True

        pending: list[dict[str, object]] = []
        for entry in toc_entries:
            if not entry.get("title_translated"):
                anchor = entry.get("segment_anchor")
                ci = (
                    anchor_to_chapter.get(anchor)
                    if isinstance(anchor, str)
                    else None
                )
                pending.append(
                    {
                        "record": entry,
                        "source": _flat(entry.get("title")),
                        "chapter_index": ci,
                    }
                )
        for chapter in chapters:
            if (
                _flat(chapter.get("title"))
                and not chapter.get("title_translated")
                and not chapter.get("toc_entry_id")
            ):
                pending.append(
                    {
                        "record": chapter,
                        "source": _flat(chapter.get("title")),
                        "chapter_index": chapter.get("index"),
                    }
                )

        if changed:
            store.save_manifest(m)
        if not pending:
            store.log_event("titles_skipped", reason="already_translated_or_reused")
            return
        if progress:
            progress(0, len(pending), "翻译章节标题…")

        # 目录可能有数百项；同时限制项数和字符数，避免 JSON 输出被截断。
        batches: list[list[dict[str, object]]] = []
        current: list[dict[str, object]] = []
        current_chars = 0
        for item in pending:
            source = str(item["source"])
            if current and (len(current) >= 40 or current_chars + len(source) > 4000):
                batches.append(current)
                current = []
                current_chars = 0
            current.append(item)
            current_chars += len(source)
        if current:
            batches.append(current)

        completed = 0
        glossary_text = prompts.render_glossary(glossary.terms_active())
        for batch_index, batch in enumerate(batches):
            titles = [str(item["source"]) for item in batch]
            # 相邻章摘要：取各标题所属章的 N-1/N/N+1 源文梗概，缺章回退空串；
            # 与 titles 等长，保证提示词数组契约不被破坏。
            digests: list[str] = []
            for item in batch:
                ci = item.get("chapter_index")
                parts: list[str] = []
                if isinstance(ci, int):
                    for d in (ci - 1, ci, ci + 1):
                        dg = digest_by_chapter.get(d)
                        if dg:
                            parts.append(f"第{d}章：{dg}")
                digests.append("\n".join(parts))
            system = prompts.render(
                "title_translator_system",
                src=self._runtime.config.source_lang,
                tgt=self._runtime.config.target_lang,
                n=len(titles),
            )
            user = prompts.render(
                "title_translator_user",
                src=self._runtime.config.source_lang,
                tgt=self._runtime.config.target_lang,
                glossary=glossary_text,
                style=style,
                digests=prompts.numbered(digests),
                n=len(titles),
                numbered_titles=prompts.numbered(titles),
            )
            try:
                data = self._runtime.client.complete_json(
                    [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    tier="strong",
                    stage="title_translate",
                )
            except Exception as error:
                store.log_event(
                    "titles_translation_failed",
                    batch=batch_index,
                    count=len(titles),
                    error=error_record(error),
                )
                raise
            out = data.get("titles") if isinstance(data, dict) else data
            if not isinstance(out, list) or len(out) != len(titles):
                store.log_event(
                    "titles_translation_rejected",
                    batch=batch_index,
                    reason="count_mismatch",
                    expected=len(titles),
                    actual=len(out) if isinstance(out, list) else None,
                )
                raise RuntimeError(
                    "Chapter/TOC title translation returned an invalid number of items: "
                    f"expected {len(titles)}, got "
                    f"{len(out) if isinstance(out, list) else 'non-list'}"
                )
            translated = [str(title).strip() for title in out]
            for item, target in zip(batch, translated):
                record = item["record"]
                if isinstance(record, dict):
                    record["title_translated"] = target or item["source"]
            sync_chapter_titles()
            store.save_manifest(m)
            store.log_event(
                "titles_translated",
                batch=batch_index,
                titles=[
                    {"source": source, "target": target}
                    for source, target in zip(titles, translated)
                ],
            )
            completed += len(batch)
            if progress:
                progress(completed, len(pending), "翻译章节标题")

    # ── 归并核心（digest 驱动）────────────────────────────────────────────

    def _render_accumulated(self, store: RunStore) -> str:
        """把归并后的 bible（优先）或累积 raw 证据渲染成给逐章分析师的回馈情境文本。

        优先读 ``analysis["characters"]``（已归并的规范圣经），使模型看到规范化名字/
        别名；bible 为空时退化为 raw 证据累积（向后兼容）。
        """
        analysis = store.load_analysis() or {}
        bible_chars = analysis.get("characters") or []
        bible_terms = analysis.get("terms") or []
        if bible_chars or bible_terms:
            lines: list[str] = []
            if bible_chars:
                lines.append("角色：")
                for c in bible_chars:
                    if not isinstance(c, dict):
                        continue
                    source = c.get("source") or ""
                    target = c.get("target") or ""
                    if not source and not target:
                        continue
                    alias = c.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {target}({source}){alias_txt}")
            if bible_terms:
                lines.append("术语：")
                for t in bible_terms:
                    if not isinstance(t, dict):
                        continue
                    source = t.get("source") or ""
                    target = t.get("target") or ""
                    if not source and not target:
                        continue
                    alias = t.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {target}({source}){alias_txt}")
            return "\n".join(lines)
        # fallback：原始证据累积（向后兼容）
        chars, terms = self._accumulate_evidence(
            store.load_character_evidence(),
            store.load_term_evidence(),
        )
        lines = []
        if chars:
            lines.append("角色：")
            for c in chars:
                source = c.get("source") or ""
                target = c.get("target") or ""
                if not source and not target:
                    continue
                lines.append(f"  - {target}({source})")
        if terms:
            lines.append("术语：")
            for t in terms:
                source = t.get("source") or ""
                target = t.get("target") or ""
                if not source and not target:
                    continue
                lines.append(f"  - {target}({source})")
        return "\n".join(lines)

    @staticmethod
    def _accumulate_evidence(
        character_data: dict, term_data: dict
    ) -> tuple[list[dict], list[dict]]:
        """纯 Python 从逐章暂存 derive 累积 merged {character/term}（零 LLM）。

        按 source 归一去重：identity 字段（source/target/reading/gender/type）
        first-wins；rich 字段（note/age/sexual cues/illustrate_reference 等）
        收集非「不明」/非空值（drop_unknown）。返回 (characters, terms) 供下一章
        分析作回馈情境。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        def collect(data: dict, identity_fields: tuple, rich_fields: tuple) -> list[dict]:
            by_source: dict[str, dict] = {}
            for entries in data.values():
                for e in entries if isinstance(entries, list) else []:
                    if not isinstance(e, dict) or not e.get("source"):
                        continue
                    src = e["source"]
                    entry = by_source.setdefault(src, {})
                    for k in identity_fields:
                        if k not in entry and e.get(k):
                            entry[k] = e.get(k)
                    for k in rich_fields:
                        if k not in entry:
                            v = drop_unknown(e.get(k))
                            if v is not None:
                                entry[k] = v
                    fc = e.get("first_chapter")
                    if isinstance(fc, int):
                        entry["first_chapter"] = (
                            fc if "first_chapter" not in entry else min(entry["first_chapter"], fc)
                        )
            return list(by_source.values())

        chars = collect(
            character_data,
            ("source", "target", "reading", "gender"),
            (
                "human",
                "age",
                "sexual_excitation_cues",
                "sexual_inhibition_cues",
                "sexual_desire_and_arousal",
                "illustrate_reference",
                "note",
                "pragmatics",
            ),
        )
        terms = collect(term_data, ("source", "target", "reading", "type"), ("note",))
        return chars, terms

    @staticmethod
    def _evidence_digest(entries: list) -> str:
        """对证据条目列表做确定性 hash（sort_keys + 紧凑分隔符，逐位元稳定）。"""
        canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _build_canonical_maps(
        canonical: dict | None,
        analysis: dict | None = None,
    ) -> tuple[
        dict[str, str],
        dict[str, list[str]],
        dict[str, str],
        dict[str, list[str]],
    ]:
        """构建 raw→canonical 索引 + 簇 aliases（純函數，R1）。

        角色 map 來自 analysis.json.characters（R3：角色 SSOT 在 analysis.json），
        術語 map 來自 canonical.json.terms。
        返回 (char_canon_map, char_aliases, term_canon_map, term_aliases)。
        未映射 source 的自為 canonical 由調用方依證據集合補齊。
        """
        char_canon_map: dict[str, str] = {}
        char_aliases: dict[str, list[str]] = {}
        term_canon_map: dict[str, str] = {}
        term_aliases: dict[str, list[str]] = {}

        # 角色：從 analysis.json 建 map（source → master，alias → master）
        char_index = character_identity.load_character_index(analysis)
        for master, rec in char_index.items():
            al = [a for a in (rec.get("aliases") or []) if isinstance(a, str) and a != master]
            char_aliases[master] = al
            char_canon_map[master] = master
            for a in al:
                char_canon_map[a] = master

        # 術語：從 canonical.json.terms 建 map
        for canon, entry in ((canonical or {}).get("terms") or {}).items():
            if not isinstance(entry, dict):
                continue
            al = [a for a in entry.get("aliases", []) if isinstance(a, str)]
            term_aliases[str(canon)] = al
            term_canon_map[str(canon)] = str(canon)
            for a in al:
                term_canon_map[a] = str(canon)
        return char_canon_map, char_aliases, term_canon_map, term_aliases

    def _reconcile_bible(
        self, store: RunStore, analysis: dict, book_brief: str
    ) -> tuple[dict, int]:
        """digest 驱动的角色/术语归并核心（终局与逐章增量共用，R1-R5）。

        - canonical 层（R1）：证据先经 canonical 映射 de-alias 归一到 canonical
          source，digest 按 canonical 计（先 de-alias 再 digest）。
        - 投票归并（R2/R4）：逐 canonical 角色/术语调 ``vote_merge_character`` /
          ``vote_merge_term``（MAJOR VOTING：多数 → 抽样 tie-break → 信息量最大
          → LLM 自由裁决 + conflict）。
        - 门控（R3）：证据 digest 变 OR canonical 映射 hash 变（手动 edit）→
          重 merge；两者不变 → 不 save、逐位元不变、零 LLM。
        - conflict 落点（Q-G）：角色 vote 冲突唯一落点 = canonical.json["conflicts"]
          （analysis.json 不再含 character_conflicts 键，本 task 已迁移删除）；
          术语冲突 → term_conflicts（glossary 同步时记录）。
        - 返回 ``(analysis, merged_count)``；analysis 若有变化已 save_analysis。
        """
        analysis = dict(analysis) if analysis else {}

        character_data = store.load_character_evidence()
        term_data = store.load_term_evidence()

        # 抽样 seed（Phase 1 抽样热身的 rich 圣经）：优先用已保存的
        # ``sampling_characters``/``sampling_terms``（merge 后 analysis["characters"]
        # 被覆写为 merged bible，seed 需另存保留），否则首次运行取当前 characters
        # （此时即 seed）。
        sampling_chars = analysis.get("sampling_characters")
        if not isinstance(sampling_chars, dict):
            sampling_chars = {
                str(c.get("source")): c
                for c in self._runtime.analyzer.dict_items(analysis.get("characters"))
                if isinstance(c, dict) and c.get("source")
            }
        sampling_terms = analysis.get("sampling_terms")
        if not isinstance(sampling_terms, dict):
            sampling_terms = {
                str(t.get("source")): t
                for t in self._runtime.analyzer.dict_items(analysis.get("terms"))
                if isinstance(t, dict) and t.get("source")
            }

        char_evidence: dict[str, list[dict]] = {}
        for chapter_key, entries in character_data.items():
            chapter_index = int(chapter_key) if str(chapter_key).isdigit() else None
            for e in entries if isinstance(entries, list) else []:
                if isinstance(e, dict) and e.get("source"):
                    evidence = dict(e)
                    if chapter_index is not None:
                        evidence.setdefault("first_chapter", chapter_index)
                    char_evidence.setdefault(str(e["source"]), []).append(evidence)
        term_evidence: dict[str, list[dict]] = {}
        for chapter_key, entries in term_data.items():
            chapter_index = int(chapter_key) if str(chapter_key).isdigit() else None
            for e in entries if isinstance(entries, list) else []:
                if isinstance(e, dict) and e.get("source"):
                    evidence = dict(e)
                    if chapter_index is not None:
                        evidence.setdefault("first_chapter", chapter_index)
                    term_evidence.setdefault(str(e["source"]), []).append(evidence)

        # ---- R1 canonical 层（gating：缺失 / 未映射 source / retryable → LLM）----
        canonical = store.load_canonical()
        all_char_sources = set(sampling_chars) | set(char_evidence)
        all_term_sources = set(sampling_terms) | set(term_evidence)

        def _mapped_sources(canon: dict | None, an: dict | None = None) -> set[str]:
            mapped: set[str] = set()
            # 角色 source/alias 來自 analysis.json（R3）
            for master, rec in character_identity.load_character_index(an).items():
                mapped.add(master)
                mapped.update(
                    str(a) for a in (rec.get("aliases") or []) if isinstance(a, str) and a != master
                )
            # 術語 source/alias 來自 canonical.json
            if isinstance(canon, dict):
                for c, e in (canon.get("terms") or {}).items():
                    mapped.add(str(c))
                    if isinstance(e, dict):
                        mapped.update(str(a) for a in e.get("aliases", []) if isinstance(a, str))
            return mapped

        mapped = _mapped_sources(canonical, analysis)
        # 字形變體感知（2026-10-22）：stale sampling raw（如繁體 key）與既有 master
        # 僅字形差異 → 視為已映射，不得進 canonicalize——否則 canonicalize fallback
        # 的 retryable upsert 會把它升級成第二 master（平行雙軌 canon，半收斂燒 merge）。
        _char_masters_now = character_identity.load_character_index(analysis)
        unmapped_chars = [
            s
            for s in all_char_sources
            if s not in mapped
            and not any(
                m != s and _source_matches(m, s) for m in _char_masters_now
            )
        ]
        unmapped_terms = [s for s in all_term_sources if s not in mapped]
        # 角色 retryable 來自 analysis.json（R3）
        retryable_chars = [
            master
            for master, rec in character_identity.load_character_index(analysis).items()
            if rec.get("retryable")
        ]
        retryable_terms = [
            c
            for c, e in (canonical or {}).get("terms", {}).items()
            if isinstance(e, dict) and e.get("retryable")
        ]
        needs_canonicalize = (
            canonical is None
            or bool(unmapped_chars or unmapped_terms)
            or bool(retryable_chars or retryable_terms)
        )
        if needs_canonicalize:
            if canonical is None:
                canonical = {"version": 1, "characters": {}, "terms": {}, "conflicts": []}
            # R3：角色記錄在 analysis.json，術語在 canonical.json。
            first_run = not (
                character_identity.load_character_index(analysis) or (canonical.get("terms") or {})
            )
            # M1a 輪級單飛閘：同輪 in-flight 同輸入的 canonicalize → 後來者複用
            # 首次提案（不二次送 LLM；失敗/逾時重入，不連坐）。
            proposal = self._canonicalize_single_flight(
                sampling_chars,
                sampling_terms,
                (unmapped_chars + retryable_chars) if not first_run else list(all_char_sources),
                (unmapped_terms + retryable_terms) if not first_run else list(all_term_sources),
                self._glossary_aliases(store),
                existing=canonical,
                book_brief=book_brief,
                drop_speech_marks=self._runtime.config.canonical.drop_speech_marks,
            )
            if proposal is None:
                # 失败：保留既有；未映射/retryable source 标 retryable，
                # 不写 accepted（重跑收敛，零中断）。
                # R3：角色 retryable 標在 analysis.json 記錄（canonical.json 僅術語）。
                for s in unmapped_chars + retryable_chars:
                    character_identity.upsert_character_master(
                        analysis, s, {"retryable": True}, manual=False
                    )
                for s in unmapped_terms + retryable_terms:
                    canonical["terms"].setdefault(
                        s, {"aliases": [], "manual": False, "retryable": True}
                    )
                store.save_canonical(canonical)
                store.log_event(
                    "canonical_canonicalize_failed",
                    retryable=bool(
                        unmapped_chars or unmapped_terms or retryable_chars or retryable_terms
                    ),
                )
            else:
                # R3：角色簇寫入 analysis.json（SSOT），術語簇寫入 canonical.json。
                # 角色：upsert_character_master 合併 aliases（∪，不丟舊別名，
                # 對齊 spec §3.2「既有 non-manual 條目 aliases 並集擴展」）；
                # 接受提案 → 清 retryable（舊語意：條目整體被 accepted 取代）。
                for c, entry in (proposal.get("characters") or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    c = str(c)
                    # 2026-10-22 防護：canonicalize LLM 自行挑 canonical 名（本書
                    # 實證挑了繁體「孫燕姿」「老大爺」，與既有簡體 master 平行雙軌
                    # → digest key 漂擺 kill-loop，research 附錄五）。提案名與既有
                    # master 僅字形差異 → 併入既有 master，不新建 row（master 集合
                    # 單調不增；aliases 並集下輪語意相同僅字形差異）。
                    _char_idx_prop = character_identity.load_character_index(analysis)
                    target = c
                    if c not in _char_idx_prop:
                        _variant_hit = next(
                            (
                                m
                                for m in _char_idx_prop
                                if c != m and _source_matches(c, m)
                            ),
                            None,
                        )
                        if isinstance(_variant_hit, str) and _variant_hit:
                            target = _variant_hit
                    existing_rec = _char_idx_prop.get(target)
                    proposal_aliases = [
                        a for a in (entry.get("aliases") or []) if isinstance(a, str) and a.strip()
                    ]
                    merged_aliases = sorted(
                        set((existing_rec or {}).get("aliases") or [])
                        | set(proposal_aliases)
                        | ({c} if target != c else set())
                    )
                    character_identity.upsert_character_master(
                        analysis,
                        target,
                        {"aliases": merged_aliases, "retryable": False},
                        manual=bool(entry.get("manual", False)),
                    )
                # 術語：保留 canonical.json 合併邏輯（manual 條目 LLM 不覆寫）。
                cur = canonical.setdefault("terms", {})
                for c, entry in (proposal.get("terms") or {}).items():
                    if not isinstance(entry, dict):
                        continue
                    c = str(c)
                    if c in cur and isinstance(cur[c], dict) and cur[c].get("manual"):
                        continue  # manual 条目 LLM 不覆写
                    if c in cur and isinstance(cur[c], dict):
                        # 扩展既有 canonical 的 aliases（并集，不丢旧别名）。
                        merged_aliases = sorted(
                            set(cur[c].get("aliases", [])) | set(entry.get("aliases", []))
                        )
                        cur[c] = {
                            "aliases": merged_aliases,
                            "manual": cur[c].get("manual", False),
                        }
                    else:
                        cur[c] = {"aliases": list(entry.get("aliases", [])), "manual": False}
                store.save_canonical(canonical)
                store.save_analysis(analysis)
                store.log_event(
                    "canonical_proposed",
                    characters=len(character_identity.load_character_index(analysis)),
                    terms=len(canonical.get("terms", {})),
                )
                # 空提案（无簇）或既有 canonical 未覆盖的 source：对「有章节证据」的
                # source 补 identity 条目，使下一轮它们已被 mapped，避免重复
                # canonicalize（破坏终局幂等契约，见
                # tests/test_evidence_merge.py::test_stable_rerun_byte_identical_no_merge）。
                # 仅覆盖有证据者（char_evidence / term_evidence），不覆盖仅抽样 seed
                # 的 source——后者应可在后续从 sampling 移除时被 bible 剔除
                # （见同文件 test_removed_evidence_character_is_removed_from_bible）。
                _represented: set[str] = set()
                # R3：角色 represented 來自 analysis.json（master + aliases）。
                for _master, _rec in character_identity.load_character_index(analysis).items():
                    _represented.add(_master)
                    _represented.update(
                        str(_a) for _a in (_rec.get("aliases") or []) if isinstance(_a, str)
                    )
                for _c, _e in (canonical.get("terms") or {}).items():
                    _represented.add(str(_c))
                    if isinstance(_e, dict):
                        _represented.update(
                            str(_a) for _a in _e.get("aliases", []) if isinstance(_a, str)
                        )
                for _src in char_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        character_identity.upsert_character_master(analysis, _s, {"aliases": []})
                        _represented.add(_s)
                for _src in term_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        canonical["terms"].setdefault(_s, {"aliases": [], "manual": False})
                        _represented.add(_s)
                store.save_canonical(canonical)
                store.save_analysis(analysis)

        # 防御：needs_canonicalize 为 False 时 canonical 已非 None；此处兜底。
        if canonical is None:
            canonical = {"version": 1, "characters": {}, "terms": {}, "conflicts": []}

        # 构建 raw→canonical 映射 + 簇 aliases（manual 条目优先，LLM 不覆盖）。
        # R3：角色 map 來自 analysis.json，術語 map 來自 canonical.json。
        char_canon_map, char_aliases, term_canon_map, term_aliases = self._build_canonical_maps(
            canonical, analysis
        )
        # raw 不在任何簇 → 自为 canonical。
        # 2026-10-22 字形收束：歷史遺留的 stale sampling raw（如繁體 key）若與既有
        # master 僅字形差異 → 併入該 master，不自成 canon——否則 source 欄正名後
        # 新舊字形兩套 canon/digest key 平行雙軌，每輪半收斂持續燒 merge。
        for src in set(sampling_chars) | set(char_evidence):
            src_s = str(src)
            if src_s in char_canon_map:
                continue
            variant_master = next(
                (
                    m
                    for m in set(char_canon_map.values())
                    if m != src_s and _source_matches(m, src_s)
                ),
                None,
            )
            if isinstance(variant_master, str) and variant_master:
                char_canon_map[src_s] = variant_master
                char_aliases.setdefault(variant_master, [])
            else:
                char_canon_map.setdefault(src_s, src_s)
                char_aliases.setdefault(src_s, [])
        for src in set(sampling_terms) | set(term_evidence):
            src_s = str(src)
            if src_s in term_canon_map:
                continue
            variant_master = next(
                (
                    m
                    for m in set(term_canon_map.values())
                    if m != src_s and _source_matches(m, src_s)
                ),
                None,
            )
            if isinstance(variant_master, str) and variant_master:
                term_canon_map[src_s] = variant_master
                term_aliases.setdefault(variant_master, [])
            else:
                term_canon_map.setdefault(src_s, src_s)
                term_aliases.setdefault(src_s, [])

        # master 層字形收束（2026-10-22）：同名異形的兩個 master（簡繁平行
        # canon，歷史 upsert 產生）→ 併為一；master 選**章證據字面**側（源文本
        # 字面 form 契約）。敗方 master 的 rows 由 rebuild 的 all_char_sources
        # 過濾丟棄（其 source 非 raw 字面），digest 以勝出 master 重算一次。
        _char_masters_sorted = sorted(set(char_canon_map.values()))
        _evidence_literals = set(char_evidence) | set(sampling_chars)
        _char_remap: dict[str, str] = {}
        for _a in _char_masters_sorted:
            if _a in _char_remap:
                continue
            for _b in _char_masters_sorted:
                if _b == _a or _b in _char_remap or _b in _char_remap.values():
                    continue
                if not _source_matches(_a, _b) or _a == _b:
                    continue
                _winner = _b if (_b in _evidence_literals and _a not in _evidence_literals) else _a
                _char_remap[_b if _winner == _a else _a] = _winner
        if _char_remap:
            char_canon_map = {
                raw: _char_remap.get(canon, canon)
                for raw, canon in char_canon_map.items()
            }

        # 证据归一到 canonical + digest（先 de-alias 再 digest）。
        # digest 输入 = 抽样 entry + 簇内全部章证据 + aliases（vote LLM 的
        # prompt 输入，主上裁示 based-prompt hash）；aliases 变（手动 edit）→
        # digest 变 → 受影响 canonical 角色重 merge。
        all_char_canons = set(char_canon_map.values())
        stored_digests = analysis.get("characters_digest")
        if not isinstance(stored_digests, dict):
            stored_digests = {}

        needs_merge: dict[str, str] = {}
        for canon in sorted(all_char_canons):
            digest_input: list[dict] = []
            for raw, evs in char_evidence.items():
                if char_canon_map.get(raw) == canon:
                    digest_input.extend(evs)
            # 抽样 entry：canonical 自身或簇内任一 raw 的抽样 entry。
            sampling_entry = sampling_chars.get(canon, {})
            if not sampling_entry:
                for raw in char_canon_map:
                    if char_canon_map[raw] == canon and raw in sampling_chars:
                        sampling_entry = sampling_chars[raw]
                        break
            if sampling_entry:
                digest_input.insert(0, sampling_entry)
            digest_input.append({"__aliases__": sorted(char_aliases.get(canon, []))})
            digest = self._evidence_digest(digest_input)
            if stored_digests.get(canon) != digest:
                needs_merge[canon] = digest

        # 术语（R4）：多章出现走 vote_merge_term，单章直接收编。
        stored_term_digests = analysis.get("terms_digest")
        if not isinstance(stored_term_digests, dict):
            stored_term_digests = {}
        new_terms, terms_digest, term_merged, terms_backfilled, term_fallbacks = self._reduce_terms_v2(
            sampling_terms,
            term_evidence,
            term_canon_map,
            term_aliases,
            book_brief,
            stored_digests=stored_term_digests,
            existing_terms=analysis.get("terms"),
            store=store,
        )

        # R3：角色 bible 反映「活集」；analysis.json 中已不在活集的角色會被移除
        # （test_removed_evidence_character_is_removed_from_bible）。
        # R9：characters_digest 以 canon 為 key，活集比較也必須用 canon 集
        # （all_char_canons）——用 raw source 集比較會在 master 名≠raw source 的
        # 書上永遠判 changed：digest 命中也不 early-exit，且 needs_merge 空時
        # merged_chars 為空 → master 記錄在 new_chars 重建時被靜默清空。
        chars_changed = bool(needs_merge) or set(stored_digests) != all_char_canons
        terms_changed = (
            bool(terms_digest) != bool(stored_term_digests)
            or set(terms_digest) != set(stored_term_digests)
            or any(terms_digest.get(k) != v for k, v in stored_term_digests.items())
            or terms_backfilled  # A4：发生回填必须强制落盘（否则 early-return 丢回填）
            or bool(term_fallbacks)  # B2：fallback streak 变动必须落盘（否则 R3 重试链丢状态）
        )

        if not chars_changed and not terms_changed:
            # 证据不变 + aliases 不变 → 不重 merge、不 save（逐位元不变、零 LLM）。
            store.log_event("bible_merge_skipped", reason="digest_hit")
            return analysis, 0

        merged_chars: dict[str, dict] = {}
        all_conflicts: list[dict] = []
        # R3 follow-up：記錄 fallback 的 canonical（錯形 / source 不符）——
        # 這些 canonical 不寫新 digest（保留舊 digest），並標 retryable 使重跑重試。
        char_fallbacks: list[str] = []
        # B2：本輪封頂跳過 LLM 的 canon（其舊 conflict 行不參與 F1 剪枝，見下）。
        _capped_canons: set[str] = set()
        for canon, digest in needs_merge.items():
            # 抽样 entry（同上逻辑）。
            sampling_entry = sampling_chars.get(canon, {})
            if not sampling_entry:
                for raw in char_canon_map:
                    if char_canon_map[raw] == canon and raw in sampling_chars:
                        sampling_entry = sampling_chars[raw]
                        break
            cluster_evidence = [
                e
                for raw, evs in char_evidence.items()
                if char_canon_map.get(raw) == canon
                for e in evs
            ]
            # B2（2026-10-21）：先取既有 merged 記錄；證據 digest 未變且連續 ≥2 次
            # 歸併失敗 → 復用上輪 fallback 結果，本輪不再重投 LLM（fail_digest 相等
            # 保證證據真變更時仍可重試；R3 的 digest 不寫/重試通道語意不變）。
            _prev_rec = character_identity.load_character_index(analysis).get(canon)
            _fail_streak = (
                int(_prev_rec.get("merge_fail_streak") or 0) if isinstance(_prev_rec, dict) else 0
            )
            _fail_digest = _prev_rec.get("merge_fail_digest") if isinstance(_prev_rec, dict) else None
            if (
                _fail_streak >= 2
                and _fail_digest == digest
                and isinstance(_prev_rec, dict)
                and _prev_rec.get("source")
            ):
                _capped_canons.add(canon)
                merged_chars[canon] = dict(_prev_rec)
                store.log_event(
                    "bible_remerge_capped", kind="character", source=canon, streak=_fail_streak
                )
                continue
            merged, conflicts = self._runtime.analyzer.vote_merge_character(
                canon,
                sampling_entry,
                cluster_evidence,
                char_aliases.get(canon, []),
                book_brief=book_brief,
                fallback_out=char_fallbacks,
            )
            first_chapters = [
                evidence["first_chapter"]
                for evidence in cluster_evidence
                if isinstance(evidence.get("first_chapter"), int)
            ]
            if first_chapters:
                merged["first_chapter"] = min(first_chapters)
            # R3：manual/retryable 旗標存 analysis.json 記錄——vote merge 產出的
            # merged 條目不含旗標，從既有記錄繼承（否則 rebuild 抹掉旗標，
            # retryable 重投/manual 保護語意丟失）。
            # （_prev_rec 已在 B2 封頂檢查時取得，不再重複 load。）
            if isinstance(_prev_rec, dict):
                for _flag in ("manual", "retryable"):
                    if _prev_rec.get(_flag) and not merged.get(_flag):
                        merged[_flag] = True
                # R7b：既有 master 的已知身份欄位（target/reading）永不覆寫。
                # 若既有記錄有已知值，merged 的對應欄位以既有值為準（fill-only 語意）。
                # absence 判定用 R1 共用謂詞（不明/未知/占位家族皆視為無值）。
                for _id_field in ("target", "reading"):
                    _prev_val = _prev_rec.get(_id_field)
                    if isinstance(_prev_val, str) and not _is_unknown_value(_prev_val.strip()):
                        merged[_id_field] = _prev_val.strip()
            # B2：失敗 streak 記在 merged 記錄（隨 analysis["characters"] 持久化）；
            # 成功即清除，fallback 則 +1（digest 不寫由 _char_fallback_set 過濾保持不變）。
            if canon in char_fallbacks:
                merged["merge_fail_streak"] = _fail_streak + 1
                merged["merge_fail_digest"] = digest
            else:
                merged.pop("merge_fail_streak", None)
                merged.pop("merge_fail_digest", None)
            merged_chars[canon] = merged
            all_conflicts.extend(conflicts)
            store.log_event("bible_character_merged", source=canon, digest=digest)

        # R3 follow-up：fallback 的 canonical 標 retryable=True（manual=False 缺省值，
        # 不降級既有 manual 記錄），使下一輪 gating 重新 canonicalize + 重 merge。
        # 旗標必須同時落在 merged_chars 條目上——new_chars 重建以 merged_chars 優先
        # （rec = merged_chars.get(src, c)），只寫 analysis 記錄會被靜默丟棄。
        for canon in char_fallbacks:
            character_identity.upsert_character_master(
                analysis, canon, {"retryable": True}, manual=False
            )
            _fb_merged = merged_chars.get(canon)
            if isinstance(_fb_merged, dict):
                _fb_merged["retryable"] = True
            store.log_event("bible_character_vote_fallback", source=canon)

        # 角色 conflict 落点：canonical.json["conflicts"]（本 task：角色 vote 冲突唯一落点，
        # analysis.json 不再含 character_conflicts 键）。
        # 一次性迁移 + F1 剪枝 + 去重：
        #   1) analysis["character_conflicts"] 旧落点 → remap + F1 剪枝 + 并入 → del 键
        #   2) canonical["conflicts"] 遗留行：角色行 remap + F1 剪枝；术语行原样；判不出者保守保留
        #   3) 去重键 (canonical, key)：新轮 values/resolved/reason 覆盖旧值（新轮优先）
        # 写入序：save_canonical 先、save_analysis 后（digest 门控保证重放收敛）。

        # 1) 迁移 analysis 旧落点（一次性，幂等）：remap stale 名到当前 master/alias index；
        #    orphan（remap 失败）→ 丢弃 + log；needs_merge 角色的旧行 F1 移除（本轮会产新 conflict）。
        migrated = analysis.pop("character_conflicts", None) or []
        migrated_rows: list[dict] = []
        for c in migrated:
            if not isinstance(c, dict):
                continue
            canon_name = c.get("canonical", "")
            master = character_identity.find_character_master(analysis, canon_name)
            if master is None:
                store.log_event(
                    "conflict_orphan_dropped",
                    canonical=canon_name,
                    key=c.get("key", ""),
                )
                continue
            if master in needs_merge and master not in _capped_canons:
                continue  # F1：needs_merge 角色的旧 conflict 移除（本轮 merge 会产新 conflict）
            c2 = dict(c)
            c2["canonical"] = master
            migrated_rows.append(c2)

        # 2) canonical 遗留行：角色行（canonical 值在角色 master/alias index）remap + F1 剪枝；
        #    非角色行（术语行 + 判不出的行）→ 保守保留（宁留不丢，下轮 remap 自然收敛）。
        legacy_rows: list[dict] = []
        for c in (canonical.get("conflicts") or []):
            if not isinstance(c, dict):
                continue
            canon_name = str(c.get("canonical", ""))
            master = character_identity.find_character_master(analysis, canon_name)
            if master is not None:
                if master in needs_merge and master not in _capped_canons:
                    continue  # F1
                c2 = dict(c)
                c2["canonical"] = master
                legacy_rows.append(c2)
            else:
                # 非角色行（术语 / 判不出）→ 保守保留。
                legacy_rows.append(dict(c))

        # 3) 合并 + 去重（新轮优先）：顺序 [legacy_rows, migrated_rows, all_conflicts]，
        #    后写覆盖先写 → 新轮 values/resolved/reason 为准。
        dedup_map: dict[tuple, dict] = {}
        for c in legacy_rows + migrated_rows + list(all_conflicts):
            k = (str(c.get("canonical", "")), str(c.get("key", "")))
            dedup_map[k] = c
        canonical["conflicts"] = list(dedup_map.values())
        store.save_canonical(canonical)

        existing = analysis.get("characters")
        existing = existing if isinstance(existing, list) else []
        # 2026-10-22：接受合併時 merged["source"] 會正名回章源文字面 form
        # （_source_form_on_accept），此時 canon 產物的 source 可能與某既有
        # raw 行的 source 相同——需要 provenance 去重：本輪 merge 產物優先，
        # 不得產生同 source 重複記錄（歷史漂移行由 all_char_sources 過濾丟棄）。
        kept_char_rows: list[dict] = []
        canon_char_rows: list[dict] = []
        seen: set[str] = set()
        for c in existing:
            if not isinstance(c, dict) or not c.get("source"):
                continue
            src = c["source"]
            if src not in all_char_sources:
                continue
            seen.add(src)
            rec = merged_chars.get(src, c)
            # 過濾無 source 的空記錄（無證據且無抽樣的角色 merge 回傳 {}）。
            if isinstance(rec, dict) and rec.get("source"):
                kept_char_rows.append(rec)
        # R3：角色 bible 以 master 為單位（all_char_canons），非 raw source。
        for canon in sorted(all_char_canons - seen):
            rec = merged_chars.get(canon)
            if isinstance(rec, dict) and rec.get("source"):
                canon_char_rows.append(rec)
        # 同 source 去重保留最終 source 鍵：本輪 merge 產物（canon 行）優先覆蓋
        # 既有同 source 行（後寫覆蓋）。健康書 master==raw 字面 → 两表互斥，零變化。
        _char_by_source: dict[str, dict] = {}
        for rec in kept_char_rows + canon_char_rows:
            _char_by_source[str(rec["source"])] = rec
        new_chars = list(_char_by_source.values())

        analysis["characters"] = new_chars
        # R9：characters_digest 是 canon-keyed，save 時按 canon 成員過濾（非 raw source）。
        # 舊 bug：用 all_char_sources 過濾會靜默丟失 master 名不等於任何 raw source 的
        # canon 的 digest（7 個主角色在 full re-merge 後丟失 digest）。
        # R3 follow-up：fallback 的 canonical 不寫新 digest（保留舊 stored digest），
        # 使未變輸入重跑時 digest 仍不等 → 重試；只有成功 vote 才推進指紋。
        _char_fallback_set = set(char_fallbacks)
        analysis["characters_digest"] = {
            k: v
            for k, v in {**stored_digests, **needs_merge}.items()
            if k in all_char_canons and k not in _char_fallback_set | _capped_canons
        }
        # 保留抽样 seed（merge 后 characters 已是 merged bible，seed 另存供 digest 稳定）。
        analysis["sampling_characters"] = sampling_chars
        analysis["sampling_terms"] = sampling_terms
        analysis["terms"] = new_terms
        # R3 follow-up：fallback 術語保留舊 stored digest（terms_digest 已 pop 掉
        # fallback canon），使未變輸入重跑時 digest 仍不等 → 重試；只有成功 vote
        # 才推進指紋。
        analysis["terms_digest"] = {**stored_term_digests, **terms_digest}
        store.save_analysis(analysis)
        # R5 glossary 同步改為 seed_glossary(final=True) 後單一 checkpoint
        # （F2）：reconcile 內不再同步——逐章時 canonical 主列多未建，
        # 同步為空操作；final seed 後主列齊全再補 aliases ∪。
        return analysis, len(needs_merge) + term_merged

    def _finalize_style(
        self,
        store: RunStore,
        analysis: dict,
        loaded: dict,
        chapters: list,
        book_brief: str,
    ) -> bool:
        """终局风格投票 + digest 门控（design.md 3.3/3.4）。

        逐章 6 键（排除 meta 章）+ 抽样 6 键 + meta 排除集算 digest：
        命中 → 不重投、不 save、analysis.json 逐位元不变；变 → 1 次
        ``vote_merge_style`` 覆写 6 键 + style_guide + style_conflicts + style_digest。
        返回是否发生了写入。
        """
        chapter_values, meta_indices = self._gather_style_evidence(loaded, chapters)
        # 无风格证据且未初始化 → 不污染 analysis.json（保持既有逐位元不变契约）。
        if not any(chapter_values.values()) and "style_digest" not in analysis:
            return False
        # 采样快照：优先读已固化的 style_sampling（稳定引用），否则取当前 6 键
        # （首跑/老 analysis）。投票会覆写 analysis[6 键]，故必须快照以保证
        # digest 跨重跑稳定（design.md 3.4「证据不变重跑 → 零 LLM」）。
        snapshot = analysis.get("style_sampling")
        if not isinstance(snapshot, dict):
            snapshot = {k: analysis.get(k, "") for k in _STYLE_KEYS}
        style_digest = self._style_evidence_digest(chapter_values, snapshot, meta_indices)
        if analysis.get("style_digest") == style_digest:
            return False
        voted = self._runtime.analyzer.vote_merge_style(chapter_values, snapshot, book_brief)
        for k in _STYLE_KEYS:
            analysis[k] = voted.get(k, snapshot.get(k, ""))
        analysis["style_sampling"] = snapshot
        analysis["style_guide"] = voted.get("style_guide", "")
        analysis["style_conflicts"] = voted.get("style_conflicts", [])
        analysis["style_digest"] = style_digest
        store.save_analysis(analysis)
        return True

    def _narrative_source_corpus(self, loaded: dict, chapters: list) -> tuple[str, set[str]]:
        """叙事章语料（用于 purge 谓词）。

        返回 ``(narrative_text, narrative_term_sources)``：
        - ``narrative_text`` = 所有叙事章源文拼接（source 字面命中，如 ``全裸``）；
        - ``narrative_term_sources`` = 所有叙事章 ``chapter_analysis["terms"]`` 的 source 集合。
        """
        texts: list[str] = []
        term_srcs: set[str] = set()
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            if self._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）：其源文/术语不得进入叙事语料
            # 叙事章源文無條件進語料：即使未分析/中斷，亦避免合法 auto 術語被誤 purge
            texts.append("\n".join(s.source or "" for s in ch.text_segments))
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for t in ca.get("terms", []) or []:
                if isinstance(t, dict) and t.get("source"):
                    term_srcs.add(t["source"])
        return "\n".join(texts), term_srcs

    @staticmethod
    def _term_kept(source: str, narrative_text: str, narrative_term_srcs: set[str]) -> bool:
        """purge 谓词：术语 source 命中任一叙事章源文/证据则保留。"""
        if source in narrative_term_srcs:
            return True
        return source_matches_text(source, narrative_text)

    def _plan_meta_purge(
        self, store: RunStore, loaded: dict, chapters: list, analysis: dict
    ) -> dict:
        """规划元文本章 purge 四层（不落盘，供确认后执行）。

        谓词（design.md 3.2 / PRD 谓词验收）：仅由非叙事章贡献、且不命中任一
        叙事章源文/证据的术语删除；``全裸`` 等命中叙事源文者保留。
        """
        meta_indices: set[int] = set()
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if isinstance(ch, Chapter) and self._is_meta_chapter(ch):
                meta_indices.add(ci)
        narrative_text, narrative_term_srcs = self._narrative_source_corpus(loaded, chapters)

        meta_chapters_with_ca = [
            ci for ci in meta_indices
            if isinstance(loaded.get(ci), Chapter)
            and isinstance(loaded[ci].meta.get("chapter_analysis"), dict)
        ]
        # 第 3 层：analysis terms/sampling_terms/sampling_characters 中仅元文本证据。
        # 形状保全：terms 為 list；sampling_terms/sampling_characters 為 dict，
        # 迭代 .items() 以 key 為 source，保留 value 元資料。
        remove_terms: list[str] = []
        _LIST_BUCKETS = ("terms",)
        _DICT_BUCKETS = ("sampling_terms", "sampling_characters")
        for bucket in _LIST_BUCKETS:
            for t in analysis.get(bucket, []) or []:
                src = t.get("source") if isinstance(t, dict) else None
                if src and not self._term_kept(src, narrative_text, narrative_term_srcs):
                    remove_terms.append(src)
        for bucket in _DICT_BUCKETS:
            val = analysis.get(bucket)
            if isinstance(val, dict):
                for src, _dv in val.items():
                    if not self._term_kept(src, narrative_text, narrative_term_srcs):
                        remove_terms.append(src)
            elif isinstance(val, list):
                for t in val:
                    src = t.get("source") if isinstance(t, dict) else None
                    if src and not self._term_kept(src, narrative_text, narrative_term_srcs):
                        remove_terms.append(src)
        # 第 4 层：glossary.db provenance=auto 条目中仅元文本证据者。
        glossary_delete: list[str] = []
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for term in glossary.all_terms():
                    if term.provenance != "auto":
                        continue
                    if not self._term_kept(term.source, narrative_text, narrative_term_srcs):
                        glossary_delete.append(term.source)
            finally:
                glossary.close()
        except Exception:
            pass
        return {
            "meta_chapters_with_ca": sorted(meta_chapters_with_ca),
            "meta_ci": sorted(meta_indices),
            "analysis_terms_remove": sorted(set(remove_terms)),
            "glossary_delete": sorted(set(glossary_delete)),
        }

    def purge_meta_evidence(
        self,
        store: RunStore,
        loaded: dict,
        chapters: list,
        analysis: dict,
        *,
        confirmed: bool = False,
    ) -> dict:
        """元文本章存量 purge（四层）。

        ``confirmed=False`` → 仅返回 plan（AGENTS.md 硬门：删除清单先展示确认）。
        ``confirmed=True`` → 执行四层 purge 并落盘。
        """
        plan = self._plan_meta_purge(store, loaded, chapters, analysis)
        if not confirmed:
            return {"plan": plan, "applied": False}
        # 第 1 层：清 meta 章 chapter_analysis。
        for ci in plan["meta_chapters_with_ca"]:
            ch = loaded.get(ci)
            if isinstance(ch, Chapter):
                ch.meta["chapter_analysis"] = {}
                store.save_chapter(ch)
        # 第 2 层：从暂存移除 meta 章证据。
        for ci in plan["meta_ci"]:
            store.save_character_evidence(ci, [])
            store.save_term_evidence(ci, [])
        # 第 3 层：analysis terms/sampling_terms/sampling_characters。
        # 形状保全：list 桶用 list-comprehension；dict 桶用 dict-comprehension 保留 value。
        remove_set = set(plan["analysis_terms_remove"])

        def _kept(src: str) -> bool:
            return src not in remove_set

        for bucket in ("terms",):
            if bucket in analysis:
                analysis[bucket] = [
                    t for t in analysis[bucket]
                    if not (isinstance(t, dict) and t.get("source") in remove_set)
                ]
        for bucket in ("sampling_terms", "sampling_characters"):
            if bucket in analysis:
                val = analysis[bucket]
                if isinstance(val, dict):
                    analysis[bucket] = {
                        src: dv for src, dv in val.items()
                        if _kept(src)
                    }
                elif isinstance(val, list):
                    analysis[bucket] = [
                        t for t in val
                        if not (isinstance(t, dict) and t.get("source") in remove_set)
                    ]
        store.save_analysis(analysis)
        # 第 4 层：glossary.db 自动条目。
        if plan["glossary_delete"]:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for src in plan["glossary_delete"]:
                    glossary.delete_term(src)
            finally:
                glossary.close()
        return {"plan": plan, "applied": True}

    def _reduce_terms_v2(
        self,
        sampling_terms: dict[str, dict],
        term_evidence: dict[str, list[dict]],
        term_canon_map: dict[str, str],
        term_aliases: dict[str, list[str]],
        book_brief: str,
        stored_digests: dict[str, str] | None = None,
        existing_terms: list[dict] | None = None,
        store=None,
    ) -> tuple[list[dict], dict[str, str], int, bool]:
        """术语归并（R4）：多章出现术语走 vote_merge_term，单章直接收编。

        - 证据经 canonical 映射归一到 canonical source。
        - 多章出现（簇证据来自 ≥2 章）→ ``vote_merge_term``（strong，投票）。
        - 单章 → 纯 Python 收编（first-wins，零 LLM）。
        - 返回 (merged_terms, terms_digest, merged_count)。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        # 按 canonical 分组簇证据 + 章数。
        canon_evidence: dict[str, list[dict]] = {}
        canon_chapters: dict[str, set[int]] = {}
        for raw, evs in term_evidence.items():
            canon = term_canon_map.get(raw, raw)
            bucket = canon_evidence.setdefault(canon, [])
            chapters = canon_chapters.setdefault(canon, set())
            for e in evs:
                bucket.append(e)
                fc = e.get("first_chapter")
                if isinstance(fc, int):
                    chapters.add(fc)
        all_canons = set(term_canon_map.values()) | set(canon_evidence)

        merged: dict[str, dict] = {}
        merged_count = 0
        term_digests: dict[str, str] = {}
        term_backfilled = False
        # B2（2026-10-21）：existing entry 索引（回填 / 封頂共用）。
        existing_by_source = {
            str(t["source"]): t
            for t in (existing_terms or [])
            if isinstance(t, dict) and t.get("source")
        }
        # R3 follow-up：記錄 fallback 的術語 canonical（錯形 / source 不符），
        # 這些 canonical 不寫新 digest（保留舊 stored digest），重跑可重試。
        term_fallbacks: list[str] = []
        # M3（2026-10-22）：多章術語候選收錄——loop 內只收錄，loop 後按
        # bible.term_merge_batch_size（預設 20）切批合併；=0 走既有單詞路徑。
        voting_items: list[tuple[str, dict, list[dict], list[str], int]] = []
        for canon in sorted(all_canons):
            evidence = canon_evidence.get(canon, [])
            sampling_entry = sampling_terms.get(canon, {})
            if not sampling_entry:
                for raw in term_canon_map:
                    if term_canon_map[raw] == canon and raw in sampling_terms:
                        sampling_entry = sampling_terms[raw]
                        break
            # per-canonical digest（含 aliases，使 alias 编辑触发重 merge）。
            _digest_input = []
            if sampling_entry:
                _digest_input.append(sampling_entry)
            _digest_input.extend(evidence)
            _digest_input.append({"__aliases__": sorted(term_aliases.get(canon, []))})
            digest = self._evidence_digest(_digest_input)
            term_digests[canon] = digest
            prev = (stored_digests or {}).get(canon)
            if prev == digest:
                # digest 命中：复用既有 merged 条目（不重投，零 LLM）。
                entry = existing_by_source.get(canon)
                if entry:
                    merged[canon] = entry
                    continue
                # A4（2026-10-21）：digest 命中但 existing_terms 缺该 entry
                # （上轮 crash 后 terms 与 digest 失步）→ 零 LLM 回填最小 entry，
                # 不重投 vote_merge_term（一次性自愈，之后收敛）。
                backfill = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
                backfill["source"] = canon
                if term_aliases.get(canon):
                    backfill["aliases"] = list(term_aliases[canon])
                backfill_first_chapter: int | None = None
                for e in ([sampling_entry] + evidence):
                    if not isinstance(e, dict):
                        continue
                    for k in ("target", "reading", "type"):
                        if k not in backfill and e.get(k):
                            backfill[k] = e.get(k)
                    fc = e.get("first_chapter")
                    if isinstance(fc, int):
                        backfill_first_chapter = (
                            fc if backfill_first_chapter is None
                            else min(backfill_first_chapter, fc)
                        )
                if backfill_first_chapter is not None:
                    backfill["first_chapter"] = backfill_first_chapter
                if backfill:
                    merged[canon] = backfill
                    term_backfilled = True
                if store is not None:
                    store.log_event("term_digest_entry_backfill", source=canon)
                continue
            if len(canon_chapters.get(canon, set())) >= 2 and evidence:
                # B2 封顶（2026-10-21）：证据 digest 未变且连续 ≥2 次归并失败 →
                # 复用既有 fallback entry，本轮不再重投 LLM（fail_digest == digest
                # 保证证据真变更时仍可重试；digest pop 的 R3 重试通道语义不变）。
                prev_entry = existing_by_source.get(canon)
                fail_streak = int(prev_entry.get("merge_fail_streak") or 0) if prev_entry else 0
                fail_digest = prev_entry.get("merge_fail_digest") if prev_entry else None
                if fail_streak >= 2 and fail_digest == digest and prev_entry:
                    merged[canon] = prev_entry
                    if store is not None:
                        store.log_event(
                            "bible_remerge_capped", kind="term", source=canon, streak=fail_streak
                        )
                    continue
                # M3（2026-10-22）：收錄多章術語候選，loop 後按
                # bible.term_merge_batch_size 切批改批合併（=0 時走既有單詞路徑）。
                voting_items.append(
                    (canon, sampling_entry, evidence, term_aliases.get(canon, []), fail_streak)
                )
                entry = None
            else:
                # 单章收编：first-wins + note 取较长者（旧 _reduce_terms 语义）。
                entry = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
                first_chapter: int | None = None
                for e in [sampling_entry] + evidence:
                    if not isinstance(e, dict):
                        continue
                    for k in ("source", "target", "reading", "type"):
                        if k not in entry and e.get(k):
                            entry[k] = e.get(k)
                    note = drop_unknown(e.get("note"))
                    if note is not None:
                        cur = entry.get("note")
                        if not cur or len(note) > len(cur):
                            entry["note"] = note
                    fc = e.get("first_chapter")
                    if isinstance(fc, int):
                        first_chapter = fc if first_chapter is None else min(first_chapter, fc)
                if first_chapter is not None:
                    entry["first_chapter"] = first_chapter
                if "aliases" not in entry and term_aliases.get(canon):
                    entry["aliases"] = list(term_aliases[canon])
            if entry:
                merged[canon] = entry
        # M3 術語批合併（2026-10-22 LLM 重複請求修復）：
        # - batch_size>0：10-20 詞/請求；批內缺項/壞 JSON/source 不符的詞 →
        #   既有單詞路徑 salvage（不連坐，記 term_batch_fallback 事件）。
        # - batch_size=0：完全走既有單詞路徑（回退開關，行為等價）。
        # B2 fail_streak / R3 digest pop 語意不變（收尾 locus 仍在單詞路徑）。
        batch_size = self._runtime.config.bible.term_merge_batch_size
        if batch_size > 0:
            for start in range(0, len(voting_items), batch_size):
                batch = voting_items[start:start + batch_size]
                items = [
                    {
                        "source": canon,
                        "sampling_entry": sampling_entry,
                        "term_evidence": evidence,
                        "aliases": aliases,
                    }
                    for canon, sampling_entry, evidence, aliases, _ in batch
                ]
                batch_results = self._runtime.analyzer.vote_merge_term_batch(
                    items, book_brief=book_brief, fallback_out=term_fallbacks
                )
                for (canon, sampling_entry, evidence, aliases, fail_streak), (entry, _conflicts) in zip(
                    batch, batch_results
                ):
                    if entry is None:
                        # 該詞缺項/壞 JSON/source 不符 → 既有單詞路徑（重試語意，記事件）
                        if store is not None:
                            store.log_event("term_batch_fallback", source=canon)
                        # batch 階段已將該詞加入 term_fallbacks；單詞重試成功（未再 append）
                        # 時移除該詞全部出現，使 B2/R3 語意與既有單詞路徑等價（成功不寫
                        # fail 字段、digest 保留寫入）；單詞路徑再失敗（有 append）則保留
                        # 全部出現（streak+1、digest 不寫，R3 重試通道不變）。
                        _was_fallback = canon in term_fallbacks
                        _fb_len_before = len(term_fallbacks)
                        entry, _conflicts = self._runtime.analyzer.vote_merge_term(
                            canon,
                            sampling_entry,
                            evidence,
                            aliases,
                            book_brief=book_brief,
                            fallback_out=term_fallbacks,
                        )
                        if _was_fallback and entry is not None and len(term_fallbacks) == _fb_len_before:
                            term_fallbacks[:] = [x for x in term_fallbacks if x != canon]
                    if canon in term_fallbacks:
                        entry["merge_fail_streak"] = fail_streak + 1
                        entry["merge_fail_digest"] = term_digests[canon]
                    else:
                        entry.pop("merge_fail_streak", None)
                        entry.pop("merge_fail_digest", None)
                    merged[canon] = entry
                    merged_count += 1
        else:
            # batch_size=0：完全走既有單詞路徑（回退開關）。
            for canon, sampling_entry, evidence, aliases, fail_streak in voting_items:
                entry, _conflicts = self._runtime.analyzer.vote_merge_term(
                    canon,
                    sampling_entry,
                    evidence,
                    aliases,
                    book_brief=book_brief,
                    fallback_out=term_fallbacks,
                )
                if canon in term_fallbacks:
                    entry["merge_fail_streak"] = fail_streak + 1
                    entry["merge_fail_digest"] = term_digests[canon]
                else:
                    entry.pop("merge_fail_streak", None)
                    entry.pop("merge_fail_digest", None)
                merged[canon] = entry
                merged_count += 1
        # R3 follow-up：fallback 術語不寫新 digest（保留舊 stored digest），重跑可重試。
        for canon in term_fallbacks:
            term_digests.pop(canon, None)
        order = [s for s in sampling_terms if s in merged] + sorted(
            set(merged) - set(sampling_terms)
        )
        result = [merged[s] for s in order]
        return result, term_digests, merged_count, term_backfilled, term_fallbacks

    def _glossary_aliases(self, store: RunStore) -> dict[str, list[str]]:
        """读 glossary.db 既有 aliases（R1 三源之一）。失败回退空 dict。"""
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                return {str(t.source): list(t.aliases) for t in glossary.all_terms() if t.aliases}
            finally:
                glossary.close()
        except Exception:
            return {}

    def _sync_glossary_aliases(
        self,
        store: RunStore,
        canonical: dict | None,
        new_terms: list[dict] | None = None,
        *,
        drop_speech_marks: bool = False,
        analysis: dict | None = None,
    ) -> None:
        """R5 glossary 同步：canonical 主条目 upsert aliases（∪ canonical aliases）。

        - **不删被并入行**（terms_in 按 source+aliases 匹配，删行丢正文命中）。
        - 不覆写既有 target（sacrosanct）；target 冲突记 term_conflicts。
        - 独立译法行（柊木さん→柊木小姐）保留。
        - ``drop_speech_marks=True``（R6）：口癖/敬語主條目（俺/君/ちゃん 等）
          不同步為獨立行（既有行保留）。
        - ``analysis``（R3）：角色 aliases 來源；提供時角色同步讀
          ``analysis.json["characters"]``（SSOT），未提供退化讀
          ``canonical.json["characters"]``（舊書相容）。
        """
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                if analysis is not None:
                    # R3：角色 aliases 從 analysis.json 讀（master → 記錄 aliases）。
                    char_alias_source = {
                        master: {"aliases": [a for a in (rec.get("aliases") or []) if isinstance(a, str)]}
                        for master, rec in character_identity.load_character_index(analysis).items()
                    }
                else:
                    char_alias_source = (canonical or {}).get("characters") or {}
                for canon, aliases in char_alias_source.items():
                    if not isinstance(aliases, dict) or not aliases.get("aliases"):
                        continue
                    if drop_speech_marks and is_speech_mark(str(canon)):
                        continue  # R6：口癖/敬語主條目不同步為獨立行
                    existing = glossary.get_term(str(canon))
                    if existing is None:
                        continue
                    merged_aliases = sorted(set(existing.aliases) | set(aliases["aliases"]))
                    if set(existing.aliases) == set(merged_aliases):
                        continue
                    new_term = GlossaryTerm(
                        source=existing.source,
                        target=existing.target,
                        reading=existing.reading,
                        type=existing.type,
                        type_secondary=existing.type_secondary,
                        gender=existing.gender,
                        aliases=merged_aliases,
                        first_chapter=existing.first_chapter,
                        note=existing.note,
                        status=existing.status,
                    )
                    try:
                        validated = glossary.validate_term_input(new_term, origin="manual")
                        glossary.upsert_term(validated, chapter=existing.first_chapter)
                    except ValueError:
                        continue
                # 术语 aliases 同步 + target 冲突记 term_conflicts（R5）。
                merged_by_source = {
                    str(t.get("source")): t for t in (new_terms or []) if isinstance(t, dict)
                }
                for canon, entry in ((canonical or {}).get("terms") or {}).items():
                    if not isinstance(entry, dict) or not entry.get("aliases"):
                        continue
                    if drop_speech_marks and is_speech_mark(str(canon)):
                        continue  # R6：口癖/敬語主條目不同步為獨立行
                    existing = glossary.get_term(str(canon))
                    if existing is None:
                        # 主条目不在 glossary → 保留独立译法行，不擅自插入。
                        continue
                    merged = merged_by_source.get(str(canon))
                    merged_aliases = sorted(set(existing.aliases) | set(entry["aliases"]))
                    _mt = merged.get("target") if isinstance(merged, dict) else None
                    proposed_target = _mt if isinstance(_mt, str) and _mt else existing.target
                    _mr = merged.get("reading") if isinstance(merged, dict) else None
                    _reading = _mr if isinstance(_mr, str) and _mr else existing.reading
                    _mty = merged.get("type") if isinstance(merged, dict) else None
                    _type = _mty if isinstance(_mty, str) and _mty else existing.type
                    new_term = GlossaryTerm(
                        source=existing.source,
                        target=proposed_target,  # 与 existing.target 不同 → upsert_term 记 term_conflicts（sacrosanct 不覆写）
                        reading=_reading,
                        type=_type,
                        type_secondary=existing.type_secondary,
                        gender=existing.gender,
                        aliases=merged_aliases,
                        first_chapter=existing.first_chapter,
                        note=existing.note,
                        status=existing.status,
                    )
                    try:
                        validated = glossary.validate_term_input(new_term, origin="manual")
                        glossary.upsert_term(validated, chapter=existing.first_chapter)
                    except ValueError:
                        continue
            finally:
                glossary.close()
        except Exception:
            return

    @staticmethod
    def _is_meta_chapter(ch: Chapter) -> bool:
        """元文本章判定（SSOT，所有消费者只读此结果）。

        - 主信号：源文字符数 < 1000（实证：meta 最长 225 chars，叙事最短
          4704 chars，间隔清晰；design.md 3.2）。
        - 兜底签名：首 3 段命中出版字段（著者/発行/Cover Illustration/
          電子版発行）。
        - **禁止 `^【` 签名**：真实叙事章首段全为「【第一章…】」标题格式
          （Oracle 审查实证），`^【` 会误杀全部叙事章。
        """
        if not isinstance(ch, Chapter):
            return True
        total = sum(len(s.source or "") for s in ch.text_segments)
        if total < 1000:
            return True
        heads = [s.source or "" for s in ch.text_segments[:3]]
        import re as _re

        if any(_re.search(r"著者|発行|Cover Illustration|電子版発行", h) for h in heads):
            return True
        return False

    @staticmethod
    def _collect_style_notes(loaded: dict, chapters: list) -> list[str]:
        """纯 Python 聚合逐章 style_note（维持现状：去重、保序）。"""
        notes: list[str] = []
        seen: set[str] = set()
        all_meta = bool(chapters) and all(
            (ch := loaded.get(c.get("index", i))) is not None
            and UnderstandingService._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ch = loaded.get(c.get("index", i))
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and UnderstandingService._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            note = str(ca.get("style_note") or "").strip()
            if note and note not in seen:
                seen.add(note)
                notes.append(note)
        return notes

    @staticmethod
    def _gather_style_evidence(loaded: dict, chapters: list) -> tuple[dict[str, list[str]], set[int]]:
        """从 narrative 章 ``chapter_analysis`` 收集逐章 6 风格键值（排除 meta 章）。

        返回 ``(chapter_values, meta_indices)``：``chapter_values`` 为每键的值列表，
        ``meta_indices`` 为被排除的元文本章序号集合（参与 digest）。
        """
        chapter_values: dict[str, list[str]] = {k: [] for k in _STYLE_KEYS}
        meta_indices: set[int] = set()
        all_meta = bool(chapters) and all(
            (ch := loaded.get(c.get("index", i))) is not None
            and UnderstandingService._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and UnderstandingService._is_meta_chapter(ch):
                meta_indices.add(ci)
                continue
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for k in _STYLE_KEYS:
                v = ca.get(k)
                if isinstance(v, str) and v.strip():
                    chapter_values[k].append(v.strip())
        return chapter_values, meta_indices

    @staticmethod
    def _style_evidence_digest(
        chapter_values: dict[str, list[str]],
        sampling: dict[str, str],
        meta_indices: set[int],
    ) -> str:
        """风格证据 digest = hash(逐章 6 键 + 抽样 6 键 + meta 排除集)。

        证据不变 → 同值；任一变化（含 meta 排除集）→ 异值（触发重投）。
        """
        payload = {
            "cv": {k: chapter_values.get(k, []) for k in _STYLE_KEYS},
            "sp": {k: sampling.get(k, "") for k in _STYLE_KEYS},
            "meta": sorted(meta_indices),
        }
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

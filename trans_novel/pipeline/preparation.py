"""准备服务：状态定位、输入解析、语言检测、初始化事务、风格分析与全书理解预扫。

负责：
  * 状态目录定位、输入解析、PDF 转换缓存、源文件哈希校验、语言检测；
  * 初始化事务（begin_initialization → chapters/analysis/glossary/context →
    最后原子写入 initialized manifest → finish_initialization）；
  * 风格分析、初始术语、RollingContext 与全书理解预扫（逐章梗概 + 全书概览）。
样本选择属于准备阶段；语言归一化由同级的 language.py 提供，供本服务与 Runtime
共同复用。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TYPE_CHECKING, Any

from ..agents.character_norm import (
    build_canonical_index,
    chapter_presence,
    normalize_state_keys,
)
from ..agents.prompts import DIGEST_STATE_MAX_CHARS
from ..glossary.store import GlossaryStore
from ..ingest.epub_reader import peek_epub_title
from ..ingest.models import Chapter
from ..ingest.segmenter import load_document
from ..nlp import (
    MANUAL_DICT_FILE,
    NER_BLACKLIST_FILE,
    HanLPRunner,
    UnsupportedLanguageError,
    analyzer_id_for,
    load_manual_dicts,
    load_ner_blacklist,
    ner_blacklist_identity_suffix,
    ner_entities_from_csv,
    read_ner_candidates_csv,
    resolve_dict_state,
    reviewed_surfaces,
    reviewed_surfaces_from_csv,
    split_lexical_evidence,
)
from .context import RollingContext
from .language import normalize_lang
from .runstore import RunStore, slugify
from .understanding import UnderstandingRunOptions, UnderstandingService

if TYPE_CHECKING:
    from .runtime import PipelineRuntime

ProgressFn = Callable[[int, int, str], None]

# R-18 樣章取樣（2026-10-31）：位置抽樣（1／中／尾）會漏掉全書性描寫最密的章，
# 而 R-18 世界觀（公開全裸、群交常態、體位與淫語習慣）往往只在那些章出現。
# 用**確定性關鍵詞密度**挑第 4 個樣章——零 LLM、不隨機、可重現。
_R18_TERMS = (
    "セックス", "エッチ", "チンポ", "ちんぽ", "おまんこ", "まんこ", "フェラ", "手コキ",
    "中出し", "射精", "ザーメン", "精液", "乳首", "クリトリス", "クリ", "挿入", "抜く",
    "イく", "イッた", "絶頂", "ヌルヌル", "ぐちゅ", "ぱんぱん", "腰振", "騎乗位",
    "バック", "正常位", "全裸", "裸", "群交", "乱交", "公開", "見られ",
)


def _r18_score(text: str) -> int:
    """粗略的 R-18 密度分數（確定性、零 LLM）：關鍵詞出現次數。"""
    return sum(text.count(term) for term in _R18_TERMS)


def _top_r18_indices(texts: list[str], used: set[int], count: int = 3) -> list[int]:
    """回傳 R-18 密度最高的前 N 章索引（排除已取樣章、排除零命中）。

    確定性排序：分數降冪、同分以章序升冪（可重現，不受 dict/set 順序影響）。
    """
    scored = sorted(
        ((_r18_score(t), i) for i, t in enumerate(texts) if i not in used),
        key=lambda pair: (-pair[0], pair[1]),
    )
    return [idx for score, idx in scored if score > 0][:count]


class PreparationService:
    """准备阶段的领域服务：定位/解析/初始化/全书理解。"""

    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime
        # 全书理解入口（v0.4 style layer，merge-v04-commands B3）：默认指向
        # UnderstandingService.build（逐章证据 + 圣经归并）；仍可注入替换，
        # 置 None 时回退本服务内置的轻量预扫实现（ensure_understanding 尾段）。
        self.understanding_fn: Callable | None = UnderstandingService(runtime).build

    # ── 定位与续跑 ────────────────────────────────────────────────────────
    def locate_existing(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """定位输入文件对应的既有状态，不创建或初始化新的翻译任务。

        PDF 的状态目录直接取自文件名，因此可在调用 MinerU 前完成检查；EPUB 只读
        OPF 取书名，不走全本 ingest（全本解析会对每个物理资源做一次 annotate，专为
        定位目录多付这个成本没有必要，而且后面回填导出时还会重新 annotate 一遍）。其它
        格式仍需本地解析书名来得到与 prepare 相同的状态目录。
        """
        ext = os.path.splitext(input_path)[1].lower()
        if ext == ".pdf":
            title = os.path.splitext(os.path.basename(input_path))[0]
        elif ext == ".epub":
            if progress:
                progress(0, 0, "查找翻译进度…")
            title = peek_epub_title(input_path)
        else:
            if progress:
                progress(0, 0, "查找翻译进度…")
            doc = load_document(
                input_path,
                self._runtime.config.source_lang,
                self._runtime.config.target_lang,
                split_segments=self._runtime.config.segment.max_chars_per_segment,
            )
            title = doc.title

        store = RunStore(
            os.path.join(self._runtime.config.state_dir, slugify(title)),
            create=False,
        )
        if not store.exists():
            raise ValueError("尚无翻译进度。请先运行 translate。")
        self._runtime.ensure_store_source(store, input_path)
        self._runtime.bind_llm_events(store)
        self._runtime.attach_metrics_store(store)
        return store

    def prepare(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """解析输入并定位状态目录；首次运行时在书级锁内完成初始化。

        PDF 的状态目录可直接由文件名确定，因此续跑时先检查 manifest，
        避免重新调用外部转换服务；首次转换产生的 HTML 缓存在该状态目录中。
        """
        if os.path.splitext(input_path)[1].lower() == ".pdf":
            # PDF 的书名固定取文件名，首次解析前即可确定状态目录。
            pdf_title = os.path.splitext(os.path.basename(input_path))[0]
            run_dir = os.path.join(self._runtime.config.state_dir, slugify(pdf_title))
            store = RunStore(run_dir)
            self._runtime.bind_llm_events(store)
            self._runtime.attach_metrics_store(store)
            with store.lock():
                if store.exists():
                    self._runtime.ensure_store_source(store, input_path)
                    store.log_event(
                        "run_resumed",
                        input_path=input_path,
                        run_dir=store.run_dir,
                    )
                    return store
                if progress:
                    progress(0, 0, "解析文档…")
                source_hash = self._runtime.initial_source_md5(input_path)
                # 转换失败也要留下同源初始化标记，确保重试保留失败运行账本。
                store.begin_initialization(source_hash)
                doc = load_document(
                    input_path,
                    self._runtime.config.source_lang,
                    self._runtime.config.target_lang,
                    split_segments=self._runtime.config.segment.max_chars_per_segment,
                    cache_dir=store.source_dir,
                    source_hash=source_hash,
                )
                if self._runtime.source_md5(input_path) != source_hash:
                    raise ValueError("PDF 在解析期间发生变化；请确认文件稳定后重试。")
                return self._prepare_locked(
                    doc,
                    store,
                    input_path,
                    progress,
                    source_hash=source_hash,
                )

        if progress:
            progress(0, 0, "解析文档…")
        source_hash = self._runtime.initial_source_md5(input_path)
        # 超长段按句拆分（max_chars_per_segment），续段标 cont 供回填并回
        doc = load_document(
            input_path,
            self._runtime.config.source_lang,
            self._runtime.config.target_lang,
            split_segments=self._runtime.config.segment.max_chars_per_segment,
        )
        if self._runtime.source_md5(input_path) != source_hash:
            raise ValueError("源文件在解析期间发生变化；请确认文件稳定后重试。")
        run_dir = os.path.join(self._runtime.config.state_dir, slugify(doc.title))
        store = RunStore(run_dir)
        self._runtime.bind_llm_events(store)
        self._runtime.attach_metrics_store(store)
        with store.lock():
            return self._prepare_locked(
                doc,
                store,
                input_path,
                progress,
                source_hash=source_hash,
            )

    def _prepare_locked(
        self,
        doc,
        store: RunStore,
        input_path: str,
        progress: ProgressFn | None,
        *,
        source_hash: str | None = None,
    ) -> RunStore:
        """恢复已有状态；新运行分阶段写入，并以 manifest 原子提交完成标志。"""
        if store.exists():
            self._runtime.ensure_store_source(store, input_path)
            store.log_event("run_resumed", input_path=input_path, run_dir=store.run_dir)
            return store  # 已有进度 → 直接续跑，不重置（语言在 run() 里按 manifest 应用）

        initialization_hash = source_hash or self._runtime.source_md5(input_path)
        store.begin_initialization(initialization_hash)

        # 新建：auto 时只使用模型检测主要语言；失败则要求用户显式指定。
        if self._runtime.config.source_lang in ("auto", "", None):
            if progress:
                progress(0, 0, "识别语言…")
            detected = self.detect_language_ai(doc)
            if not detected:
                store.log_event("language_detection_failed", source_lang=doc.source_lang)
                raise RuntimeError(
                    "自动识别源语言失败：请检查模型配置，或在 config.yaml 的 "
                    "language.source 指定 ISO 639-1 语言代码（如 ja/en/ko/ru/fr/de/es）。"
                )
            doc.source_lang = detected
            store.log_event("language_detected", source_lang=doc.source_lang)
        self._runtime.apply_language(doc.source_lang)

        manifest = store.stage_document(
            doc,
            source_hash=initialization_hash,
        )
        glossary = GlossaryStore(store.glossary_path)
        try:
            if progress:
                progress(0, 0, "分析全书风格…")
            sample = self.sample_text(doc)
            analysis = self._runtime.analyzer.analyze(sample) if sample else {}
            if analysis:
                self._runtime.analyzer.seed_glossary(glossary, analysis)
            store.save_analysis(analysis)
            store.log_event("analysis_saved", has_analysis=bool(analysis))
            store.save_context(
                RollingContext(
                    max_recent_keep=max(
                        40,
                        self._runtime.config.pipeline.rolling_context_segments,
                    )
                ).to_dict()
            )

            # manifest 是初始化完成标志，必须最后原子落盘。
            manifest["initialized"] = True
            store.save_manifest(manifest)
            store.finish_initialization()
            store.log_event(
                "run_initialized",
                input_path=input_path,
                run_dir=store.run_dir,
                title=doc.title,
                fmt=doc.fmt,
                source_lang=doc.source_lang,
                target_lang=doc.target_lang,
                chapters=len(doc.chapters),
                config={
                    "review": self._runtime.config.pipeline.review,
                    "polish": self._runtime.config.pipeline.polish,
                    "book_understanding": self._runtime.config.pipeline.book_understanding,
                    "review_concurrency": self._runtime.config.pipeline.review_concurrency,
                    "review_output_retries": (self._runtime.config.pipeline.review_output_retries),
                },
            )
        finally:
            glossary.close()
        return store

    def activate(self, store: RunStore) -> dict[str, Any]:
        """恢复 manifest 语言并同步给全部 Agent，返回该 manifest。"""
        manifest = store.load_manifest()
        self._runtime.apply_manifest_languages(manifest)
        return manifest

    def detect_language_ai(self, doc) -> str:
        """用模型检测正文主要语言，返回 ISO 代码（如 ja/en/ru）。失败返回空串。"""
        # labeled=False：纯源文样本，防多点采样的中文标签污染语言检测
        sample = self.sample_text(doc, labeled=False)[:1500]
        if not sample.strip():
            return ""
        system = (
            "你是语言识别器。判断给定文本的主要自然语言，"
            '仅输出 JSON：{"language":"<ISO 639-1 两字母代码，如 ja/en/ru/ko/fr/de/zh>"}。'
            "无法判断时 language 置为空字符串。"
        )
        try:
            data = self._runtime.client.complete_json(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": sample},
                ],
                tier="cheap",
                stage="language_detect",
            )
            code = (data.get("language") if isinstance(data, dict) else "") or ""
            return normalize_lang(str(code))
        except Exception:  # noqa: BLE001 - provider errors mean detection failed
            return ""

    @staticmethod
    def sample_text(doc, *, labeled: bool = True) -> str:
        """取风格分析样章。

        - labeled=True（风格分析）：多点采样（开头/中部/结尾各一段，带中文标注），
          优先用内联标注后的 ``source_annotated``（F2 意图），回退原始 ``source``。
        - labeled=False（语言检测）：必须基于纯 ``source``，禁止混入标注标签。

        章过滤改用 ``UnderstandingService._is_meta_chapter`` SSOT（F1）：元文本章
        （<1000 字或首 3 段命中出版字段）不入样；全书皆 meta 时回退为「不排除」
        （对齐 ``_map_chapter_evidence._all_meta`` 兜底语义）。取样点（开头/中部/结尾）
        作用在过滤后的章序列上；短书 dedup、2800 字窗口、全 meta 兜底拼接行为保持。
        """

        def _chapter_text(ch) -> str:
            if labeled:
                return "\n".join(s.eff for s in ch.text_segments)
            return "\n".join(s.source for s in ch.text_segments)

        chapters = doc.chapters
        # 全书皆 meta → 不排除（兜底）；否则排除 meta 章。
        all_meta = bool(chapters) and all(
            UnderstandingService._is_meta_chapter(ch) for ch in chapters
        )
        if all_meta:
            texts = [_chapter_text(ch) for ch in chapters]
        else:
            texts = [
                _chapter_text(ch)
                for ch in chapters
                if not UnderstandingService._is_meta_chapter(ch)
            ]
        if not texts:  # 兜底：全书都是短章
            if labeled:
                joined = "\n".join(s.eff for ch in chapters[:2] for s in ch.text_segments)
            else:
                joined = "\n".join(s.source for ch in chapters[:2] for s in ch.text_segments)
            return joined[:6000]
        if not labeled:
            return texts[0][:6000]
        picks = [
            (0, "开头样章"),
            (len(texts) // 2, "中部样章"),
            (len(texts) - 1, "结尾样章"),
        ]
        for n, idx in enumerate(_top_r18_indices(texts, {i for i, _ in picks}, 3), start=1):
            picks.append((idx, f"高密度R-18樣章{n}"))
        parts: list[str] = []
        seen: set[int] = set()
        for idx, tag in picks:
            if idx in seen:  # 短书（1-2 章）去重，不重复取同一章
                continue
            seen.add(idx)
            t = texts[idx]
            chunk = t[-2800:] if tag == "结尾样章" else t[:2800]
            parts.append(f"【{tag}】\n{chunk}")
        return "\n\n".join(parts)

    # ── 全书理解预扫（源文逐章梗概 + 全书概览）────────────────────────────
    def ensure_understanding(
        self,
        store: RunStore,
        progress: ProgressFn | None = None,
        options: UnderstandingRunOptions | None = None,
    ) -> str:
        """翻译前预扫源文：逐章梗概存入 chapter.meta，归并出全书概览存入 analysis。

        幂等、可续跑：已有梗概/概览则跳过。返回全书概览（注入各章翻译 prompt）。
        关闭 book_understanding 时直接返回空串。

        ``options``（``UnderstandingRunOptions``）控制 recovery 范围与 retry_empty_confirmed；
        ``translate``/``prepare`` 路徑不傳 options（保持 byte-identical）。

        P1：``options is None`` 时维持 2 参数调用 ``understanding_fn(store, progress)``；
        仅 ``options`` 非空才传第三参数——避免破坏注入的 2 参数 lambda（TypeError）。
        """
        if self.understanding_fn is not None:
            if options is None:
                return self.understanding_fn(store, progress)
            return self.understanding_fn(store, progress, options)
        if not self._runtime.config.pipeline.book_understanding:
            store.log_event("book_understanding_skipped", reason="disabled")
            return ""
        manifest = store.load_manifest()
        chapters = manifest.get("chapters", [])

        # 各章梗概相互独立 → 并行调用（LLM 调用进线程池；落盘全部在主线程，
        # 保持原子写不竞争，且逐章增量落盘、续跑粒度不变）。已有梗概的章跳过（幂等）。
        loaded = {
            c.get("index", i): store.load_chapter(c.get("index", i)) for i, c in enumerate(chapters)
        }
        todo = [
            (ci, "\n".join(s.source for s in ch.text_segments))
            for ci, ch in loaded.items()
            if not ch.meta.get("source_digest")
        ]
        if todo:
            store.log_event(
                "book_understanding_chapter_digest_started",
                chapters=[ci for ci, _ in todo],
                workers=max(1, self._runtime.config.pipeline.prescan_concurrency),
            )
            workers = max(1, self._runtime.config.pipeline.prescan_concurrency)
            if progress:
                progress(0, len(todo), "预扫章节梗概")
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {
                    ex.submit(self._runtime.synopsizer.digest_chapter, src): ci for ci, src in todo
                }
                for n_done, fut in enumerate(as_completed(futs), 1):
                    ci = futs[fut]
                    digest, state, state_over = fut.result()  # 失败时 _ask_json 已回退空 dict
                    loaded[ci].meta["source_digest"] = digest
                    if state:
                        # state key 正規化（10-29 state-key-canonicalization）：analysis
                        # 可能尚未齊 → 索引為空時原樣保留（安全回退）。
                        _idx = build_canonical_index(store.load_analysis() or {})
                        _pres = chapter_presence(
                            [{"meta": ch.meta} for ch in loaded.values()], _idx
                        )
                        if state_over:
                            store.log_event(
                                "digest_state_over_cap",
                                chapter=ci,
                                characters=state_over,
                                cap=DIGEST_STATE_MAX_CHARS,
                            )
                        state, _stats = normalize_state_keys(state, _idx, _pres)
                        loaded[ci].meta["source_state"] = state
                        store.log_event(
                            "source_state_keys_normalized",
                            chapter=ci,
                            kept=_stats["kept"],
                            renamed=_stats["renamed"],
                            dropped_bystander=_stats["dropped_bystander"],
                            dropped_unknown=_stats["dropped_unknown"],
                            dropped_names=_stats["dropped_names"],
                        )
                    store.save_chapter(loaded[ci])
                    store.log_event(
                        "book_understanding_chapter_digest_saved",
                        chapter=ci,
                        digest=loaded[ci].meta["source_digest"],
                    )
                    if progress:
                        progress(n_done, len(todo), "预扫章节梗概")

        # 按 manifest 章序组装（与并发完成顺序无关）
        digests = [
            loaded[c.get("index", i)].meta.get("source_digest", "") or ""
            for i, c in enumerate(chapters)
        ]

        analysis = store.load_analysis() or {}
        synopsis = analysis.get("book_synopsis", "")
        if not synopsis and any(d.strip() for d in digests):
            if progress:
                progress(0, 0, "生成全书概览…")
            synopsis = self._runtime.synopsizer.book_synopsis(
                digests,
                self._runtime.analyzer.style_brief(analysis),
            )
            analysis["book_synopsis"] = synopsis
            store.save_analysis(analysis)
            store.log_event("book_synopsis_saved", synopsis=synopsis)
        return synopsis

    # ── NLP 標註與詞彙證據（自 Orchestrator 遷移）──────────────────────────
    def resolve_ner_dict_state(self, store: RunStore):
        """T06 唯一注入 API：三通道白名單 + NER 黑名單合流 + 複合 identity。"""
        ner_dict_tags, tok_dict, pos_dict_tags, dict_identity = resolve_dict_state(
            store.nlp_corrections_path, store.run_dir
        )
        blacklist = load_ner_blacklist(os.path.join(store.run_dir, NER_BLACKLIST_FILE))
        blk_suffix = ner_blacklist_identity_suffix(blacklist)
        if blk_suffix:
            dict_identity = f"{dict_identity}{blk_suffix}" if dict_identity else blk_suffix[1:]
        return ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, blacklist

    def run_nlp_annotate(
        self,
        store: RunStore,
        chapters: list[Chapter],
        source_lang: str,
        progress: ProgressFn | None,
    ) -> None:
        """用 HanLP 逐章標註源文（tok/pos/ner）並落盤 nlp/ch{N}.nlp.json。"""
        try:
            ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, ner_blacklist = (
                self.resolve_ner_dict_state(store)
            )
            runner = HanLPRunner(
                source_lang,
                nlp_config=self._runtime.config.nlp,
                dict_identity=dict_identity,
                dict_tags=ner_dict_tags,
                tok_dict=tok_dict,
                pos_dict_tags=pos_dict_tags,
                ner_blacklist=ner_blacklist,
            )
            stats = runner.run_document(chapters, store, progress=progress)
        except UnsupportedLanguageError:
            store.log_event("nlp_parse_completed", chapters=0, skipped_lang=source_lang)
            return
        except (ImportError, OSError, RuntimeError) as error:
            store.log_event(
                "nlp_parse_skipped",
                source_lang=source_lang,
                error_type=type(error).__name__,
            )
            return
        except ValueError as error:
            store.log_event(
                "nlp_parse_skipped",
                source_lang=source_lang,
                error_type="ValueError",
                error=str(error),
            )
            raise
        store.log_event(
            "nlp_parse_completed",
            chapters=stats["chapters"],
            segments=stats["segments"],
        )

    def apply_nlp_annotate(
        self,
        store: RunStore,
        *,
        progress: ProgressFn | None = None,
    ) -> dict:
        """``prepare-nlp --apply``（A2）：只重標 manual dict 影響的章節。"""
        manual = load_manual_dicts(os.path.join(store.run_dir, MANUAL_DICT_FILE))
        surfaces = reviewed_surfaces(manual["ner"])
        if not surfaces:
            return {"affected": [], "surfaces": set()}
        manifest = store.load_manifest()
        affected: list[int] = []
        for item in manifest.get("chapters", []):
            ci = int(item["index"])
            try:
                chapter = store.load_chapter(ci)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if any(surface in seg.source for seg in chapter.segments for surface in surfaces):
                affected.append(ci)
        if not affected:
            return {"affected": [], "surfaces": surfaces}
        source_lang = manifest.get("source_lang") or self._runtime.config.source_lang
        chapters = [store.load_chapter(ci) for ci in affected]
        self.run_nlp_annotate(store, chapters, source_lang, progress)
        return {"affected": affected, "surfaces": surfaces}

    def load_lexical_evidence(
        self,
        store: RunStore,
        chapter: int,
        *,
        chapter_obj: Chapter | None = None,
    ) -> Any | None:
        """加載指定章節的 NLP 詞彙證據；缺文件/校驗不符返回 None。"""
        _, _, _, dict_identity, _ = self.resolve_ner_dict_state(store)
        aid = analyzer_id_for(
            self._runtime.config.source_lang, self._runtime.config.nlp, dict_identity=dict_identity
        )
        if not store.nlp_chapter_is_valid(chapter, analyzer_id=aid, chapter_obj=chapter_obj):
            return None
        nlp_data = store.load_nlp_chapter(chapter)
        if not isinstance(nlp_data, dict):
            return None
        lexical_evidence = nlp_data.get("lexical_evidence")
        if not isinstance(lexical_evidence, dict):
            return None
        _ = load_manual_dicts(os.path.join(store.run_dir, MANUAL_DICT_FILE))

        scope = self._runtime.config.pipeline.ner_scope
        csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
        rows = read_ner_candidates_csv(csv_path)

        entities = ner_entities_from_csv(rows, scope=scope, chapter=chapter)
        reviewed_set = reviewed_surfaces_from_csv(rows, scope=scope, chapter=chapter)

        if scope == "chapter" and entities["entities_reviewed"]:
            chapter_text = self._chapter_source_text(chapter_obj, store, chapter)
            kept = []
            for ent in entities["entities_reviewed"]:
                if ent["surface"] in chapter_text:
                    kept.append(ent)
                else:
                    logging.getLogger(__name__).warning(
                        "ner_candidates.csv 實體 %r 不在第 %d 章源文，視為 stale 跳過",
                        ent["surface"],
                        chapter,
                    )
            entities["entities_reviewed"] = kept

        nouns = split_lexical_evidence(lexical_evidence, reviewed_set)
        return {
            "entities_reviewed": entities["entities_reviewed"],
            "entities_noreview": entities["entities_noreview"],
            "nouns_reviewed": nouns["nouns_reviewed"],
            "nouns_noreview": nouns["nouns_noreview"],
        }

    @staticmethod
    def _chapter_source_text(
        chapter_obj: Chapter | None,
        store: RunStore,
        chapter: int,
    ) -> str:
        """章節源文拼接（chapter scope stale 校驗用）。"""
        if chapter_obj is None:
            try:
                chapter_obj = store.load_chapter(chapter)
            except (OSError, KeyError, TypeError, ValueError):
                return ""
        if not isinstance(chapter_obj, Chapter):
            return ""
        return "\n".join(s.source for s in chapter_obj.segments)

"""编排器：驱动全流程，章级状态机 + 断点续跑。

单章翻译流水线（章内批次**串行**，逐批刷新滚动上下文与术语快照；跨章亦串行传递梗概）：
  每批：渲染上下文（含前一批刚译出的译文）→ 翻译（对齐保证）→
        含注释逻辑段定稿并串行定位链接 → 术语/称呼/固定表达实时抽取入库 →
        立即供下一批参照。
  章末：其余段落标点规范化 → 全章术语兜底抽取 → 回译抽检 → 落盘标记 done。
翻译前先预扫源文建立全书理解（逐章梗概+全书概览，fast 档并行），作恒定前缀注入每章翻译。

全书翻译完成后，独立 Review 阶段使用最终术语库按章并行审校；候选问题进入
有界 Agent Loop 按需检索全书证据，跨块矛盾建议再统一仲裁。结果写入独立的
正式 Review 目录，不改正文；run_all 随后仍以正式章节执行一致性 QA、报告和导出。
进度回调 progress(done_segments, total_segments, label) 与 UI 无关，每批完成即触发。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from trans_novel.errors import error_record

from ..agents.analyzer import _STYLE_KEYS, Analyzer
from ..agents.annotation_aligner import (
    AnnotationAligner,
    AnnotationUnit,
    target_digest,
)
from ..agents.polisher import POLISH_MODES, Polisher, PolisherError
from ..agents.review_fixer import (
    ProvisionalPatch,
    ReviewFixer,
)
from ..agents.review_loop import (
    ReviewAgentLoop,
    ReviewConflictArbiter,
    apply_review_arbitrations,
    build_conflict_groups,
    normalize_review_issues,
)
from ..agents.reviewer import BackTranslator, Reviewer, ReviewOutputError
from ..agents.synopsis import Synopsizer
from ..agents.translator import Translator
from ..config import Config
from ..glossary.extractor import (
    GlossaryExtractor,
    TranslatedSegmentEvidence,
    render_nlp_annotations,
)
from ..glossary.store import GlossaryStore, GlossaryTerm, source_matches_text
from ..ingest.models import Chapter, Segment
from ..ingest.segmenter import batch_segments, load_document
from ..llm.base import LLMClient
from ..llm.errors import EmptyContentError
from ..llm.factory import build_client
from ..llm.usage import merge_usage_summaries, usage_delta
from ..nlp import (
    MANUAL_DICT_FILE,
    NER_BLACKLIST_FILE,
    HanLPRunner,
    UnsupportedLanguageError,
    analyzer_id_for,
    apply_pos_overlay,
    load_corrections,
    load_manual_dicts,
    load_ner_blacklist,
    ner_blacklist_identity_suffix,
    ner_entities_from_csv,
    nlp_digest_for,
    read_ner_candidates_csv,
    render_source_annotations,
    resolve_dict_state,
    reviewed_surfaces,
    reviewed_surfaces_from_csv,
    split_lexical_evidence,
)
from ..postprocess.punct import normalize_zh_segments
from .context import RollingContext
from .polish_run import PolishOutcome, PolishRunStore
from .review_evidence import BookEvidenceIndex
from .review_run import ReviewOutcome, ReviewRunStore
from .runstore import (
    STATUS_DONE,
    RunStore,
    content_digest,
    slugify,
)

ProgressFn = Callable[[int, int, str], None]


# 语言名/代码 → ISO 639-1 两字母代码（模型检测结果归一化）
_LANG_ALIASES = {
    "japanese": "ja",
    "日语": "ja",
    "日文": "ja",
    "jp": "ja",
    "jpn": "ja",
    "english": "en",
    "英语": "en",
    "英文": "en",
    "eng": "en",
    "russian": "ru",
    "俄语": "ru",
    "俄文": "ru",
    "rus": "ru",
    "chinese": "zh",
    "中文": "zh",
    "汉语": "zh",
    "zh-cn": "zh",
    "zho": "zh",
    "korean": "ko",
    "韩语": "ko",
    "韩文": "ko",
    "kor": "ko",
    "french": "fr",
    "法语": "fr",
    "法文": "fr",
    "german": "de",
    "德语": "de",
    "德文": "de",
    "spanish": "es",
    "西班牙语": "es",
    "西班牙文": "es",
    "italian": "it",
    "意大利语": "it",
    "意大利文": "it",
    "portuguese": "pt",
    "葡萄牙语": "pt",
    "葡萄牙文": "pt",
    "zh_TW": "zh_TW",
    "台灣中文": "zh_TW",
}


def _normalize_lang(code: str) -> str:
    """把模型返回的语言名或别名规整为 ISO 639-1 两字母代码。"""
    c = (code or "").strip().lower()
    if not c or c in {"auto", "unknown", "und", "uncertain", "mixed", "多语言", "未知"}:
        return ""
    if c in _LANG_ALIASES:
        return _LANG_ALIASES[c]
    return c[:2] if c[:2].isalpha() else ""


def _resume_batches(
    segments,
    max_chars: int,
    retainable: Callable[[Any], bool] | None = None,
) -> list[list]:
    """按字符预算分批后，再沿“已完成/待翻译”边界切开。

    用户调整批次预算时，新的批次可能同时包含已有译文和空译文。若直接重跑
    该混合批次会覆盖已确认内容；按完成状态分组可只补译缺失段。

    ``retainable`` 可选（T04 REDESIGN）：nlp_digest 机制下「完成」=
    target 非空 **且** 戳记匹配（digest_map 重算 == 存储值）；缺省 =
    仅 target 非空（既有行为，向后兼容）。
    """
    batches: list[list] = []
    for raw_batch in batch_segments(segments, max_chars):
        current: list = []
        current_done: bool | None = None
        for segment in raw_batch:
            done = (
                retainable(segment)
                if retainable is not None
                else bool(segment.target and segment.target.strip())
            )
            if current and done != current_done:
                batches.append(current)
                current = []
            current.append(segment)
            current_done = done
        if current:
            batches.append(current)
    return batches


@dataclass
class _BatchResult:
    targets: list[str]
    bt_samples: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _ReviewRoundResult:
    """一次全书影子译文 Review 及冲突仲裁后的确定性结果。"""

    issues: list[dict[str, Any]]
    pre_arbitration_issues: list[dict[str, Any]]
    arbitration_superseded: list[dict[str, Any]]
    conflict_groups: list[dict[str, Any]]
    residual_conflicts: list[dict[str, Any]]
    fallback_agent_count: int


def _review_overlay_digest(
    chapters,
    overrides: Mapping[tuple[int, int], str],
) -> str:
    """计算全书有效影子译文指纹，用于检测无进展与 A↔B 振荡。"""
    payload = [
        (
            chapter.index,
            text_index,
            overrides.get((chapter.index, text_index), segment.target or ""),
        )
        for chapter in chapters
        for text_index, segment in enumerate(chapter.text_segments)
    ]
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _review_net_changes(
    chapters,
    overrides: Mapping[tuple[int, int], str],
    patch_records: list[dict[str, Any]],
    active_patches: Mapping[tuple[int, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    """把多轮影子补丁折叠成每段一条的最终修改建议。"""
    baseline = {
        (chapter.index, text_index): segment.target or ""
        for chapter in chapters
        for text_index, segment in enumerate(chapter.text_segments)
    }
    issue_keys_by_location: dict[tuple[int, int], set[str]] = {}
    for patch in patch_records:
        chapter = patch.get("chapter")
        index = patch.get("index")
        if (
            not isinstance(chapter, int)
            or isinstance(chapter, bool)
            or not isinstance(index, int)
            or isinstance(index, bool)
            or patch.get("status") == "rejected_cycle"
        ):
            continue
        keys = issue_keys_by_location.setdefault((chapter, index), set())
        keys.update(str(key) for key in patch.get("issue_keys", []) if isinstance(key, str) and key)

    changes: list[dict[str, Any]] = []
    for location, suggested_target in sorted(overrides.items()):
        if baseline.get(location) == suggested_target:
            continue
        active = active_patches.get(location) or {}
        changes.append(
            {
                "chapter": location[0],
                "index": location[1],
                "suggested_target": suggested_target,
                "issue_keys": sorted(issue_keys_by_location.get(location, set())),
                "review_result": str(active.get("status") or "provisional"),
            }
        )
    return changes


def _review_public_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """裁剪内部审校字段，生成面向用户的稳定问题列表。"""
    public: dict[str, dict[str, Any]] = {}
    for issue in issues:
        issue_key = issue.get("issue_key")
        chapter = issue.get("chapter")
        index = issue.get("index")
        if (
            not isinstance(issue_key, str)
            or not issue_key
            or not isinstance(chapter, int)
            or isinstance(chapter, bool)
            or not isinstance(index, int)
            or isinstance(index, bool)
        ):
            continue
        public[issue_key] = {
            "issue_key": issue_key,
            "chapter": chapter,
            "index": index,
            "type": str(issue.get("type") or ""),
            "detail": str(issue.get("detail") or ""),
            "suggestion": str(issue.get("suggestion") or ""),
        }
    return sorted(
        public.values(),
        key=lambda issue: (issue["chapter"], issue["index"], issue["issue_key"]),
    )


def _review_conflict_records(
    groups: list[dict[str, Any]],
    arbitrations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """把冲突组及对应仲裁结果序列化为稳定的逐轮记录。"""
    return [
        {
            "conflict_id": group["conflict_id"],
            "consistency_key": group["consistency_key"],
            "issue_ids": [issue["issue_id"] for issue in group["issues"]],
            "proposals": [
                {
                    "issue_id": issue["issue_id"],
                    "chapter": issue["chapter"],
                    "index": issue["index"],
                    "proposed_value": issue["consistency"]["proposed_value"],
                }
                for issue in group["issues"]
            ],
            "arbitration": arbitration,
        }
        for group, arbitration in zip(groups, arbitrations)
    ]


def _review_unresolved_conflict_records(
    issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """从最终未解决问题重建冲突记录，避免被最后一轮空结果掩盖。"""
    groups = build_conflict_groups(issues)
    arbitrations: list[dict[str, Any]] = []
    for group in groups:
        issue_ids = [str(issue["issue_id"]) for issue in group["issues"]]
        annotations = [
            issue.get("arbitration")
            for issue in group["issues"]
            if isinstance(issue.get("arbitration"), dict)
        ]
        reasons = [
            str(annotation.get("reason", "")).strip()
            for annotation in annotations
            if str(annotation.get("reason", "")).strip()
        ]
        evidence_refs = sorted(
            {
                str(ref)
                for issue in group["issues"]
                for ref in issue.get("evidence_refs", [])
                if isinstance(ref, str) and ref
            }
        )
        arbitrations.append(
            {
                "conflict_id": group["conflict_id"],
                "consistency_key": group["consistency_key"],
                "issue_ids": issue_ids,
                "status": "unresolved",
                "recommended_value": "",
                "reason": reasons[-1] if reasons else "最终未解决问题仍包含互斥建议。",
                "supported_issue_ids": issue_ids,
                "rejected_issue_ids": [],
                "evidence_refs": evidence_refs,
            }
        )
    return _review_conflict_records(groups, arbitrations)


def _review_unresolved_fallback_count(issues: list[dict[str, Any]]) -> int:
    """统计最终未解决问题中仍由降级 Agent 产生的独立审校块。"""
    return len(
        {
            str(issue.get("_chunk_id") or issue.get("issue_key") or issue.get("issue_id"))
            for issue in issues
            if issue.get("agent_fallback")
        }
    )


# R6 口癖/敬語清單（drop_speech_marks=True 時過濾 canonical 主條目，不同步為
# glossary 獨立行）：代名詞（全等）+ 敬語後綴（含 人名+敬語，如 波多江くん）。
_SPEECH_MARK_PRONOUNS = frozenset(
    {"俺", "僕", "私", "君", "お前", "あたし", "わし", "自分", "拙者", "我輩", "うち"}
)
_SPEECH_MARK_SUFFIXES = ("さん", "くん", "ちゃん", "君", "様", "殿", "先生")


def _is_speech_mark(canon: str) -> bool:
    """判斷 canonical 主條目是否為口癖/敬語（R6）。"""
    return canon in _SPEECH_MARK_PRONOUNS or any(canon.endswith(s) for s in _SPEECH_MARK_SUFFIXES)


class Orchestrator:
    def __init__(self, config: Config, client: LLMClient | None = None):
        """初始化共享 LLM 客户端、用量检查点和各流水线 Agent。"""
        self.config = config
        self.client = client or build_client(config)
        # client 的统计是进程内累计；checkpoint 用于每次落盘时只提取新增部分。
        self._usage_checkpoint = self.client.usage_summary()
        self.analyzer = Analyzer(self.client, config)
        self.synopsizer = Synopsizer(self.client, config)
        self.translator = Translator(self.client, config)
        self.reviewer = Reviewer(self.client, config)
        self.backtrans = BackTranslator(self.client, config)
        self.polisher = Polisher(self.client, config)
        self.extractor = GlossaryExtractor(self.client, config)
        self.annotation_aligner = AnnotationAligner(self.client, config)

    def _bind_llm_events(self, store: RunStore) -> None:
        """把 provider 重试事件实时写入当前书籍的追加式事件日志。"""
        self.client.set_event_sink(store.log_event)
        # 让润色 Agent 知道书籍状态目录，以便把失败时的完整模型输出落盘排查。
        self.polisher.run_dir = store.run_dir

    def _punctuation_enabled(self) -> bool:
        """判断当前目标语言是否应启用中文标点规范化。"""
        target = (self.config.target_lang or "").lower().replace("_", "-")
        return self.config.punctuation_normalize and (target == "zh" or target.startswith("zh-"))

    def _resolve_ner_dict_state(
        self, store: RunStore
    ) -> tuple[
        dict[tuple[str, ...], tuple[str, ...]],
        dict[tuple[str, ...], list[str]],
        dict[tuple[str, ...], tuple[str, ...]],
        str,
        set[str],
    ]:
        """T06 唯一注入 API：三通道白名單 + NER 黑名單合流 + 複合 identity（端到端契約）。

        1. **載入 corrections**（``ner_dict_tags`` + ``pos``）→ HanLP API 層
           tuple dict（ledger 純函數）。
        2. **合併手動白名單** ``state/<book>/nlp_dict.manual.json``
           （Q7-B 單檔，三通道 ner/tok/pos；2026-08-17 遷移到 run_dir 根——
           ``nlp/`` 是產物目錄會被主上刪除，白名單是人工資產放根）——衝突
           規則 = **manual-over-generated**（人工白名單為最高權威）；Q9 已
           裁示舊 ``ner_dict_tags.manual.json`` 不併讀。
        3. **canonical sort 後 hash 產 dict identity**（identity 涵蓋三通道
           canonical bytes）；**全空 → ``("", ...)``**（不附 dict 段，
           與現況 byte 相同、向後相容，既有 sidecar 不失效）。
        4. **NER 黑名單**（``state/<book>/ner_blacklist.csv``，run_dir 根，
           與 ner_candidates.csv 同層）：blacklist canonical（sorted
           surfaces sha256）併入 dict_identity（``|blk:{sha256}`` 段）——
           blacklist 變 → identity 變 → analyzer_id 變 → sidecar 判無效
           重標註（冪等）。**空 blacklist → 不附加段**（與現況 byte 相同）。

        回傳 ``(ner_dict_tags, tok_dict, pos_dict_tags, dict_identity,
        ner_blacklist)``：ner_dict_tags 供 runner 注入
        ``pipe.tasks["ner/..."].dict_tags``；tok_dict 供 runner（per-phase
        ``dict_force`` / ja MTL 後處理）；pos_dict_tags 供 runner 注入
        ``pipe.tasks["pos/..."].dict_tags``；dict_identity 供 analyzer_id
        複合身分（runner + ``_load_lexical_evidence`` + ``_nlp_digest_map``
        + ``_load_overlay_annotations`` 四 consumer 共用）；ner_blacklist
        供 runner 注入 ``pipe.tasks["ner/..."].dict_blacklist``。

        **merge/identity 邏輯由 ledger 純函數 ``resolve_dict_state`` 所有**
        （見 :func:`trans_novel.nlp.ledger.resolve_dict_state`）；本方法
        是 store 介面的唯一注入入口（委託 store 路徑）。
        """
        ner_dict_tags, tok_dict, pos_dict_tags, dict_identity = resolve_dict_state(
            store.nlp_corrections_path, store.run_dir
        )
        blacklist = load_ner_blacklist(os.path.join(store.run_dir, NER_BLACKLIST_FILE))
        blk_suffix = ner_blacklist_identity_suffix(blacklist)
        if blk_suffix:
            # 非空 blacklist → 附加 |blk: 段（ledger 單一 owner 組裝）；
            # 無 dict 修正時不帶前導 pipe（與現況 byte 相同）。
            dict_identity = f"{dict_identity}{blk_suffix}" if dict_identity else blk_suffix[1:]
        return ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, blacklist

    def _load_lexical_evidence(
        self,
        store: RunStore,
        chapter: int,
        *,
        chapter_obj: Chapter | None = None,
    ) -> Any | None:
        """加载指定章节的 NLP 词汇证据；缺文件/校驗不符返回 None。

        委託 ``RunStore.nlp_chapter_is_valid`` 進行 sidecar 校驗（單一 SSOT）；
        校驗通過時回傳 ``lexical_evidence``，否則返回 None 使 extractor 退化為不注入。

        T06：analyzer_id 併入 dict identity（同一 identity 貫穿 runner 與
        三 consumer）——dict 變 → aid 變 → sidecar 判無效重標註。

        **A2（2026-08-16 主上裁示 A）**：回傳前拆四組
        ``entities/nouns × reviewed/noreview``（``split_lexical_evidence``
        ——reviewed 判定 = csv reviewed surface 集合；consumer 讀取時比對，
        **不寫回 nlp.json**）。extractor 只吃 ``*_reviewed``；``*_noreview``
        退待辦（``lexicon --side new``，2026-08-17 主上裁示 C）。

        **08-18-csv-glossary-ner（机制 B）**：reviewed 實體源改由
        ``ner_candidates.csv`` 直接驅動（不经 lexical_evidence 候选池，避免
        analyzer 重跑導致 csv surface 失配的 staleness trap）。nouns 仍走
        lexical_evidence（csv 無名詞通道）。``ner_scope`` 控制聚合範圍
        （``all``=全书 / ``chapter``=仅本章）；chapter scope 下 reviewed
        surface 必須出現於章節源文，否則視為 stale 跳過 + warning。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if not store.nlp_chapter_is_valid(chapter, analyzer_id=aid, chapter_obj=chapter_obj):
            return None
        nlp_data = store.load_nlp_chapter(chapter)
        if not isinstance(nlp_data, dict):
            return None
        lexical_evidence = nlp_data.get("lexical_evidence")
        if not isinstance(lexical_evidence, dict):
            return None
        # manual dict 仍保留（apply-nlp / HanLP dict_tags 路徑用），本管線不再依賴它。
        _ = load_manual_dicts(os.path.join(store.run_dir, MANUAL_DICT_FILE))

        scope = self.config.pipeline.ner_scope
        csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
        rows = read_ner_candidates_csv(csv_path)  # 缺文件 → []，實體空但名詞仍流

        entities = ner_entities_from_csv(rows, scope=scope, chapter=chapter)
        reviewed_set = reviewed_surfaces_from_csv(rows, scope=scope, chapter=chapter)

        # chapter scope：reviewed surface 必須出現於章節源文，否則 stale 跳過
        if scope == "chapter" and entities["entities_reviewed"]:
            chapter_text = self._chapter_source_text(chapter_obj, store, chapter)
            kept = []
            for ent in entities["entities_reviewed"]:
                if ent["surface"] in chapter_text:
                    kept.append(ent)
                else:
                    logging.getLogger(__name__).warning(
                        "ner_candidates.csv 實體 %r 不在第 %d 章源文，視為 stale 跳過（不注入 extractor prompt）",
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
        """章節源文拼接（chapter scope stale 校驗用）。

        ``chapter_obj`` 優先；為 None 時從 store 載入（``_load_lexical_evidence``
        呼叫方多已傳入，避免重複 IO）。
        """
        if chapter_obj is None:
            try:
                chapter_obj = store.load_chapter(chapter)
            except (OSError, KeyError, TypeError, ValueError):
                return ""
        if not isinstance(chapter_obj, Chapter):
            return ""
        return "\n".join(s.source for s in chapter_obj.segments)

    def _nlp_digest_map(self, store: RunStore, chapter: Chapter) -> dict[int, str] | None:
        """计算一章的 per-stance 翻译输入戳记（segment.index → nlp_digest）。

        T04 REDESIGN（prd 契约 6）：``nlp_digest[i] = sha256(analyzer_id +
        overlay 后标注[i-N..i])``，N = ``pipeline.rolling_context_segments``
        （既有 config，默认 6）。窗口含自己 + 前 N 段标注——标注第 k 段变
        → digest[k..k+N] 变、digest[k-1] 不变（只 +N 语意，主上裁示）。

        overlay 输入使用 ``apply_pos_overlay``（refine.py 的
        既有纯函数）：POS corrections 变 → overlay 变 → digest 变 → 重译窗口。
        NER 不走 overlay；其修正已由 T06 的 HanLP ``dict_tags`` 重跑写入 raw
        sidecar，进而通过 sidecar 的 ``ner`` 数据参与戳记计算。

        回传 None = 本章无有效 sidecar（digest 机制不启动，沿用 target
        续跑既有行为——无 NLP 标注的书不因此重翻；无 digest 是「既有退化」）。
        修正档损坏（SSOT 破坏）→ 抛出 ValueError（沿 ledger 严格校验契约，
        不静默降级为无 digest——静默会保留忽略 corrections 的旧译文）。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if aid is None:
            return None
        if not store.nlp_chapter_is_valid(chapter.index, analyzer_id=aid, chapter_obj=chapter):
            return None
        sidecar = store.load_nlp_chapter(chapter.index)
        if not isinstance(sidecar, dict):
            return None
        text_segs = chapter.text_segments
        corrections = load_corrections(store.nlp_corrections_path)
        # REDESIGN 契约：overlay 只消费 POS（`corrections["pos"]`，T05 结构 B）。
        # NER 修正属于 HanLP dict_tags 通道，已在 prepare-nlp 重跑时写入 raw
        # sidecar；不得在消费端再次覆盖（契约 3，无 NER overlay）。
        overlay = apply_pos_overlay(
            sidecar,
            corrections,
            threshold=self.config.nlp.confidence_upper,
            text_segment_indices=[s.index for s in text_segs],
        )
        rows_by_index = {seg.get("index"): seg for seg in (overlay.get("segments") or [])}
        rows = [
            {
                "tok": (rows_by_index.get(s.index) or {}).get("tok") or [],
                "pos": (rows_by_index.get(s.index) or {}).get("pos") or [],
                "ner": (rows_by_index.get(s.index) or {}).get("ner") or [],
            }
            for s in text_segs
        ]
        n = max(0, int(self.config.pipeline.rolling_context_segments))
        digest_map: dict[int, str] = {}
        for pos, seg in enumerate(text_segs):
            digest = nlp_digest_for(aid, rows, pos, n)
            if digest is not None:
                digest_map[seg.index] = digest
        return digest_map

    def _load_overlay_annotations(
        self,
        store: RunStore,
        ci: int,
        *,
        chapter_obj: Chapter | None = None,
    ) -> list[dict] | None:
        """載入 overlay 後 sidecar segments（僅 POS，NER 已 dict 修正落 sidecar）。

        沿 ``_load_lexical_evidence`` 模式：``nlp_chapter_is_valid`` 校驗 →
        ``load_nlp_chapter`` → ``apply_pos_overlay``（REDESIGN：只套 POS）→
        回傳 overlay 後 segments 列表。無 sidecar / 無效 / 不支援語言 → None。

        回傳 ``list[dict]``（未 render），供 per-batch ``render_source_annotations``
        過濾使用——標注僅含批次段落，避免 prompt 過長或段落對應混淆。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if aid is None:
            return None
        if not store.nlp_chapter_is_valid(ci, analyzer_id=aid, chapter_obj=chapter_obj):
            return None
        sidecar = store.load_nlp_chapter(ci)
        if not isinstance(sidecar, dict):
            return None
        chapter = chapter_obj or store.load_chapter(ci)
        text_segs = chapter.text_segments
        corrections = load_corrections(store.nlp_corrections_path)
        overlay = apply_pos_overlay(
            sidecar,
            corrections,
            threshold=self.config.nlp.confidence_upper,
            text_segment_indices=[s.index for s in text_segs],
        )
        return overlay.get("segments") or []

    def _flush_usage(self, store: RunStore, *, scope: str) -> dict[str, Any]:
        """把当前 client 尚未落盘的用量增量合并到本书 usage.json。"""
        current = self.client.usage_summary()
        increment = usage_delta(current, self._usage_checkpoint)
        self._usage_checkpoint = current
        accumulated = store.load_usage() or {
            "totals": {},
            "by_tier": {},
            "by_stage": {},
        }
        if not increment["totals"]["calls"]:
            return merge_usage_summaries(accumulated, increment)
        cumulative = merge_usage_summaries(accumulated, increment)
        store.save_usage(cumulative)
        store.log_event(
            "usage_summary",
            scope=scope,
            increment=increment,
            cumulative=cumulative,
        )
        return cumulative

    # ── 语言解析 ────────────────────────────────────────────────────────────
    def _apply_language(self, lang: str) -> None:
        """把解析出的源语言应用到 config 与各 agent（auto 检测后调用）。"""
        resolved = lang or self.config.source_lang
        source = _normalize_lang(resolved)
        raw_target = self.config.target_lang
        if raw_target and raw_target.strip().lower().replace("_", "-") == "zh-tw":
            target = raw_target.strip()  # zh_TW 例外：保留區域標記，避免與 zh 誤判相同
        else:
            target = _normalize_lang(raw_target)
        if source and target and source == target:
            raise ValueError(
                f"源语言与目标语言相同（{source}），无需翻译；"
                "请修改 config.yaml 中的 language.source 或 language.target。"
            )
        self.config.source_lang = resolved
        for ag in (
            self.analyzer,
            self.synopsizer,
            self.translator,
            self.reviewer,
            self.backtrans,
            self.polisher,
            self.extractor,
            self.annotation_aligner,
        ):
            ag.src = resolved

    # ── 准备 / 续跑入口 ──────────────────────────────────────────────────
    def _locate_existing_store(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """定位输入文件对应的既有状态，不创建或初始化新的翻译任务。

        PDF 的状态目录直接取自文件名，因此可在调用 MinerU 前完成检查；其它
        格式仍需本地解析书名来得到与 ``prepare`` 相同的状态目录。
        """
        if os.path.splitext(input_path)[1].lower() == ".pdf":
            title = os.path.splitext(os.path.basename(input_path))[0]
        else:
            if progress:
                progress(0, 0, "查找翻译进度…")
            doc = load_document(
                input_path,
                self.config.source_lang,
                self.config.target_lang,
                split_segments=self.config.segment.max_chars_per_segment,
            )
            title = doc.title

        store = RunStore(
            os.path.join(self.config.state_dir, slugify(title)),
            create=False,
        )
        if not store.exists():
            raise ValueError("尚无翻译进度。请先运行 translate。")
        self._bind_llm_events(store)
        return store

    def prepare(
        self,
        input_path: str,
        *,
        nlp: bool = False,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """解析输入并定位状态目录；首次运行时在书级锁内完成初始化。

        PDF 的状态目录可直接由文件名确定，因此续跑时先检查 manifest，
        避免重新调用外部转换服务；首次转换产生的 HTML 缓存在该状态目录中。

        ``nlp=True`` 時在初始化完成後用 HanLP 逐章標註源文（tok/pos/ner），
        供術語抽取與 review 參考；續跑（已有 manifest）時若 nlp 檔缺失或
        過期，會補跑缺失章節（已存在且校驗通過者跳過）。
        """
        if os.path.splitext(input_path)[1].lower() == ".pdf":
            # PDF 的书名固定取文件名，首次解析前即可确定状态目录。
            pdf_title = os.path.splitext(os.path.basename(input_path))[0]
            run_dir = os.path.join(self.config.state_dir, slugify(pdf_title))
            store = RunStore(run_dir)
            self._bind_llm_events(store)
            with store.lock():
                if store.exists():
                    store.log_event(
                        "run_resumed",
                        input_path=input_path,
                        run_dir=store.run_dir,
                    )
                    if nlp:
                        # PDF 續跑時 doc 尚未載入：從 manifest + chapters/ 重建。
                        manifest = store.load_manifest()
                        source_lang = manifest.get("source_lang") or self.config.source_lang
                        self._run_nlp_annotate(store, store.load_chapters(), source_lang, progress)
                    return store
                if progress:
                    progress(0, 0, "解析文档…")
                doc = load_document(
                    input_path,
                    self.config.source_lang,
                    self.config.target_lang,
                    split_segments=self.config.segment.max_chars_per_segment,
                    cache_dir=store.source_dir,
                )
                return self._prepare_locked(doc, store, input_path, progress, nlp=nlp)

        if progress:
            progress(0, 0, "解析文档…")
        # 超长段按句拆分（max_chars_per_segment），续段标 cont 供回填并回
        doc = load_document(
            input_path,
            self.config.source_lang,
            self.config.target_lang,
            split_segments=self.config.segment.max_chars_per_segment,
        )
        run_dir = os.path.join(self.config.state_dir, slugify(doc.title))
        store = RunStore(run_dir)
        self._bind_llm_events(store)
        with store.lock():
            return self._prepare_locked(doc, store, input_path, progress, nlp=nlp)

    def _prepare_locked(
        self,
        doc,
        store: RunStore,
        input_path: str,
        progress: ProgressFn | None,
        *,
        nlp: bool = False,
    ) -> RunStore:
        """恢复已有状态；新运行分阶段写入，并以 manifest 原子提交完成标志。"""
        if store.exists():
            store.log_event("run_resumed", input_path=input_path, run_dir=store.run_dir)
            if nlp:
                # 續跑以 manifest 的已解析語言為準；config 可能仍為 auto。
                doc.source_lang = store.load_manifest().get("source_lang") or doc.source_lang
                self._run_nlp_annotate(store, doc.chapters, doc.source_lang, progress)
            return store  # 已有进度 → 直接续跑，不重置（语言在 run() 里按 manifest 应用）

        # 新建：auto 时只使用模型检测主要语言；失败则要求用户显式指定。
        if self.config.source_lang in ("auto", "", None):
            if progress:
                progress(0, 0, "识别语言…")
            detected = self._detect_language_ai(doc)
            if not detected:
                store.log_event("language_detection_failed", source_lang=doc.source_lang)
                raise RuntimeError(
                    "自动识别源语言失败：请检查模型配置，或在 config.yaml 的 "
                    "language.source 指定 ISO 639-1 语言代码（如 ja/en/ko/ru/fr/de/es）。"
                )
            doc.source_lang = detected
            store.log_event("language_detected", source_lang=doc.source_lang)
        self._apply_language(doc.source_lang)

        manifest = store.stage_document(doc)
        glossary = GlossaryStore(store.glossary_path)
        try:
            if progress:
                progress(0, 0, "分析全书风格…")
            sample = self._sample_text(doc)
            analysis = self.analyzer.analyze(sample) if sample else {}
            if analysis:
                self.analyzer.seed_glossary(glossary, analysis)
            store.save_analysis(analysis)
            store.log_event("analysis_saved", has_analysis=bool(analysis))
            store.save_context(
                RollingContext(
                    max_recent_keep=max(40, self.config.pipeline.rolling_context_segments)
                ).to_dict()
            )

            # manifest 是初始化完成标志，必须最后原子落盘。
            manifest["initialized"] = True
            store.save_manifest(manifest)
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
                    "review": self.config.pipeline.review,
                    "polish": self.config.pipeline.polish,
                    "backtranslate_sample": self.config.pipeline.backtranslate_sample,
                    "consistency_qa": self.config.pipeline.consistency_qa,
                    "book_understanding": self.config.pipeline.book_understanding,
                    "review_concurrency": self.config.pipeline.review_concurrency,
                    "review_output_retries": (self.config.pipeline.review_output_retries),
                },
            )
        finally:
            glossary.close()
        if nlp:
            self._run_nlp_annotate(store, doc.chapters, doc.source_lang, progress)
        return store

    def _run_nlp_annotate(
        self,
        store: RunStore,
        chapters: list[Chapter],
        source_lang: str,
        progress: ProgressFn | None,
    ) -> None:
        """用 HanLP 逐章標註源文（tok/pos/ner）並落盤 nlp/ch{N}.nlp.json。

        不支援語言或缺依賴時記錄事件並跳過（不失敗）：nlp 檔案缺失時，
        translate 階段的 extractor 自動退化為不注入（見 _extract_batch_glossary）。

        ``chapters`` = 本次要標註的章節（呼叫方決定範圍；續跑補缺 / 增量
        apply 只傳需要重標的章）；``run_document`` 內部再以
        analyzer_id/source_digest 校驗雙重保險（已有效 sidecar 跳過）。
        """
        try:
            ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, ner_blacklist = (
                self._resolve_ner_dict_state(store)
            )
            runner = HanLPRunner(
                source_lang,
                nlp_config=self.config.nlp,
                dict_identity=dict_identity,
                dict_tags=ner_dict_tags,
                tok_dict=tok_dict,
                pos_dict_tags=pos_dict_tags,
                ner_blacklist=ner_blacklist,
            )
            stats = runner.run_document(chapters, store, progress=progress)
        except UnsupportedLanguageError:
            store.log_event(
                "nlp_parse_completed",
                chapters=0,
                skipped_lang=source_lang,
            )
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
        """``prepare-nlp --apply``（A2）：只重標 manual dict 影響的章節。

        完整 workflow（workflow 收斂重構，行為不變）：
        1. 載入並嚴格驗證 manual dict（``nlp_dict.manual.json``，畸形檔 →
           當下 ValueError，不延遲到注入才炸）；
        2. ``reviewed_surfaces`` 算 ner 條目的 surface 集合；空 → 不重標；
        3. manifest chapters 逐章在**原始正文**（chapters/*.json source）
           grep surface（主上定案 2026-08-16「by grep term over orig text」）
           → 命中 = affected；未命中章跳過（沒命中就不需要）；
        4. 無命中 → 不重標；
        5. 有命中 → ``_run_nlp_annotate`` 只重標命中章——dict_tags 注入沿用
           ``_resolve_ner_dict_state``（manual dict 變 → dict_identity 變 →
           analyzer_id 變 → sidecar 判無效重標註 → NER 修正落 sidecar）。

        回傳 ``{"affected": list[int], "surfaces": set[str]}`` 供 CLI 依
        affected/surfaces 分支列印（「無 ner 條目」「未命中」「命中 N 章」）。
        """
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
        source_lang = manifest.get("source_lang") or self.config.source_lang
        chapters = [store.load_chapter(ci) for ci in affected]
        self._run_nlp_annotate(store, chapters, source_lang, progress)
        return {"affected": affected, "surfaces": surfaces}

    def _detect_language_ai(self, doc) -> str:
        """用模型检测正文主要语言，返回 ISO 代码（如 ja/en/ru）。失败返回空串。"""
        # labeled=False：纯源文样本，防多点采样的中文标签污染语言检测
        sample = self._sample_text(doc, labeled=False)[:1500]
        if not sample.strip():
            return ""
        system = (
            "你是语言识别器。判断给定文本的主要自然语言，"
            '仅输出 JSON：{"language":"<ISO 639-1 两字母代码，如 ja/en/ru/ko/fr/de/zh>"}。'
            "无法判断时 language 置为空字符串。"
        )
        try:
            data = self.client.complete_json(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": sample},
                ],
                tier="cheap",
                stage="language_detect",
            )
            code = (data.get("language") if isinstance(data, dict) else "") or ""
            return _normalize_lang(str(code))
        except Exception:  # noqa: BLE001 - provider errors mean detection failed
            return ""

    @staticmethod
    def _sample_text(doc, *, labeled: bool = True) -> str:
        """取风格分析样章。

        - labeled=True（风格分析）：多点采样（开头/中部/结尾各一段，带中文标注），
          让分析覆盖全书风格全貌；优先用内联标注后的 ``source_annotated``（F2 意图），
          回退原始 ``source``，保留实体标注供风格分析参考。
        - labeled=False（语言检测）：必须基于纯 ``source``，禁止混入 ``<X-NER>`` /
          ``<PERSON:...>`` 等标注标签（否则语言检测契约被违背），故只取 ``s.source``。
        """
        if labeled:
            # F2：样章优先用内联标注后的 source_annotated，回退原始 source。
            texts = [
                "\n".join(s.source_annotated or s.source for s in ch.text_segments)
                for ch in doc.chapters
            ]
        else:
            # 语言检测用纯源文，不能混入中文标注标签。
            texts = ["\n".join(s.source for s in ch.text_segments) for ch in doc.chapters]
        texts = [t for t in texts if len(t) > 200]
        if not texts:  # 兜底：全书都是短章
            if labeled:
                joined = "\n".join(
                    s.source_annotated or s.source
                    for ch in doc.chapters[:2]
                    for s in ch.text_segments
                )
            else:
                joined = "\n".join(s.source for ch in doc.chapters[:2] for s in ch.text_segments)
            return joined[:6000]
        if not labeled:
            return texts[0][:6000]
        picks = [
            (0, "开头样章"),
            (len(texts) // 2, "中部样章"),
            (len(texts) - 1, "结尾样章"),
        ]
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

    def run(
        self,
        input_path: str,
        *,
        only_chapter: int | None = None,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """准备运行状态并在书级锁内翻译待处理章节。"""
        store = self.prepare(input_path, progress=progress)
        with store.lock():
            return self._run_locked(store, only_chapter=only_chapter, progress=progress)

    def prepare_for_translation(
        self,
        input_path: str,
        *,
        nlp: bool = False,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """完成全部译前准备并停止，不翻译正文。

        包括文档解析、语言识别、风格/初始术语分析，以及配置开启时的
        逐章预扫和全书概览。所有阶段均可续跑，再次调用会复用已落盘结果。
        ``nlp=True`` 时透传给 ``prepare`` 执行 HanLP 源文標註。
        """
        store = self.prepare(input_path, nlp=nlp, progress=progress)
        with store.lock():
            manifest = store.load_manifest()
            self._apply_language(manifest.get("source_lang") or self.config.source_lang)
            try:
                self._build_understanding(store, progress=progress)
                store.log_event(
                    "translation_prepared",
                    input_path=input_path,
                    book_understanding=self.config.pipeline.book_understanding,
                )
            finally:
                self._flush_usage(store, scope="prepare")
        return store

    def _run_locked(
        self,
        store: RunStore,
        *,
        only_chapter: int | None,
        progress: ProgressFn | None,
    ) -> RunStore:
        """恢复语言和上下文，依次翻译章节并持续保存用量与进度。"""
        manifest = store.load_manifest()
        self._apply_language(manifest.get("source_lang") or self.config.source_lang)
        chapter_indices = {chapter.get("index") for chapter in manifest.get("chapters", [])}
        if only_chapter is not None and only_chapter not in chapter_indices:
            available = sorted(index for index in chapter_indices if isinstance(index, int))
            valid_range = f"0–{available[-1]}" if available else "无可翻译章节"
            raise ValueError(f"章节编号 {only_chapter} 不存在；可用范围：{valid_range}")
        glossary = GlossaryStore(store.glossary_path)
        context = RollingContext.from_dict(
            store.load_context() or {},
            min_recent_keep=max(40, self.config.pipeline.rolling_context_segments),
        )
        # 翻译前预扫源文，建立全书理解（幂等、可续跑）；全书概览注入每章翻译。
        # 终局归并在 _build_understanding 内完成，故 style 需在其后重读 analysis，
        # 并附加 merged rich 角色圣经作为角色一致性 side-info（Q3=rich）。
        book_synopsis = self._build_understanding(store, progress=progress)
        analysis = store.load_analysis() or {}
        style = self.analyzer.style_brief(analysis)
        rich_bible = self.analyzer.rich_bible_brief(analysis)
        if rich_bible:
            style = (style + "\n\n" + rich_bible) if style else rich_bible

        if only_chapter is not None:
            targets = [only_chapter]
            progress_chapters = targets
        else:
            targets = store.pending_chapters()
            progress_chapters = [chapter["index"] for chapter in manifest.get("chapters", [])]

        total, done = self._progress_counts(store, progress_chapters)
        translation_history, source_corpus = self._load_translation_inputs(store)
        store.log_event(
            "translate_run_started",
            only_chapter=only_chapter,
            chapters=targets,
            total_segments=total,
        )
        try:
            for ci in targets:
                done = self._translate_chapter(
                    ci,
                    store,
                    glossary,
                    context,
                    style,
                    book_synopsis,
                    translation_history=translation_history,
                    source_corpus=source_corpus,
                    progress=progress,
                    done=done,
                    total=total,
                )
                store.save_context(context.to_dict())
                self._flush_usage(store, scope="chapter")
            # 全书译完后翻译各章标题和目录项（书名保持原文，借术语表保持专名一致）
            if not store.pending_chapters():
                self._translate_titles(store, glossary, progress=progress)
        finally:
            glossary.close()
            self._flush_usage(store, scope="translate")
        if progress and total:
            progress(total, total, "翻译完成")
        store.log_event("translate_run_finished", total_segments=total)
        return store

    @staticmethod
    def _load_translation_inputs(
        store: RunStore,
    ) -> tuple[dict[tuple[int, int], TranslatedSegmentEvidence], str]:
        """一次读取章节，重建历史译文索引并拼接完整源文。"""
        history: dict[tuple[int, int], TranslatedSegmentEvidence] = {}
        source_parts: list[str] = []
        manifest = store.load_manifest()
        chapter_indices = sorted(
            chapter["index"]
            for chapter in manifest.get("chapters", [])
            if isinstance(chapter.get("index"), int)
        )
        for chapter_index in chapter_indices:
            chapter = store.load_chapter(chapter_index)
            for segment_index, segment in enumerate(chapter.text_segments):
                source_parts.append(segment.source)
                target = (segment.target or "").strip()
                if not target:
                    continue
                history[(chapter_index, segment_index)] = TranslatedSegmentEvidence(
                    chapter=chapter_index,
                    segment=segment_index,
                    source=segment.source,
                    target=target,
                )
        return history, "\n".join(source_parts)

    @staticmethod
    def _update_translation_history(
        history: dict[tuple[int, int], TranslatedSegmentEvidence],
        chapter: int,
        start_index: int,
        segments,
    ) -> None:
        """把一批最新原译文写入内存位置索引。"""
        for offset, segment in enumerate(segments):
            target = (segment.target or "").strip()
            if not target:
                continue
            segment_index = start_index + offset
            history[(chapter, segment_index)] = TranslatedSegmentEvidence(
                chapter=chapter,
                segment=segment_index,
                source=segment.source,
                target=target,
            )

    def _progress_counts(self, store: RunStore, chapter_indices: list[int]) -> tuple[int, int]:
        """按全书批次检查点计算进度，续跑从已有译文数量开始显示。

        只有整批译文齐全时才计入 done；不完整批次会整体重跑，提前计入其中
        个别已有段会导致完成数重复累加。
        """
        total = 0
        done = 0
        for ci in chapter_indices:
            segments = store.load_chapter(ci).text_segments
            total += len(segments)
            for batch in _resume_batches(segments, self.config.segment.max_chars_per_batch):
                if all(segment.target and segment.target.strip() for segment in batch):
                    done += len(batch)
        return total, done

    # ── 全书理解预扫（逐章证据 map + 书级 scope reduce + 全书概览）─────────────
    def _build_understanding(self, store: RunStore, progress: ProgressFn | None = None) -> str:
        """翻译前预扫源文：逐章证据（digest + chapter_analysis）存入 chapter.meta，
        终局归并出全书 rich 角色圣经/术语存入 analysis。

        幂等、可续跑：已有证据的章跳过（不重复消费 LLM）；终局归并由 digest 驱动，
        证据不变 → 不重跑 LLM merge、analysis.json 逐位元不变。返回全书概览
        （注入各章翻译 prompt）。关闭 book_understanding 时直接返回空串。
        """
        if not self.config.pipeline.book_understanding:
            store.log_event("book_understanding_skipped", reason="disabled")
            return ""
        manifest = store.load_manifest()
        chapters = manifest.get("chapters", [])

        loaded = {
            c.get("index", i): store.load_chapter(c.get("index", i)) for i, c in enumerate(chapters)
        }
        # 逐章 map（循序 + 全回馈 + 逐章暂存）：digest(fast) 落 meta["source_digest"]
        # （既有稳定字段，不动），scope(cheap) 落 meta["chapter_analysis"]（幂等标记）。
        self._map_chapter_evidence(loaded, chapters, store, progress)
        # 老书迁移：已有 chapter_analysis 但无暂存文件 → 从 chapter_analysis 建暂存。
        self._migrate_staging_if_needed(store, loaded, chapters)

        analysis = store.load_analysis() or {}
        book_brief = self.analyzer.style_brief(analysis)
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
                self.analyzer.seed_glossary(glossary, analysis, final=True)
            finally:
                glossary.close()
            # R5 最終同步（F2）：seed 後 canonical 主列齊全，單一 checkpoint
            # 補 aliases ∪（保留被併入行，不覆寫既有 target，R6 過濾口癖/敬語）。
            self._sync_glossary_aliases(
                store,
                store.load_canonical(),
                analysis.get("terms"),
                drop_speech_marks=self.config.canonical.drop_speech_marks,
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
            synopsis = self.synopsizer.book_synopsis(digests, self.analyzer.style_brief(analysis))
            analysis["book_synopsis"] = synopsis
            store.save_analysis(analysis)
            store.log_event("book_synopsis_saved", synopsis=synopsis)
        return synopsis

    def _map_chapter_evidence(
        self,
        loaded: dict,
        chapters: list,
        store: RunStore,
        progress: ProgressFn | None = None,
    ) -> None:
        """逐章 map（循序，无并行）：同一 pass 产出 digest(fast) + scope(cheap)。

        digest 落 ``meta["source_digest"]``（既有稳定字段），scope 落
        ``meta["chapter_analysis"]``（幂等标记）。每章分析输入 = book_brief +
        累积 merged {character/term}（纯 Python derive，丢「不明」/空值，全回馈）；
        每章完 cheap 累积并入 character.json/term.json 暂存（零 LLM），原子写。
        缺 chapter_analysis 的章循序补跑。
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
        todo: list[tuple[int, str, bool]] = []
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            if not all_meta and self._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）
            ca = ch.meta.get("chapter_analysis")
            if isinstance(ca, dict) and all(k in ca for k in _STYLE_KEYS):
                continue  # 已有完整分析（含 6 风格键）→ 跳过（幂等）
            src = "\n".join(s.source_annotated or s.source for s in ch.text_segments)
            need_digest = not (ch.meta.get("source_digest") or "")
            todo.append((ci, src, need_digest))
        if not todo:
            return
        analysis = store.load_analysis() or {}
        book_brief = self.analyzer.style_brief(analysis)
        store.log_event(
            "book_understanding_chapter_analysis_started",
            chapters=[ci for ci, _, _ in todo],
        )
        if progress:
            progress(0, len(todo), "预扫章节证据")
        for n_done, (ci, src, need_digest) in enumerate(todo, 1):
            # 全回馈：当前累积 merged {character/term}（纯 Python derive，零 LLM）。
            known_context = self._render_accumulated(store)
            digest = self.synopsizer.digest_chapter(src) if need_digest else ""
            scope = self.analyzer.analyze_chapter(src, book_brief, known_context=known_context)
            if digest:
                loaded[ci].meta["source_digest"] = digest
            loaded[ci].meta["chapter_analysis"] = {
                "characters": scope.get("characters", []),
                "terms": scope.get("terms", []),
                "style_note": scope.get("style_note", ""),
                **{k: scope.get(k, "") for k in _STYLE_KEYS},
            }
            store.save_chapter(loaded[ci])
            # cheap 累积并入暂存（零 LLM），原子写。
            store.save_character_evidence(ci, scope.get("characters", []))
            store.save_term_evidence(ci, scope.get("terms", []))
            # 逐章后增量归并新 source / 证据变化 source 回 bible（digest 门控，零全量重 merge）。
            self._incremental_reconcile(store, book_brief)
            store.log_event(
                "book_understanding_chapter_analysis_saved",
                chapter=ci,
                characters=len(scope.get("characters", [])),
                terms=len(scope.get("terms", [])),
            )
            if progress:
                progress(n_done, len(todo), "预扫章节证据")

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
                    name = c.get("target") or c.get("source") or ""
                    g = f"，{c.get('gender')}" if c.get("gender") else ""
                    alias = c.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {name}({c.get('source', '')}{g}){alias_txt}")
            if bible_terms:
                lines.append("术语：")
                for t in bible_terms:
                    if not isinstance(t, dict):
                        continue
                    alias = t.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {t.get('target', '')}({t.get('source', '')}){alias_txt}")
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
                name = c.get("target") or c.get("source") or ""
                g = f"，{c.get('gender')}" if c.get("gender") else ""
                lines.append(f"  - {name}({c.get('source', '')}{g})")
        if terms:
            lines.append("术语：")
            for t in terms:
                lines.append(f"  - {t.get('target', '')}({t.get('source', '')})")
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
            ),
        )
        terms = collect(term_data, ("source", "target", "reading", "type"), ("note",))
        return chars, terms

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

    @staticmethod
    def _evidence_digest(entries: list) -> str:
        """对证据条目列表做确定性 hash（sort_keys + 紧凑分隔符，逐位元稳定）。"""
        canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _build_canonical_maps(
        canonical: dict | None,
    ) -> tuple[
        dict[str, str],
        dict[str, list[str]],
        dict[str, str],
        dict[str, list[str]],
    ]:
        """从 canonical 映射构建 raw→canonical 索引 + 簇 aliases（純函數，R1）。

        返回 (char_canon_map, char_aliases, term_canon_map, term_aliases)；
        僅含 canonical 條目本身與其 aliases（未映射 source 的自為 canonical
        由調用方依證據集合補齊）。
        """
        char_canon_map: dict[str, str] = {}
        char_aliases: dict[str, list[str]] = {}
        term_canon_map: dict[str, str] = {}
        term_aliases: dict[str, list[str]] = {}
        for group, canon_map, aliases in (
            ("characters", char_canon_map, char_aliases),
            ("terms", term_canon_map, term_aliases),
        ):
            for canon, entry in ((canonical or {}).get(group) or {}).items():
                if not isinstance(entry, dict):
                    continue
                al = [a for a in entry.get("aliases", []) if isinstance(a, str)]
                aliases[str(canon)] = al
                canon_map[str(canon)] = str(canon)
                for a in al:
                    canon_map[a] = str(canon)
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
        - conflict 落点（Q-G）：角色 → canonical.json["conflicts"]；术语 →
          term_conflicts（glossary 同步时记录）。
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
                for c in self.analyzer.dict_items(analysis.get("characters"))
                if isinstance(c, dict) and c.get("source")
            }
        sampling_terms = analysis.get("sampling_terms")
        if not isinstance(sampling_terms, dict):
            sampling_terms = {
                str(t.get("source")): t
                for t in self.analyzer.dict_items(analysis.get("terms"))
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

        def _mapped_sources(canon: dict | None) -> set[str]:
            mapped: set[str] = set()
            if not isinstance(canon, dict):
                return mapped
            for grp in ("characters", "terms"):
                for c, e in (canon.get(grp) or {}).items():
                    mapped.add(str(c))
                    if isinstance(e, dict):
                        mapped.update(str(a) for a in e.get("aliases", []) if isinstance(a, str))
            return mapped

        mapped = _mapped_sources(canonical)
        unmapped_chars = [s for s in all_char_sources if s not in mapped]
        unmapped_terms = [s for s in all_term_sources if s not in mapped]
        retryable_chars = [
            c
            for c, e in (canonical or {}).get("characters", {}).items()
            if isinstance(e, dict) and e.get("retryable")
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
            first_run = not (canonical.get("characters") or canonical.get("terms"))
            proposal = self.analyzer.canonicalize_sources(
                sampling_chars,
                sampling_terms,
                (unmapped_chars + retryable_chars) if not first_run else list(all_char_sources),
                (unmapped_terms + retryable_terms) if not first_run else list(all_term_sources),
                self._glossary_aliases(store),
                existing=canonical,
                book_brief=book_brief,
                drop_speech_marks=self.config.canonical.drop_speech_marks,
            )
            if proposal is None:
                # 失败：保留既有；未映射/retryable source 标 retryable，
                # 不写 accepted（重跑收敛，零中断）。
                for s in unmapped_chars + retryable_chars:
                    canonical["characters"].setdefault(
                        s, {"aliases": [], "manual": False, "retryable": True}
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
                for field in ("characters", "terms"):
                    cur = canonical.setdefault(field, {})
                    for c, entry in (proposal.get(field) or {}).items():
                        if not isinstance(entry, dict):
                            continue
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
                store.log_event(
                    "canonical_proposed",
                    characters=len(canonical.get("characters", {})),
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
                for _grp in ("characters", "terms"):
                    for _c, _e in (canonical.get(_grp) or {}).items():
                        _represented.add(str(_c))
                        if isinstance(_e, dict):
                            _represented.update(
                                str(_a) for _a in _e.get("aliases", []) if isinstance(_a, str)
                            )
                for _src in char_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        canonical["characters"].setdefault(_s, {"aliases": [], "manual": False})
                        _represented.add(_s)
                for _src in term_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        canonical["terms"].setdefault(_s, {"aliases": [], "manual": False})
                        _represented.add(_s)
                store.save_canonical(canonical)

        # 防御：needs_canonicalize 为 False 时 canonical 已非 None；此处兜底。
        if canonical is None:
            canonical = {"version": 1, "characters": {}, "terms": {}, "conflicts": []}

        # 构建 raw→canonical 映射 + 簇 aliases（manual 条目优先，LLM 不覆盖）。
        char_canon_map, char_aliases, term_canon_map, term_aliases = self._build_canonical_maps(
            canonical
        )
        # raw 不在任何簇 → 自为 canonical。
        for src in set(sampling_chars) | set(char_evidence):
            char_canon_map.setdefault(str(src), str(src))
            char_aliases.setdefault(str(src), [])
        for src in set(sampling_terms) | set(term_evidence):
            term_canon_map.setdefault(str(src), str(src))
            term_aliases.setdefault(str(src), [])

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
        new_terms, terms_digest, term_merged = self._reduce_terms_v2(
            sampling_terms,
            term_evidence,
            term_canon_map,
            term_aliases,
            book_brief,
            stored_digests=stored_term_digests,
            existing_terms=analysis.get("terms"),
        )

        chars_changed = bool(needs_merge) or set(stored_digests) != all_char_canons
        terms_changed = (
            bool(terms_digest) != bool(stored_term_digests)
            or set(terms_digest) != set(stored_term_digests)
            or any(terms_digest.get(k) != v for k, v in stored_term_digests.items())
        )

        if not chars_changed and not terms_changed:
            # 证据不变 + aliases 不变 → 不重 merge、不 save（逐位元不变、零 LLM）。
            store.log_event("bible_merge_skipped", reason="digest_hit")
            return analysis, 0

        merged_chars: dict[str, dict] = {}
        all_conflicts: list[dict] = []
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
            merged, conflicts = self.analyzer.vote_merge_character(
                canon,
                sampling_entry,
                cluster_evidence,
                char_aliases.get(canon, []),
                book_brief=book_brief,
            )
            first_chapters = [
                evidence["first_chapter"]
                for evidence in cluster_evidence
                if isinstance(evidence.get("first_chapter"), int)
            ]
            if first_chapters:
                merged["first_chapter"] = min(first_chapters)
            merged_chars[canon] = merged
            all_conflicts.extend(conflicts)
            store.log_event("bible_character_merged", source=canon, digest=digest)

        # 角色 conflict 落点：canonical.json["conflicts"]（Q-G=A）。
        # F1：只移除 needs_merge 角色的旧 conflict 再合并本轮——术语变更
        # 不得清空历史角色 conflict。
        canonical = store.load_canonical() or {
            "version": 1,
            "characters": {},
            "terms": {},
            "conflicts": [],
        }
        old_conflicts = [
            c
            for c in (canonical.get("conflicts") or [])
            if isinstance(c, dict) and c.get("canonical") not in needs_merge
        ]
        canonical["conflicts"] = old_conflicts + all_conflicts
        store.save_canonical(canonical)

        existing = analysis.get("characters")
        existing = existing if isinstance(existing, list) else []
        new_chars: list[dict] = []
        seen: set[str] = set()
        for c in existing:
            if not isinstance(c, dict) or not c.get("source"):
                continue
            src = c["source"]
            if src not in all_char_canons:
                continue
            seen.add(src)
            new_chars.append(merged_chars.get(src, c))
        for src in sorted(all_char_canons - seen):
            new_chars.append(merged_chars.get(src, sampling_chars.get(src, {})))

        analysis["characters"] = new_chars
        analysis["characters_digest"] = {
            k: v for k, v in {**stored_digests, **needs_merge}.items() if k in all_char_canons
        }
        # 保留抽样 seed（merge 后 characters 已是 merged bible，seed 另存供 digest 稳定）。
        analysis["sampling_characters"] = sampling_chars
        analysis["sampling_terms"] = sampling_terms
        analysis["terms"] = new_terms
        analysis["terms_digest"] = terms_digest
        store.save_analysis(analysis)
        # R5 glossary 同步改為 seed_glossary(final=True) 後單一 checkpoint
        # （F2）：reconcile 內不再同步——逐章時 canonical 主列多未建，
        # 同步為空操作；final seed 後主列齊全再補 aliases ∪。
        return analysis, len(needs_merge) + term_merged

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
        voted = self.analyzer.vote_merge_style(chapter_values, snapshot, book_brief)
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

    def _reduce_terms(
        sampling_terms: dict[str, dict],
        term_evidence: dict[str, list[dict]],
    ) -> tuple[list[dict], str]:
        """纯 Python reduce 术语（零 LLM）：抽样 + 逐章证据按 source 归一去重。

        identity 字段 first-wins，note 取非「不明」且较长者，first_chapter 取最早。
        返回 (merged_terms, terms_digest)。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        all_sources = set(sampling_terms) | set(term_evidence)
        merged: dict[str, dict] = {}
        for source in all_sources:
            entries = [sampling_terms.get(source, {})] + term_evidence.get(source, [])
            entry: dict = {}
            first_chapter: int | None = None
            for e in entries:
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
            merged[source] = entry
        order = [s for s in sampling_terms if s in merged] + sorted(
            set(merged) - set(sampling_terms)
        )
        result = [merged[s] for s in order]
        flat_evidence = [e for entries in term_evidence.values() for e in entries]
        digest_input = sorted(sampling_terms.values(), key=lambda t: t.get("source", "")) + sorted(
            flat_evidence, key=lambda e: e.get("source", "")
        )
        return result, Orchestrator._evidence_digest(digest_input)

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

    def _reduce_terms_v2(
        self,
        sampling_terms: dict[str, dict],
        term_evidence: dict[str, list[dict]],
        term_canon_map: dict[str, str],
        term_aliases: dict[str, list[str]],
        book_brief: str,
        stored_digests: dict[str, str] | None = None,
        existing_terms: list[dict] | None = None,
    ) -> tuple[list[dict], dict[str, str], int]:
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
            digest = Orchestrator._evidence_digest(_digest_input)
            term_digests[canon] = digest
            prev = (stored_digests or {}).get(canon)
            if prev == digest and existing_terms:
                # digest 命中：复用既有 merged 条目（不重投，零 LLM）。
                entry = next(
                    (t for t in existing_terms if isinstance(t, dict) and t.get("source") == canon),
                    None,
                )
                if entry:
                    merged[canon] = entry
                    continue
            if len(canon_chapters.get(canon, set())) >= 2 and evidence:
                entry, _conflicts = self.analyzer.vote_merge_term(
                    canon,
                    sampling_entry,
                    evidence,
                    term_aliases.get(canon, []),
                    book_brief=book_brief,
                )
                merged_count += 1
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
        order = [s for s in sampling_terms if s in merged] + sorted(
            set(merged) - set(sampling_terms)
        )
        result = [merged[s] for s in order]
        return result, term_digests, merged_count

    def _sync_glossary_aliases(
        self,
        store: RunStore,
        canonical: dict | None,
        new_terms: list[dict] | None = None,
        *,
        drop_speech_marks: bool = False,
    ) -> None:
        """R5 glossary 同步：canonical 主条目 upsert aliases（∪ canonical aliases）。

        - **不删被并入行**（terms_in 按 source+aliases 匹配，删行丢正文命中）。
        - 不覆写既有 target（sacrosanct）；target 冲突记 term_conflicts。
        - 独立译法行（柊木さん→柊木小姐）保留。
        - ``drop_speech_marks=True``（R6）：口癖/敬語主條目（俺/君/ちゃん 等）
          不同步為獨立行（既有行保留）。
        """
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for canon, aliases in ((canonical or {}).get("characters") or {}).items():
                    if not isinstance(aliases, dict) or not aliases.get("aliases"):
                        continue
                    if drop_speech_marks and _is_speech_mark(str(canon)):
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
                    if drop_speech_marks and _is_speech_mark(str(canon)):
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
            and Orchestrator._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ch = loaded.get(c.get("index", i))
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and Orchestrator._is_meta_chapter(ch):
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
            and Orchestrator._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and Orchestrator._is_meta_chapter(ch):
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

    @staticmethod
    def _reduce_chapter_evidence(loaded: dict, chapters: list) -> dict:
        """纯 Python 归并逐章证据（零 LLM）：角色/术语按 source 归一去重，风格偏差聚合。

        遍历 manifest 章序的 ``meta["chapter_analysis"]``；同名角色/术语合并：
        ``first_chapter`` 取最早出现章序，note 冲突时优先非空且较长者，gender 非空优先。
        无任何证据时返回空结构（不崩）。返回
        ``{"characters": [...], "terms": [...], "style_notes": [...]}``。
        """
        characters: dict[str, dict] = {}
        terms: dict[str, dict] = {}
        style_notes: list[str] = []
        seen_notes: set[str] = set()

        def _norm(value: Any) -> str:
            """把模型字段规整为文本；非标量值回退空串。"""
            if isinstance(value, str):
                return value.strip()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return str(value)
            return ""

        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for item in ca.get("characters", []) or []:
                if not isinstance(item, dict):
                    continue
                source = _norm(item.get("source"))
                if not source:
                    continue
                entry = characters.get(source)
                if entry is None:
                    characters[source] = dict(item)
                    characters[source]["source"] = source
                    characters[source]["first_chapter"] = ci
                    continue
                # 同名合并：first_chapter 取最早出现章序。
                entry["first_chapter"] = min(entry.get("first_chapter", ci), ci)
                # note 冲突：优先非空且较长者。
                cur_note = _norm(entry.get("note"))
                new_note = _norm(item.get("note"))
                if new_note and (not cur_note or len(new_note) > len(cur_note)):
                    entry["note"] = new_note
                # gender：非空优先。
                if not _norm(entry.get("gender")) and _norm(item.get("gender")):
                    entry["gender"] = _norm(item.get("gender"))
            for item in ca.get("terms", []) or []:
                if not isinstance(item, dict):
                    continue
                source = _norm(item.get("source"))
                if not source:
                    continue
                entry = terms.get(source)
                if entry is None:
                    terms[source] = dict(item)
                    terms[source]["source"] = source
                    terms[source]["first_chapter"] = ci
                    continue
                entry["first_chapter"] = min(entry.get("first_chapter", ci), ci)
                cur_note = _norm(entry.get("note"))
                new_note = _norm(item.get("note"))
                if new_note and (not cur_note or len(new_note) > len(cur_note)):
                    entry["note"] = new_note
            note = _norm(ca.get("style_note"))
            if note and note not in seen_notes:
                seen_notes.add(note)
                style_notes.append(note)
        return {
            "characters": list(characters.values()),
            "terms": list(terms.values()),
            "style_notes": style_notes,
        }

    # ── 章节标题 / 目录项翻译（书名保持原文）──────────────────────────────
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
        style = self.analyzer.style_brief(analysis)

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
                src=self.config.source_lang,
                tgt=self.config.target_lang,
                n=len(titles),
            )
            user = prompts.render(
                "title_translator_user",
                src=self.config.source_lang,
                tgt=self.config.target_lang,
                glossary=glossary_text,
                style=style,
                digests=prompts.numbered(digests),
                n=len(titles),
                numbered_titles=prompts.numbered(titles),
            )
            try:
                data = self.client.complete_json(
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

    # ── 单章 ──────────────────────────────────────────────────────────────
    @staticmethod
    def _sync_context_chapter_prefix(
        context: RollingContext,
        segments: list[Segment],
        end: int,
    ) -> None:
        """用当前章已完成前缀刷新滚动上下文尾部。

        注释逻辑段跨越批次时，最后一个续段完成后会同时定稿此前批次中的
        target。这里把这些更新同步回内存上下文，确保下一批看到的也是最终
        标点版本，而不是定位前的旧字符串。
        """
        prefix = segments[: max(0, min(end, len(segments)))]
        if not prefix or any(not (segment.target and segment.target.strip()) for segment in prefix):
            return
        targets = [segment.target or "" for segment in prefix]
        retained = min(len(targets), len(context.recent_targets))
        if retained:
            context.recent_targets[-retained:] = targets[-retained:]

    @staticmethod
    def _completed_logical_starts_in_range(
        segments: list[Segment],
        start: int,
        count: int,
    ) -> list[int]:
        """返回最后一片落在当前批次内的逻辑原段起点，保持顺序并去重。

        超长原段可能被切成首段和多个 ``cont`` 续段，且切分后的翻译批次
        可能刚好从续段开始。向前追溯到首段，才能在最后一个续段译完时立即
        合并完整 source/target 并执行一次注释定位。只在逻辑段末片属于当前
        范围时返回，避免同一组续段跨多个批次时重复处理。
        """
        if count <= 0 or not segments:
            return []
        lower = max(0, start)
        upper = min(len(segments), lower + count)
        starts: list[int] = []
        position = lower
        while position < upper:
            logical_start = position
            while logical_start > 0 and segments[logical_start].cont:
                logical_start -= 1
            logical_end = logical_start
            while logical_end + 1 < len(segments) and segments[logical_end + 1].cont:
                logical_end += 1
            if lower <= logical_end < upper:
                starts.append(logical_start)
            position = max(position + 1, logical_end + 1)
        return starts

    def _align_segment_annotation(
        self,
        ci: int,
        chapter: Chapter,
        start_position: int,
        store: RunStore,
    ) -> None:
        """串行定位一个已译完逻辑原段的 EPUB 注释链接。

        超长段会被切成一个带 anchor 的首段和若干 ``cont`` 续段；解析元数据
        只存在首段，因此必须等全部续段都有译文后再合并 source/target。中文
        标点先在该逻辑段内定稿，保证 placement 的字符偏移不会在章末失效。

        定位结果无论正常还是确定性 fallback 都会立即写回章节文件。没有注释
        或译文尚不完整时直接返回，且不会调用模型。
        """
        segments = chapter.text_segments
        if not 0 <= start_position < len(segments):
            return
        while start_position > 0 and segments[start_position].cont:
            start_position -= 1
        segment = segments[start_position]
        metadata = segment.meta.get("epub_annotations")
        if not isinstance(metadata, dict):
            return
        raw_items = metadata.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return

        logical_segments = [segment]
        cursor = start_position + 1
        while cursor < len(segments) and segments[cursor].cont:
            logical_segments.append(segments[cursor])
            cursor += 1
        if any(not (item.target and item.target.strip()) for item in logical_segments):
            return

        target_changed = False
        if self._punctuation_enabled():
            targets = [item.target or "" for item in logical_segments]
            normalized = normalize_zh_segments(
                targets,
                [item.cont for item in logical_segments],
            )
            target_changed = normalized != targets
            for item, value in zip(logical_segments, normalized):
                item.target = value

        source = "".join(item.source for item in logical_segments)
        target = "".join(item.target or "" for item in logical_segments)
        expected_ids = {
            str(item.get("id")) for item in raw_items if isinstance(item, dict) and item.get("id")
        }
        placements = metadata.get("placements")
        placement_ids = {
            str(item.get("id"))
            for item in placements or []
            if isinstance(item, dict) and item.get("id")
        }
        if (
            metadata.get("target_digest") == target_digest(target)
            and expected_ids
            and placement_ids == expected_ids
        ):
            if target_changed:
                store.save_chapter(chapter)
            return

        items = tuple(dict(item) for item in raw_items if isinstance(item, dict))
        if not items:
            if target_changed:
                store.save_chapter(chapter)
            return
        anchor = segment.anchor or f"segment-{segment.index}"
        unit = AnnotationUnit(
            unit_id=f"ch{ci}:{anchor}",
            source=source,
            target=target,
            items=items,
        )
        if not self.config.pipeline.annotation_alignment:
            store.log_event(
                "annotation_alignment_skipped",
                chapter=ci,
                segment=segment.index,
                anchor=segment.anchor,
                unit_id=unit.unit_id,
                reason="disabled",
            )
            if target_changed:
                store.save_chapter(chapter)
            return

        try:
            result = self.annotation_aligner.align_unit(unit)
        except Exception as error:  # noqa: BLE001 - 单段失败由 writer 安全降级
            if target_changed:
                store.save_chapter(chapter)
            store.log_event(
                "annotation_alignment_failed",
                chapter=ci,
                segment=segment.index,
                anchor=segment.anchor,
                unit_id=unit.unit_id,
                error=error_record(error),
            )
            return

        metadata["target_digest"] = result.target_digest
        metadata["placements"] = [dict(item) for item in result.placements]
        # 每个逻辑段完成后立即原子落盘；长书被中断时不必重新支付已完成的
        # 注释定位调用，也能在翻译尚未完成时导出查看当前效果。
        store.save_chapter(chapter)
        store.log_event(
            "annotation_alignment_completed",
            chapter=ci,
            segment=segment.index,
            anchor=segment.anchor,
            unit_id=unit.unit_id,
            annotations=len(items),
            used_fallback=result.used_fallback,
        )

    def _align_annotations_after_batch(
        self,
        ci: int,
        chapter: Chapter,
        start: int,
        count: int,
        store: RunStore,
    ) -> None:
        """按原文顺序串行处理当前批次触及且已完整翻译的注释段。"""
        segments = chapter.text_segments
        for logical_start in self._completed_logical_starts_in_range(
            segments,
            start,
            count,
        ):
            self._align_segment_annotation(ci, chapter, logical_start, store)

    def _translate_chapter(
        self,
        ci: int,
        store: RunStore,
        glossary: GlossaryStore,
        context: RollingContext,
        style: str,
        book_synopsis: str = "",
        *,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        progress: ProgressFn | None = None,
        done: int = 0,
        total: int = 0,
    ) -> int:
        """翻译、润色和抽取单章并落盘，返回更新后的完成段数。"""
        chapter = store.load_chapter(ci)
        text_segs = chapter.text_segments
        if not text_segs:
            store.set_chapter_status(ci, STATUS_DONE)
            store.log_event("chapter_skipped", chapter=ci, reason="empty")
            return done
        chapter_digest = chapter.meta.get("source_digest", "") or ""
        # T04 REDESIGN：per-stance 翻译输入戳记（nlp_digest）。sidecar 有效时
        # 逐句比对「target 非空 AND 戳记匹配」；标注变更（dict 重标注 / POS
        # corrections overlay）→ 戳记不符 → 只重译失效窗口（自己 + 后 N 句），
        # 其余原样保留（避免全书重翻，主上核心约束）。无 sidecar → None，
        # 沿用 target 续跑既有行为。
        digest_map = self._nlp_digest_map(store, chapter)

        # T09：載入 overlay 後 sidecar segments（per-stance 標注），供 per-batch render。
        # overlay 只套 POS（REDESIGN）；NER 已 dict 修正落 sidecar。
        overlay_segments = self._load_overlay_annotations(store, ci, chapter_obj=chapter)

        def retainable(segment: Segment) -> bool:
            """该段可否原样保留：target 非空，且（无戳记机制 → 沿用既有行为；
            有戳记 → 存储戳记 == 重算值）。"""
            if not segment.target or not segment.target.strip():
                return False
            if digest_map is None:
                return True
            stored = segment.meta.get("nlp_digest")
            return stored is not None and stored == digest_map.get(segment.index)

        batches = _resume_batches(
            text_segs,
            self.config.segment.max_chars_per_batch,
            retainable=retainable,
        )
        label = self._chapter_progress_label(chapter.title, ci)
        # prepare() 的最后一个标签通常是“解析文档…”。续跑首批可能先恢复术语，
        # 若不在章首刷新，整个模型请求期间都会错误地显示成仍在解析源文件。
        if progress:
            progress(done, total, label)
        glossary_checkpoints = store.completed_batch_glossary_keys(ci)
        # 章内术语快照会在每个批次术语抽取后刷新，让新确认的称呼/口癖/固定表达
        # 立即影响后续批次。glossary_scope=chapter 时仍按本章源文裁剪，避免全量表过大。
        term_snapshot = self._chapter_term_snapshot(glossary, text_segs)

        # 逐批串行：每批渲染最新上下文 → 处理 → 立即把译文并入上下文供下一批参照。
        # 不再并发，换取章内跨批的代词/术语/语气连贯。
        # 断点续跑（段/批级）：上次中断前已译完并落盘的批次，整批跳过、不重翻，只重建上下文。
        bt_samples: list[tuple[str, str]] = []
        seg_base = 0  # 当前批首段的章内段号（issue 批内下标 → 章内段号）
        for b in batches:
            batch_start = seg_base
            glossary_key = store.batch_glossary_key(batch_start, len(b))
            if all(retainable(s) for s in b):
                # 该批上次已在原位、原上下文中译完且戳记匹配 → 复用，重建滚动上下文后跳过
                self._align_annotations_after_batch(
                    ci,
                    chapter,
                    batch_start,
                    len(b),
                    store,
                )
                context.add_targets([s.target or "" for s in b])
                self._sync_context_chapter_prefix(
                    context,
                    text_segs,
                    batch_start + len(b),
                )
                if glossary_key in glossary_checkpoints:
                    summary = {
                        "inserted": 0,
                        "conflict": 0,
                        "unchanged": 0,
                        "updated": 0,
                        "skipped": 1,
                    }
                else:
                    summary = self._extract_batch_glossary(
                        glossary,
                        store,
                        ci,
                        batch_start,
                        b,
                        translation_history,
                        source_corpus,
                        chapter_obj=chapter,
                        style=style,
                    )
                    glossary_checkpoints.add(glossary_key)
                term_snapshot = self._chapter_term_snapshot(glossary, text_segs)
                store.log_event(
                    "batch_skipped",
                    chapter=ci,
                    start_index=batch_start,
                    count=len(b),
                    reason="already_translated",
                    glossary_extraction=summary,
                    segments=[
                        {"index": seg_base + i, "source": s.source, "target": s.target}
                        for i, s in enumerate(b)
                    ],
                )
                seg_base += len(b)
                if progress:
                    progress(done, total, label)
                continue

            ctx_text = context.render(self.config.pipeline.rolling_context_segments)
            # F2：内联 NER 标注（source_annotated）优先于 T09 独立块 —— 同一批内二者互斥。
            # 含内联标注的批不渲染 T09 块（nlp_ann 保持空，translator 改附 INLINE 规则）。
            has_inline = any(s.source_annotated for s in b)
            nlp_ann = ""
            if not has_inline and overlay_segments is not None:
                batch_indices = {s.index for s in b}
                batch_segs = [seg for seg in overlay_segments if seg.get("index") in batch_indices]
                nlp_ann = render_source_annotations(batch_segs)
            res = self._process_batch(
                b,
                term_snapshot,
                ctx_text,
                style,
                book_synopsis,
                chapter_digest,
                nlp_annotations=nlp_ann,
            )
            for s, t in zip(b, res.targets):
                s.target = t
                # 段級潤色旗標：翻譯只產出 polished=False，潤色遍成功才翻 True。
                s.polished = False
                # T04：记录本次翻译的输入戳记（标注/修正变更 → 下次比对不符 → 重译）
                if digest_map is not None:
                    digest = digest_map.get(s.index)
                    if digest is not None:
                        s.meta["nlp_digest"] = digest
            bt_samples.extend(res.bt_samples)
            # 增量持久化译文，下次中断从此批之后续跑。
            store.save_chapter(chapter)
            # 只处理当前批次触及的注释逻辑段。多个注释段严格按原文顺序
            # 一段一次调用；若当前批只有超长段的前半部分，则等最后一个
            # cont 续段译完后再合并定位。
            self._align_annotations_after_batch(
                ci,
                chapter,
                batch_start,
                len(b),
                store,
            )
            context.add_targets([s.target or "" for s in b])
            self._sync_context_chapter_prefix(
                context,
                text_segs,
                batch_start + len(b),
            )
            store.log_event(
                "batch_translated",
                chapter=ci,
                start_index=batch_start,
                count=len(b),
                punctuation_normalized=self._punctuation_enabled(),
                polished=self.config.pipeline.polish,
                backtranslate_sample_count=len(res.bt_samples),
                segments=[
                    {
                        "index": batch_start + i,
                        "source": s.source,
                        "target": s.target,
                    }
                    for i, s in enumerate(b)
                ],
            )
            done += len(b)
            seg_base += len(b)
            if progress:
                progress(done, total, label)
            # 译文落盘后再抽取术语，避免中断时术语库领先章节产物。
            self._extract_batch_glossary(
                glossary,
                store,
                ci,
                batch_start,
                b,
                translation_history,
                source_corpus,
                chapter_obj=chapter,
                style=style,
            )
            self._update_translation_history(translation_history, ci, batch_start, b)
            glossary_checkpoints.add(glossary_key)
            term_snapshot = self._chapter_term_snapshot(glossary, text_segs)

        # 不含注释的段落在章末统一完成标点规范化。含注释逻辑段已在其
        # 最后一个续段译完时用同一函数定稿；此处重复处理是幂等的。
        if self._punctuation_enabled():
            translated = [segment.target or "" for segment in text_segs]
            normalized_targets = normalize_zh_segments(
                translated,
                [segment.cont for segment in text_segs],
            )
            for segment, normalized in zip(text_segs, normalized_targets):
                segment.target = normalized
            # 当前章译文已在逐批处理中加入滚动上下文；同步替换其保留在尾部的
            # 部分，确保下一章看到的是最终规范化版本。
            retained = min(len(normalized_targets), len(context.recent_targets))
            if retained:
                context.recent_targets[-retained:] = normalized_targets[-retained:]
            self._update_translation_history(translation_history, ci, 0, text_segs)

        # 章末潤色遍（polished 段級解耦模型）：翻譯只產出 polished=False；
        # 此處對未潤色段按字元預算打包成子批逐批送 LLM，成功即翻旗並增量落盤。
        # 任何子批失敗（PolisherError / EmptyContentError）不影響章完成狀態。
        if self.config.pipeline.polish:
            self._run_chapter_polish_pass(
                ci, store, chapter, text_segs, term_snapshot, style
            )
            # 逐批翻译和标点规范化已将本章旧译文写入滚动上下文；章末润色会
            # 改写 target，必须在进入下一章前替换上下文尾部，并同步术语抽取
            # 所用的翻译历史。
            final_targets = [segment.target or "" for segment in text_segs]
            retained = min(len(final_targets), len(context.recent_targets))
            if retained:
                context.recent_targets[-retained:] = final_targets[-retained:]
            self._update_translation_history(translation_history, ci, 0, text_segs)

        # 全章术语抽取入库：保留为兜底，捕捉跨段才能确认的称呼/口癖/固定表达。
        # 最终 Review 会在全书翻译完成后读取此时已经稳定的最终术语库。
        src_text = "\n".join(s.source for s in text_segs)
        tgt_text = "\n".join(s.target or "" for s in text_segs)
        chapter_glossary_summary = self.extractor.extract_and_store(
            glossary,
            src_text,
            tgt_text,
            ci,
            history=translation_history.values(),
            before=(ci, len(text_segs)),
            source_corpus=source_corpus,
            nlp_annotations=render_nlp_annotations(
                self._load_lexical_evidence(store, ci, chapter_obj=chapter)
            ),
            style=style,
        )
        store.log_event(
            "chapter_glossary_extracted",
            chapter=ci,
            summary=chapter_glossary_summary,
        )

        # 回译抽检
        bt_issues: list[dict] = []
        if bt_samples:
            srcs = [a for a, _ in bt_samples]
            tgts = [b for _, b in bt_samples]
            for it in self.backtrans.check(srcs, tgts):
                it["chapter"] = ci
                bt_issues.append(it)
            store.log_event(
                "chapter_backtranslation_checked",
                chapter=ci,
                sample_count=len(bt_samples),
                issue_count=len(bt_issues),
                issues=bt_issues,
            )

        chapter.meta["backtranslation_issues"] = bt_issues
        store.save_chapter(chapter)
        store.set_chapter_status(ci, STATUS_DONE)
        store.log_event(
            "chapter_done",
            chapter=ci,
            title=chapter.title,
            segment_count=len(text_segs),
            backtranslation_issue_count=len(bt_issues),
        )
        return done

    def _chapter_term_snapshot(self, glossary: GlossaryStore, text_segs) -> list:
        """返回当前章节要注入的术语快照；实时入库后可重新调用刷新。"""
        terms = glossary.terms_active()
        if self.config.pipeline.glossary_scope != "chapter":
            return terms
        src_text = "\n".join(s.source for s in text_segs)
        hit = {t.source for t in GlossaryStore.terms_in(terms, src_text)}
        return [t for t in terms if t.source in hit]

    @staticmethod
    def _chapter_progress_label(title: str, index: int) -> str:
        """进度展示用章节名：优先用书内标题，避免内部序号与“第一章”等标题冲突。"""
        title = (title or "").strip()
        return title or f"章节 {index + 1}"

    def _extract_batch_glossary(
        self,
        glossary: GlossaryStore,
        store: RunStore,
        chapter: int,
        start_index: int,
        batch,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        *,
        chapter_obj: Chapter | None = None,
        style: str = "",
    ) -> dict[str, int]:
        """每批译完/续跑跳过后即时抽取术语，供同章后续批次使用。"""
        src_text = "\n".join(s.source for s in batch)
        tgt_text = "\n".join(s.target or "" for s in batch)
        # prepare --nlp 產出的源文標註：缺檔/校驗不符 → None（不注入，行為與改前一致）
        nlp_annotations = render_nlp_annotations(
            self._load_lexical_evidence(store, chapter, chapter_obj=chapter_obj)
        )
        summary = self.extractor.extract_and_store(
            glossary,
            src_text,
            tgt_text,
            chapter,
            history=translation_history.values(),
            before=(chapter, start_index),
            source_corpus=source_corpus,
            nlp_annotations=nlp_annotations,
            style=style,
        )
        store.log_event(
            "batch_glossary_extracted",
            chapter=chapter,
            start_index=start_index,
            count=len(batch),
            summary=summary,
        )
        return summary

    # ── 只读全书 Agent Review ───────────────────────────────────────────────

    def _review_round(
        self,
        loaded,
        all_terms: list[GlossaryTerm],
        evidence: BookEvidenceIndex,
        debug: ReviewRunStore,
        *,
        review_round: int,
        target_overrides: Mapping[tuple[int, int], str],
        progress: ProgressFn | None = None,
        review_chapters=None,
    ) -> _ReviewRoundResult:
        """对同一份只读影子译文完成一轮审校和冲突仲裁。

        ``review_chapters`` 限定本轮实际送审的章节（默认全书）；证据索引
        ``evidence`` 仍为全书，保证章节级审校可引用跨章术语与上下文。
        """
        if review_chapters is None:
            review_chapters = loaded
        total = sum(len(chapter.text_segments) for chapter in review_chapters)
        done = 0
        review_label = (
            f"全书审校 R{review_round}" if review_round == 1 else f"全书盲审 R{review_round}"
        )
        if progress:
            progress(0, total, review_label)
        raw_issues: list[dict[str, Any]] = []
        for chapter in review_chapters:
            text_segs = chapter.text_segments
            if self.config.pipeline.glossary_scope == "chapter":
                source_text = "\n".join(segment.source for segment in text_segs)
                term_snapshot = GlossaryStore.terms_in(all_terms, source_text)
            else:
                term_snapshot = all_terms

            def on_chunk_finished(segment_count: int) -> None:
                """在一个顶层审校块完成后推进本轮全书段落进度。"""
                nonlocal done
                done += segment_count
                if progress:
                    progress(done, total, review_label)

            chapter_issues = self._review_chapter(
                text_segs,
                term_snapshot,
                chapter_index=chapter.index,
                evidence=evidence,
                debug=debug,
                target_overrides=target_overrides,
                review_round=review_round,
                on_chunk_finished=on_chunk_finished,
            )
            for issue in chapter_issues:
                issue["chapter"] = chapter.index
                issue["stage"] = "review_agent"
                issue["review_round"] = review_round
            raw_issues.extend(chapter_issues)
            debug.log_event(
                "review_chapter_finished",
                chapter=chapter.index,
                segment_count=len(text_segs),
                issue_count=len(chapter_issues),
            )

        pre_arbitration_issues = normalize_review_issues(raw_issues, evidence)
        for issue in pre_arbitration_issues:
            issue["issue_id"] = f"r{review_round}-{issue['issue_id']}"
        conflict_groups = build_conflict_groups(pre_arbitration_issues)
        arbitrations: list[dict[str, Any]] = []
        if conflict_groups and self.config.pipeline.review_conflict_arbitration:
            arbitration_label = f"冲突仲裁 R{review_round}"
            arbitration_total = len(conflict_groups)
            if progress:
                progress(0, arbitration_total, arbitration_label)
            workers = min(
                max(1, self.config.pipeline.review_concurrency),
                arbitration_total,
            )

            def arbitrate(group: dict[str, Any]) -> dict[str, Any]:
                return ReviewConflictArbiter(
                    self.client,
                    self.config,
                    evidence,
                    debug,
                ).arbitrate(group)

            if workers == 1:
                for done_count, group in enumerate(conflict_groups, start=1):
                    arbitrations.append(arbitrate(group))
                    if progress:
                        progress(done_count, arbitration_total, arbitration_label)
            else:
                ordered_arbitrations: list[dict[str, Any] | None] = [None] * arbitration_total
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = {
                        executor.submit(arbitrate, group): position
                        for position, group in enumerate(conflict_groups)
                    }
                    for done_count, future in enumerate(as_completed(futures), start=1):
                        ordered_arbitrations[futures[future]] = future.result()
                        if progress:
                            progress(done_count, arbitration_total, arbitration_label)
                arbitrations = [
                    arbitration for arbitration in ordered_arbitrations if arbitration is not None
                ]
        elif conflict_groups:
            arbitrations = [
                {
                    "conflict_id": group["conflict_id"],
                    "consistency_key": group["consistency_key"],
                    "issue_ids": [issue["issue_id"] for issue in group["issues"]],
                    "status": "unresolved",
                    "recommended_value": "",
                    "reason": "配置已关闭全书冲突仲裁。",
                    "supported_issue_ids": [issue["issue_id"] for issue in group["issues"]],
                    "rejected_issue_ids": [],
                    "evidence_refs": [],
                }
                for group in conflict_groups
            ]

        final_issues, arbitration_superseded = apply_review_arbitrations(
            pre_arbitration_issues,
            arbitrations,
        )
        fallback_agent_count = len(
            {
                issue["_chunk_id"]
                for issue in pre_arbitration_issues
                if issue.get("agent_fallback") and isinstance(issue.get("_chunk_id"), str)
            }
        )
        residual_conflicts = build_conflict_groups(final_issues)
        initial_issues, dismissed = debug.result_snapshots(review_round)
        debug.write_json("initial_issues.json", initial_issues)
        debug.write_json("dismissed_issues.json", dismissed)
        debug.write_json("pre_arbitration_issues.json", pre_arbitration_issues)
        debug.write_json("arbitration_superseded_issues.json", arbitration_superseded)
        debug.write_json("final_issues.json", final_issues)
        debug.write_json(
            "residual_conflicts.json",
            [
                {
                    "conflict_id": group["conflict_id"],
                    "consistency_key": group["consistency_key"],
                    "issue_ids": [issue["issue_id"] for issue in group["issues"]],
                }
                for group in residual_conflicts
            ],
        )
        debug.write_json(
            "conflicts.json",
            _review_conflict_records(conflict_groups, arbitrations),
        )
        debug.log_event(
            "review_round_finished",
            issue_count=len(final_issues),
            conflict_count=len(conflict_groups),
            unresolved_conflict_count=len(residual_conflicts),
            fallback_agent_count=fallback_agent_count,
        )
        return _ReviewRoundResult(
            issues=final_issues,
            pre_arbitration_issues=pre_arbitration_issues,
            arbitration_superseded=arbitration_superseded,
            conflict_groups=conflict_groups,
            residual_conflicts=residual_conflicts,
            fallback_agent_count=fallback_agent_count,
        )

    def _propose_review_patches(
        self,
        round_result: _ReviewRoundResult,
        evidence: BookEvidenceIndex,
        all_terms: list[GlossaryTerm],
        analysis: dict[str, Any],
        debug: ReviewRunStore,
        *,
        review_round: int,
        fix_round: int,
        progress: ProgressFn | None = None,
    ) -> tuple[list[ProvisionalPatch], list[dict[str, Any]]]:
        """按段聚合已确认问题，并行生成仅供下一轮验证的完整段落替换。"""
        grouped: dict[tuple[int, int], list[dict[str, Any]]] = {}
        skipped: list[dict[str, Any]] = []
        for issue in round_result.issues:
            chapter = issue.get("chapter")
            index = issue.get("index")
            issue_id = issue.get("issue_id")
            if (
                isinstance(chapter, bool)
                or not isinstance(chapter, int)
                or isinstance(index, bool)
                or not isinstance(index, int)
                or not isinstance(issue_id, str)
            ):
                skipped.append(
                    {
                        "issue_id": issue_id,
                        "status": "skipped",
                        "reason": "invalid_issue_location",
                    }
                )
                continue
            arbitration = issue.get("arbitration")
            if isinstance(arbitration, dict) and arbitration.get("status") == "unresolved":
                skipped.append(
                    {
                        "issue_id": issue_id,
                        "chapter": chapter,
                        "index": index,
                        "status": "skipped",
                        "reason": "unresolved_consistency_conflict",
                    }
                )
                continue
            if self.config.pipeline.review_agent_loop and issue.get("agent_fallback"):
                skipped.append(
                    {
                        "issue_id": issue_id,
                        "chapter": chapter,
                        "index": index,
                        "status": "skipped",
                        "reason": "unverified_agent_fallback",
                    }
                )
                continue
            grouped.setdefault((chapter, index), []).append(issue)

        jobs = sorted(grouped.items())
        if not jobs:
            return [], skipped
        fix_label = f"影子修订 R{fix_round}"
        fix_total = len(jobs)
        if progress:
            progress(0, fix_total, fix_label)
        style = self.analyzer.style_brief(analysis)
        book_synopsis = str(analysis.get("book_synopsis", "") or "")
        fixer = ReviewFixer(self.client, self.config)

        def propose(
            job: tuple[tuple[int, int], list[dict[str, Any]]],
        ) -> tuple[ProvisionalPatch | None, dict[str, Any] | None]:
            (chapter, index), issues = job
            segment = evidence.segment_ref(chapter, index)
            if segment is None:
                return None, {
                    "issue_ids": [issue["issue_id"] for issue in issues],
                    "chapter": chapter,
                    "index": index,
                    "status": "skipped",
                    "reason": "segment_not_found",
                }
            context = evidence.segment_context(
                {
                    "chapter": chapter,
                    "index": index,
                    "before": 4,
                    "after": 4,
                }
            )
            context_segments = context.get("segments", []) if context.get("ok") else []
            nearby_pairs = [
                (str(item.get("source", "")), str(item.get("target", "")))
                for item in context_segments
                if isinstance(item, dict) and item.get("ref") != segment.ref
            ]
            context_source = "\n".join(
                str(item.get("source", "")) for item in context_segments if isinstance(item, dict)
            )
            relevant_terms = GlossaryStore.terms_in(
                all_terms,
                context_source or segment.source,
            )
            trace_path = f"fixers/ch{chapter}-text{index}.json"
            trace: dict[str, Any] = {
                "chapter": chapter,
                "index": index,
                "segment_ref": segment.ref,
                "issue_ids": [issue["issue_id"] for issue in issues],
                "status": "running",
            }
            debug.write_json(trace_path, trace)

            def record(event: str, data: dict[str, Any]) -> None:
                trace[event] = data
                debug.write_json(trace_path, trace)

            try:
                patch = fixer.propose(
                    review_round,
                    segment.ref,
                    chapter,
                    index,
                    segment.source,
                    segment.target,
                    issues,
                    style=style,
                    book_synopsis=book_synopsis,
                    chapter_digest=evidence.chapter_digests.get(chapter, ""),
                    relevant_glossary=relevant_terms,
                    nearby_pairs=nearby_pairs,
                    trace=record,
                )
            except Exception as error:  # noqa: BLE001 - 单段 Fix 失败保留为未解决建议
                trace["status"] = "failed"
                trace["error"] = error_record(error)
                debug.write_json(trace_path, trace)
                return None, {
                    "issue_ids": [issue["issue_id"] for issue in issues],
                    "chapter": chapter,
                    "index": index,
                    "segment_ref": segment.ref,
                    "status": "failed",
                    "reason": error_record(error)["code"],
                }
            trace["status"] = "finished"
            trace["patch"] = patch.as_dict()
            debug.write_json(trace_path, trace)
            return patch, None

        workers = min(
            max(1, self.config.pipeline.review_concurrency),
            fix_total,
        )
        if workers == 1:
            results = []
            for done_count, job in enumerate(jobs, start=1):
                results.append(propose(job))
                if progress:
                    progress(done_count, fix_total, fix_label)
        else:
            ordered_results: list[tuple[ProvisionalPatch | None, dict[str, Any] | None] | None] = [
                None
            ] * fix_total
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {
                    executor.submit(propose, job): position for position, job in enumerate(jobs)
                }
                for done_count, future in enumerate(as_completed(futures), start=1):
                    ordered_results[futures[future]] = future.result()
                    if progress:
                        progress(done_count, fix_total, fix_label)
            results = [result for result in ordered_results if result is not None]
        patches = [patch for patch, _ in results if patch is not None]
        failures = [failure for _, failure in results if failure is not None]
        debug.log_event(
            "review_fix_round_finished",
            patch_count=len(patches),
            skipped_count=len(skipped),
            failed_count=len(failures),
        )
        return patches, [*skipped, *failures]

    def _run_review_session(
        self,
        store: RunStore,
        all_terms: list[GlossaryTerm],
        *,
        progress: ProgressFn | None = None,
        chapter: int | None = None,
    ) -> ReviewOutcome:
        """在只读影子译文上循环 Review→临时 Fix→盲复审。

        正式 chapter、manifest 和术语库始终不变。每轮 Fix 只更新内存 overlay
        与本次 Review 目录；下一轮全书 Review 不接收旧问题说明，只读取修改后
        的影子译文。会话摘要、用量与正式事件在结束时持久化。

        ``chapter`` 非 None 时限定工作项：只送审该章段落；证据索引仍为全书。
        """
        manifest = store.load_manifest()
        if chapter is not None:
            chapter_status = next(
                (
                    item["status"]
                    for item in manifest.get("chapters", [])
                    if item["index"] == chapter
                ),
                None,
            )
            if chapter_status != STATUS_DONE:
                raise ValueError(
                    f"章节 {chapter} 尚未完成翻译（status={chapter_status or 'unknown'}），"
                    "无法审校。请先完成该章翻译。"
                )
        else:
            pending = [
                chapter["index"]
                for chapter in manifest.get("chapters", [])
                if chapter.get("status") != STATUS_DONE
            ]
            if pending:
                joined = ", ".join(str(index) for index in pending[:10])
                suffix = "…" if len(pending) > 10 else ""
                raise ValueError(f"全书审校要求所有章节先完成翻译；仍待翻译章节：{joined}{suffix}")

        chapter_rows = manifest.get("chapters", [])
        loaded = [store.load_chapter(item["index"]) for item in chapter_rows]
        review_chapters = (
            [next(c for c in loaded if c.index == chapter)] if chapter is not None else loaded
        )
        total = sum(len(chapter.text_segments) for chapter in review_chapters)
        analysis = store.load_analysis() or {}
        context_digest = content_digest(loaded)
        subject_content_digest = (
            content_digest([review_chapters[0]]) if chapter is not None else context_digest
        )
        context_content_digest = context_digest
        debug = ReviewRunStore(store.run_dir)
        debug.start(
            scope={"chapter": chapter},
            subject_content_digest=subject_content_digest,
            context_content_digest=context_content_digest,
            metadata={
                "source_path": manifest.get("source_path"),
                "title": manifest.get("title"),
                "source_lang": self.config.source_lang,
                "target_lang": self.config.target_lang,
                "chapter_count": len(loaded),
                "chapter": chapter,
                "total_segments": total,
                "config": {
                    "review_concurrency": self.config.pipeline.review_concurrency,
                    "review_output_retries": self.config.pipeline.review_output_retries,
                    "review_agent_loop": self.config.pipeline.review_agent_loop,
                    "review_agent_tier": self.config.pipeline.review_agent_tier,
                    "review_agent_max_evidence_rounds": (
                        self.config.pipeline.review_agent_max_evidence_rounds
                    ),
                    "review_conflict_arbitration": (
                        self.config.pipeline.review_conflict_arbitration
                    ),
                    "review_fix_loop": self.config.pipeline.review_fix_loop,
                    "review_fix_max_rounds": self.config.pipeline.review_fix_max_rounds,
                    "review_clean_confirmations": (self.config.pipeline.review_clean_confirmations),
                },
            },
        )
        store.log_event(
            "review_started",
            review_id=debug.review_id,
            review_dir=debug.run_dir,
            scope={"chapter": chapter},
            content_digests={
                "subject": subject_content_digest,
                "context": context_content_digest,
            },
            chapter=chapter,
        )
        usage_before = self.client.usage_summary()

        def save_review_usage() -> dict[str, Any]:
            """保存本次 Review 增量并合并到本书累计用量。"""
            usage = usage_delta(self.client.usage_summary(), usage_before)
            debug.save_usage(usage)
            self._flush_usage(store, scope="review")
            return usage

        target_overrides: dict[tuple[int, int], str] = {}
        seen_overlays = {_review_overlay_digest(loaded, target_overrides)}
        patch_records: list[dict[str, Any]] = []
        active_patches: dict[tuple[int, int], dict[str, Any]] = {}
        fix_failures: list[dict[str, Any]] = []
        blocked_issues: dict[str, dict[str, Any]] = {}
        round_summaries: list[dict[str, Any]] = []
        latest: _ReviewRoundResult | None = None
        clean_streak = 0
        fix_rounds = 0
        termination = "not_started"
        fix_loop = self.config.pipeline.review_fix_loop
        required_clean = self.config.pipeline.review_clean_confirmations if fix_loop else 1
        # 每次 Fix 前最多可能先出现 ``required_clean - 1`` 轮干净结果；
        # 每个已接受补丁后仍须保留完整盲审，并最终容纳连续 clean 确认。
        # 该上界避免在最后一轮接受一个从未被下一轮 Reviewer 看见的补丁。
        max_review_rounds = (
            (self.config.pipeline.review_fix_max_rounds + 1) * required_clean if fix_loop else 1
        )

        def register_blocked(
            issues: list[dict[str, Any]],
            failures: list[dict[str, Any]],
        ) -> None:
            """按稳定问题键保留 Fix 失败项，避免后续 Reviewer 漏报后假 clean。"""
            by_id = {
                str(issue["issue_id"]): issue
                for issue in issues
                if isinstance(issue.get("issue_id"), str)
            }
            for failure in failures:
                failure_ids = failure.get("issue_ids")
                if not isinstance(failure_ids, list):
                    failure_id = failure.get("issue_id")
                    failure_ids = [failure_id] if isinstance(failure_id, str) else []
                for issue_id in failure_ids:
                    issue = by_id.get(str(issue_id))
                    if issue is None:
                        continue
                    issue_key = issue.get("issue_key")
                    if not isinstance(issue_key, str) or not issue_key:
                        continue
                    blocked_issues[issue_key] = {
                        **dict(issue),
                        "fix_failure": {
                            "status": failure.get("status"),
                            "reason": failure.get("reason"),
                            "review_round": failure.get("review_round"),
                        },
                    }

        def effective_issues(current: _ReviewRoundResult) -> list[dict[str, Any]]:
            """合并本轮问题与历史未修项，按书序返回公开的未解决问题。"""
            combined = {
                str(issue["issue_key"]): dict(issue)
                for issue in current.issues
                if isinstance(issue.get("issue_key"), str)
            }
            for issue_key, blocked in blocked_issues.items():
                current_issue = combined.get(issue_key)
                if current_issue is None:
                    combined[issue_key] = dict(blocked)
                    continue
                fix_failure = blocked.get("fix_failure")
                if isinstance(fix_failure, dict):
                    current_issue["fix_failure"] = dict(fix_failure)
            return sorted(
                combined.values(),
                key=lambda issue: (
                    issue.get("chapter", -1),
                    issue.get("index", -1),
                    issue.get("review_round", -1),
                    issue.get("issue_id", ""),
                ),
            )

        try:
            for review_round in range(1, max_review_rounds + 1):
                overlay_digest = _review_overlay_digest(loaded, target_overrides)
                evidence = BookEvidenceIndex(
                    loaded,
                    all_terms,
                    analysis,
                    target_overrides=target_overrides,
                )
                with debug.round_scope(review_round):
                    debug.log_event(
                        "review_round_started",
                        overlay_digest=overlay_digest,
                        override_count=len(target_overrides),
                    )
                    debug.write_json(
                        "overlay.json",
                        [
                            {
                                "chapter": chapter,
                                "index": index,
                                "target": target,
                            }
                            for (chapter, index), target in sorted(target_overrides.items())
                        ],
                    )
                    latest = self._review_round(
                        loaded,
                        all_terms,
                        evidence,
                        debug,
                        review_round=review_round,
                        target_overrides=target_overrides,
                        progress=progress,
                        review_chapters=review_chapters,
                    )

                    current_issue_keys = {
                        str(issue["issue_key"])
                        for issue in latest.issues
                        if isinstance(issue.get("issue_key"), str)
                    }
                    for patch_record in active_patches.values():
                        if patch_record.get("round", review_round) >= review_round:
                            continue
                        covered_issue_keys = {
                            str(issue_key)
                            for issue_key in patch_record.get("issue_keys", [])
                            if isinstance(issue_key, str)
                        }
                        rereported = sorted(covered_issue_keys & current_issue_keys)
                        not_rereported = sorted(covered_issue_keys - current_issue_keys)
                        for issue_key in not_rereported:
                            blocked_issues.pop(issue_key, None)
                        patch_record["rereported_issue_keys"] = rereported
                        patch_record["not_rereported_issue_keys"] = not_rereported
                        if rereported:
                            patch_record["status"] = "needs_revision"
                            patch_record["failed_review_round"] = review_round
                        else:
                            if patch_record.get("status") != "not_rereported":
                                patch_record["not_rereported_in_round"] = review_round
                            patch_record["status"] = "not_rereported"

                    round_summary: dict[str, Any] = {
                        "review_round": review_round,
                        "overlay_digest": overlay_digest,
                        "override_count": len(target_overrides),
                        "issue_count": len(latest.issues),
                        "conflict_count": len(latest.conflict_groups),
                        "unresolved_conflict_count": len(latest.residual_conflicts),
                        "fallback_agent_count": latest.fallback_agent_count,
                        "clean_streak_before": clean_streak,
                        "blocked_issue_count": len(blocked_issues),
                    }
                    if not latest.issues:
                        if blocked_issues:
                            clean_streak = 0
                            if progress:
                                progress(0, required_clean, "干净确认")
                            termination = "unresolved_fixes"
                            round_summary["clean_streak_after"] = 0
                            round_summary["patch_count"] = 0
                            round_summary["termination"] = termination
                            debug.write_json("summary.json", round_summary)
                            round_summaries.append(round_summary)
                            break
                        clean_streak += 1
                        if progress:
                            progress(clean_streak, required_clean, "干净确认")
                        round_summary["clean_streak_after"] = clean_streak
                        round_summary["patch_count"] = 0
                        if clean_streak >= required_clean:
                            termination = "clean_confirmed"
                            round_summary["termination"] = termination
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        if termination == "clean_confirmed":
                            break
                        continue

                    if clean_streak and progress:
                        progress(0, required_clean, "干净确认")
                    clean_streak = 0
                    round_summary["clean_streak_after"] = 0
                    if not fix_loop:
                        termination = "issues_reported"
                        round_summary["patch_count"] = 0
                        round_summary["termination"] = termination
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        break
                    if fix_rounds >= self.config.pipeline.review_fix_max_rounds:
                        termination = "max_rounds"
                        round_summary["patch_count"] = 0
                        round_summary["termination"] = termination
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        break

                    patches, failures = self._propose_review_patches(
                        latest,
                        evidence,
                        all_terms,
                        analysis,
                        debug,
                        review_round=review_round,
                        fix_round=fix_rounds + 1,
                        progress=progress,
                    )
                    fix_failures.extend(
                        [
                            {
                                **failure,
                                "review_round": review_round,
                            }
                            for failure in failures
                        ]
                    )
                    register_blocked(
                        latest.issues,
                        [
                            {
                                **failure,
                                "review_round": review_round,
                            }
                            for failure in failures
                        ],
                    )
                    round_summary["patch_count"] = len(patches)
                    if not patches:
                        termination = "no_progress"
                        round_summary["fix_failure_count"] = len(failures)
                        round_summary["blocked_issue_count"] = len(blocked_issues)
                        round_summary["termination"] = termination
                        debug.write_json("patches.json", [])
                        debug.write_json("fix_failures.json", failures)
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        break

                    issue_keys_by_id = {
                        str(issue["issue_id"]): str(issue["issue_key"])
                        for issue in latest.issues
                        if isinstance(issue.get("issue_id"), str)
                        and isinstance(issue.get("issue_key"), str)
                    }
                    candidate_overrides = dict(target_overrides)
                    applicable: list[ProvisionalPatch] = []
                    hash_failures: list[dict[str, Any]] = []
                    for patch in patches:
                        location = (patch.chapter, patch.index)
                        current = evidence.segment_ref(*location)
                        if (
                            current is None
                            or ReviewFixer.target_hash(current.target) != patch.before_hash
                        ):
                            failure = {
                                "patch_id": patch.patch_id,
                                "issue_ids": list(patch.issue_ids),
                                "chapter": patch.chapter,
                                "index": patch.index,
                                "status": "failed",
                                "reason": "before_hash_changed",
                                "review_round": review_round,
                            }
                            fix_failures.append(failure)
                            failures.append(failure)
                            hash_failures.append(failure)
                            continue
                        candidate_overrides[location] = patch.after
                        applicable.append(patch)

                    register_blocked(
                        latest.issues,
                        hash_failures,
                    )
                    round_summary["fix_failure_count"] = len(failures)
                    round_summary["blocked_issue_count"] = len(blocked_issues)
                    candidate_digest = _review_overlay_digest(
                        loaded,
                        candidate_overrides,
                    )
                    debug.write_json(
                        "patches.json",
                        [patch.as_dict() for patch in patches],
                    )
                    debug.write_json("fix_failures.json", failures)
                    round_summary["candidate_overlay_digest"] = candidate_digest
                    round_summary["applicable_patch_count"] = len(applicable)
                    if not applicable or candidate_digest == overlay_digest:
                        termination = "no_progress"
                        round_summary["termination"] = termination
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        break
                    if candidate_digest in seen_overlays:
                        termination = "cycle_detected"
                        for patch in applicable:
                            record = {
                                **patch.as_dict(),
                                "issue_keys": sorted(
                                    {
                                        issue_keys_by_id[issue_id]
                                        for issue_id in patch.issue_ids
                                        if issue_id in issue_keys_by_id
                                    }
                                ),
                                "status": "rejected_cycle",
                            }
                            patch_records.append(record)
                        round_summary["termination"] = termination
                        debug.write_json("summary.json", round_summary)
                        round_summaries.append(round_summary)
                        break

                    fix_rounds += 1
                    for patch in applicable:
                        location = (patch.chapter, patch.index)
                        previous = active_patches.get(location)
                        record = patch.as_dict()
                        record["issue_keys"] = sorted(
                            {
                                issue_keys_by_id[issue_id]
                                for issue_id in patch.issue_ids
                                if issue_id in issue_keys_by_id
                            }
                        )
                        if previous is not None:
                            previous["status"] = "superseded"
                            previous["superseded_by"] = patch.patch_id
                        patch_records.append(record)
                        active_patches[location] = record
                    target_overrides = candidate_overrides
                    seen_overlays.add(candidate_digest)
                    round_summary["fix_round"] = fix_rounds
                    debug.write_json("summary.json", round_summary)
                    round_summaries.append(round_summary)
            else:
                termination = "max_rounds"

            if latest is None:  # pragma: no cover - max_review_rounds 至少为 1
                raise RuntimeError("Review loop finished without a review round")

            unresolved = effective_issues(latest)
            final_conflicts = _review_unresolved_conflict_records(unresolved)
            final_residual_conflicts = [
                record
                for record in final_conflicts
                if record.get("arbitration", {}).get("status") == "unresolved"
            ]
            final_fallback_agent_count = _review_unresolved_fallback_count(unresolved)
            initial_issues, dismissed = debug.result_snapshots()
            debug.write_json("rounds/final/initial_issues.json", initial_issues)
            debug.write_json("rounds/final/dismissed_issues.json", dismissed)
            debug.write_json(
                "rounds/final/pre_arbitration_issues.json",
                latest.pre_arbitration_issues,
            )
            debug.write_json(
                "rounds/final/arbitration_superseded_issues.json",
                latest.arbitration_superseded,
            )
            debug.write_json(
                "rounds/final/residual_conflicts.json",
                [
                    {
                        "conflict_id": record["conflict_id"],
                        "consistency_key": record["consistency_key"],
                        "issue_ids": record["issue_ids"],
                    }
                    for record in final_residual_conflicts
                ],
            )
            debug.write_json("rounds/final/conflicts.json", final_conflicts)
            debug.write_json("rounds/final/patch-history.json", patch_records)
            debug.write_json(
                "rounds/final/not_rereported_patches.json",
                [patch for patch in patch_records if patch["status"] == "not_rereported"],
            )
            debug.write_json(
                "rounds/final/unresolved_issues.json",
                unresolved,
            )
            debug.write_json("rounds/final/fix_failures.json", fix_failures)
            debug.write_json("rounds/final/rounds.json", round_summaries)
            debug.write_json(
                "rounds/final/shadow_targets.json",
                [
                    {
                        "chapter": chapter,
                        "index": index,
                        "target": target,
                    }
                    for (chapter, index), target in sorted(target_overrides.items())
                ],
            )
            public_issues = _review_public_issues(unresolved)
            changes = _review_net_changes(
                loaded,
                target_overrides,
                patch_records,
                active_patches,
            )
            summary = {
                "initial_issue_count": len(initial_issues),
                "dismissed_issue_count": len(dismissed),
                "pre_arbitration_issue_count": len(latest.pre_arbitration_issues),
                "arbitration_superseded_count": len(latest.arbitration_superseded),
                "issue_count": len(public_issues),
                "conflict_count": len(final_conflicts),
                "unresolved_conflict_count": len(final_residual_conflicts),
                "fallback_agent_count": final_fallback_agent_count,
                "review_round_count": len(round_summaries),
                "fix_round_count": fix_rounds,
                "patch_count": len(patch_records),
                "change_count": len(changes),
                "not_rereported_patch_count": sum(
                    patch["status"] == "not_rereported" for patch in patch_records
                ),
                "shadow_override_count": len(target_overrides),
                "blocked_issue_count": len(blocked_issues),
                "clean_streak": clean_streak,
            }
            debug.write_json("rounds/final/summary.json", summary)
            result = debug.finish(
                status="completed",
                termination=termination,
                summary=summary,
                issues=public_issues,
                changes=changes,
            )
            usage = save_review_usage()
            store.log_event(
                "review_finished",
                review_id=debug.review_id,
                review_dir=debug.run_dir,
                status="completed",
                termination=termination,
                issue_count=len(public_issues),
                change_count=len(changes),
            )
            return ReviewOutcome(
                run_dir=debug.run_dir,
                result=result,
                usage=usage,
            )
        except Exception as error:
            initial_issues, dismissed = debug.result_snapshots()
            partial_issues = effective_issues(latest) if latest is not None else []
            public_issues = _review_public_issues(partial_issues)
            partial_changes = _review_net_changes(
                loaded,
                target_overrides,
                patch_records,
                active_patches,
            )
            debug.write_json("rounds/final/initial_issues.json", initial_issues)
            debug.write_json("rounds/final/dismissed_issues.json", dismissed)
            debug.write_json(
                "rounds/final/partial_issues.json",
                partial_issues,
            )
            debug.write_json("rounds/final/partial_patches.json", patch_records)
            debug.write_json("rounds/final/fix_failures.json", fix_failures)
            debug.finish(
                status="failed",
                termination="error",
                summary={
                    "issue_count": len(public_issues),
                    "change_count": len(partial_changes),
                    "conflict_count": (len(latest.conflict_groups) if latest is not None else 0),
                    "fallback_agent_count": (
                        latest.fallback_agent_count if latest is not None else 0
                    ),
                },
                issues=public_issues,
                changes=partial_changes,
                error={
                    "code": str(getattr(error, "reason", None) or type(error).__name__),
                    "error_type": type(error).__name__,
                },
            )
            save_review_usage()
            store.log_event(
                "review_finished",
                review_id=debug.review_id,
                review_dir=debug.run_dir,
                status="failed",
                termination="error",
                issue_count=len(public_issues),
                change_count=len(partial_changes),
                error_type=type(error).__name__,
                error_code=str(getattr(error, "reason", None) or type(error).__name__),
            )
            raise

    def _review_chapter(
        self,
        text_segs,
        terms,
        *,
        chapter_index: int | None = None,
        evidence: BookEvidenceIndex | None = None,
        debug: ReviewRunStore | None = None,
        target_overrides: Mapping[tuple[int, int], str] | None = None,
        review_round: int | None = None,
        on_chunk_finished: Callable[[int], None] | None = None,
    ) -> list[dict]:
        """把一章切成连续块并行审校，返回映射到章内段号的问题。

        块 = 连续段序列（约 3 倍翻译批大小，减少调用次数与重复注入的输入 token）；
        块内 reviewer 返回的 index 是块内下标，加块首段偏移映射回章内段号；
        越界 index 直接丢弃（模型幻觉防御）。各块只读固定译文和术语快照，
        可并行调用；结构化输出畸形时递归拆半，单段按配置有限重试；
        结果始终按原块顺序合并，保持确定性。
        """
        budget = self.config.segment.max_chars_per_batch * 3
        chunks = self._pack_contiguous(text_segs, budget)
        if not chunks:
            return []

        jobs: list[tuple[int, list]] = []
        base = 0
        for chunk in chunks:
            jobs.append((base, chunk))
            base += len(chunk)

        recovery_events: list[dict[str, Any]] = []
        recovery_lock = Lock()

        def record_recovery(event: str, **data: Any) -> None:
            """线程安全地暂存恢复事件，待并行任务结束后由主线程写日志。"""
            with recovery_lock:
                recovery_events.append({"event": event, **data})

        def review_once(chunk_base: int, chunk: list, *, attempt: int = 1) -> list[dict]:
            """调用一次审校，并把合法块内索引映射为章内索引。"""
            srcs = [s.source for s in chunk]
            overrides = target_overrides or {}
            # 与 translator 的章级裁剪同机制：只注入本 chunk 源文命中的词条，
            # 避免全量术语表（可 >100k 字元）主导每个审校请求的 prompt。
            chunk_terms = GlossaryStore.terms_in(terms, "\n".join(srcs))

            def target_for(local_index: int, segment) -> str:
                """读取本轮影子译文；无章位置时回退正式译文。"""
                if chapter_index is None:
                    return segment.target or ""
                return overrides.get(
                    (chapter_index, chunk_base + local_index),
                    segment.target or "",
                )

            tgts = [target_for(local_index, segment) for local_index, segment in enumerate(chunk)]
            local_issues: list[dict] = []
            initial_trace: dict[str, Any] | None = None
            initial_path = ""
            if debug is not None:
                round_prefix = f"r{review_round}-" if review_round is not None else ""
                initial_id = (
                    f"initial-{round_prefix}ch{chapter_index}-base{chunk_base}"
                    f"-n{len(chunk)}-attempt{attempt}"
                )
                initial_path = f"initial/{initial_id}.json"
                initial_trace = {
                    "agent_id": initial_id,
                    "chapter": chapter_index,
                    "chunk_base": chunk_base,
                    "segment_count": len(chunk),
                    "attempt": attempt,
                    "status": "running",
                }
                debug.write_json(initial_path, initial_trace)

            def trace(event: str, data: dict[str, Any]) -> None:
                """逐步保存初审完整请求、原始响应或服务错误。"""
                if debug is None or initial_trace is None:
                    return
                initial_trace[event] = data
                debug.write_json(initial_path, initial_trace)

            try:
                review_result = self.reviewer.review_result(
                    srcs,
                    tgts,
                    chunk_terms,
                    trace=trace if debug is not None else None,
                )
            except Exception as error:
                if debug is not None and initial_trace is not None:
                    initial_trace["status"] = "failed"
                    initial_trace["error"] = error_record(error)
                    debug.write_json(initial_path, initial_trace)
                raise
            if review_result.repaired:
                record_recovery(
                    "review_json_repaired",
                    start_index=chunk_base,
                    count=len(chunk),
                )
            for it in review_result.issues:
                it = dict(it)
                idx = it.get("index")
                if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(chunk):
                    it["index"] = idx
                    local_issues.append(it)
                else:
                    raise ReviewOutputError("invalid_issue_index")
            if debug is not None and initial_trace is not None:
                initial_trace["status"] = "finished"
                initial_trace["json_repaired"] = review_result.repaired
                initial_trace["issues"] = local_issues
                debug.write_json(initial_path, initial_trace)
                if chapter_index is not None:
                    debug.record_initial_issues(
                        chapter=chapter_index,
                        chunk_base=chunk_base,
                        issues=local_issues,
                    )

            dismissed: list[dict[str, Any]] = []
            fallback_reason = ""
            if (
                local_issues
                and evidence is not None
                and debug is not None
                and self.config.pipeline.review_agent_loop
                and chapter_index is not None
            ):
                outcome = ReviewAgentLoop(
                    self.client,
                    self.config,
                    evidence,
                    debug,
                ).review_chunk(
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    sources=srcs,
                    targets=tgts,
                    initial_issues=local_issues,
                    review_round=review_round,
                )
                local_issues = outcome.issues
                dismissed = outcome.dismissed
                fallback_reason = outcome.fallback_reason
                debug.record_dismissed(
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    issues=dismissed,
                )

            round_prefix = f"r{review_round}-" if review_round is not None else ""
            chunk_id = f"{round_prefix}ch{chapter_index}-base{chunk_base}-n{len(chunk)}"
            mapped: list[dict[str, Any]] = []
            for issue in local_issues:
                local_index = issue.get("index")
                if (
                    isinstance(local_index, int)
                    and not isinstance(local_index, bool)
                    and 0 <= local_index < len(chunk)
                ):
                    issue = dict(issue)
                    issue["index"] = chunk_base + local_index
                    issue["_chunk_id"] = chunk_id
                    if fallback_reason:
                        issue["fallback_reason"] = fallback_reason
                    mapped.append(issue)
            if debug is not None:
                debug.log_event(
                    "review_leaf_finished",
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    segment_count=len(chunk),
                    initial_issue_count=len(review_result.issues),
                    final_issue_count=len(mapped),
                    dismissed_count=len(dismissed),
                    fallback=bool(fallback_reason),
                )
            return mapped

        def review_adaptive(chunk_base: int, chunk: list) -> list[dict]:
            """畸形输出时缩小请求；单段仍失败才进行有限同输入重试。"""
            try:
                return review_once(chunk_base, chunk)
            except (ReviewOutputError, EmptyContentError) as error:
                if len(chunk) > 1:
                    mid = len(chunk) // 2
                    record_recovery(
                        "review_chunk_split",
                        start_index=chunk_base,
                        count=len(chunk),
                        left_count=mid,
                        right_count=len(chunk) - mid,
                        reason=error.reason,
                    )
                    return review_adaptive(chunk_base, chunk[:mid]) + review_adaptive(
                        chunk_base + mid, chunk[mid:]
                    )

                last_error = error
                retries = self.config.pipeline.review_output_retries
                for attempt in range(1, retries + 1):
                    record_recovery(
                        "review_singleton_retry",
                        start_index=chunk_base,
                        count=1,
                        attempt=attempt,
                        max_retries=retries,
                        reason=last_error.reason,
                    )
                    try:
                        result = review_once(chunk_base, chunk, attempt=attempt + 1)
                    except (
                        ReviewOutputError,
                        EmptyContentError,
                    ) as retry_error:
                        last_error = retry_error
                        continue
                    record_recovery(
                        "review_singleton_recovered",
                        start_index=chunk_base,
                        count=1,
                        attempt=attempt,
                    )
                    return result
                record_recovery(
                    "review_singleton_failed",
                    start_index=chunk_base,
                    count=1,
                    attempts=retries + 1,
                    reason=last_error.reason,
                )
                raise last_error

        def review_one(job: tuple[int, list]) -> list[dict]:
            """审校一个初始连续块，并在必要时执行局部恢复。"""
            chunk_base, chunk = job
            return review_adaptive(chunk_base, chunk)

        workers = min(
            max(1, self.config.pipeline.review_concurrency),
            len(jobs),
        )
        try:
            if workers == 1:
                results = []
                for job in jobs:
                    results.append(review_one(job))
                    if on_chunk_finished:
                        on_chunk_finished(len(job[1]))
            else:
                ordered_results: list[list[dict] | None] = [None] * len(jobs)
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futures = {
                        ex.submit(review_one, job): (position, len(job[1]))
                        for position, job in enumerate(jobs)
                    }
                    for future in as_completed(futures):
                        position, segment_count = futures[future]
                        ordered_results[position] = future.result()
                        if on_chunk_finished:
                            on_chunk_finished(segment_count)
                results = [result for result in ordered_results if result is not None]
        finally:
            if debug is not None:
                with recovery_lock:
                    event_order = {
                        "review_json_repaired": 0,
                        "review_chunk_split": 0,
                        "review_singleton_retry": 1,
                        "review_singleton_recovered": 2,
                        "review_singleton_failed": 2,
                    }
                    pending_events = sorted(
                        recovery_events,
                        key=lambda row: (
                            row.get("start_index", -1),
                            -row.get("count", 0),
                            event_order.get(row.get("event", ""), 99),
                            row.get("attempt", 0),
                        ),
                    )
                for row in pending_events:
                    event = row["event"]
                    payload = {
                        "chapter": chapter_index,
                        **{key: value for key, value in row.items() if key != "event"},
                    }
                    debug.log_event(event, **payload)
        return [issue for chunk_issues in results for issue in chunk_issues]

    @staticmethod
    def _pack_contiguous(segs, budget: int) -> list[list]:
        """按源文字符预算把段保序打包成若干连续块。"""
        chunks: list[list] = []
        cur: list = []
        size = 0
        for s in segs:
            if cur and size + len(s.source) > budget:
                chunks.append(cur)
                cur, size = [], 0
            cur.append(s)
            size += len(s.source)
        if cur:
            chunks.append(cur)
        return chunks

    def _run_chapter_polish_pass(
        self,
        ci: int,
        store: RunStore,
        chapter: Chapter,
        text_segs: list[Segment],
        term_snapshot: list,
        style: str,
    ) -> None:
        """章末潤色遍（polished 段級解耦模型）。

        對未潤色段（polished is False）按字元預算打包成子批，逐子批呼叫
        ``Polisher.rewrite``；成功 → 置 ``polished=True`` 並 ``save_chapter``
        增量落盤。子批失敗（PolisherError / EmptyContentError）→ 記
        ``polish_deferred`` 事件、該子批保持 False、**其餘子批繼續**。
        潤色遍結果不影響章完成狀態（翻譯完成即 DONE）。
        """
        unpolished = [s for s in text_segs if s.polished is False]
        if not unpolished:
            return
        sub_batches = self._pack_contiguous(
            unpolished, self.config.segment.max_chars_per_batch
        )
        for sub in sub_batches:
            sources = [s.source for s in sub]
            targets = [s.target or "" for s in sub]
            try:
                polished_targets = self.polisher.rewrite(
                    "polish",
                    targets,
                    sources=sources,
                    glossary_terms=term_snapshot,
                    style=style,
                )
            except (PolisherError, EmptyContentError) as error:
                code = getattr(error, "reason", None) or type(error).__name__
                store.log_event(
                    "polish_deferred",
                    chapter=ci,
                    reason=str(code),
                    start_index=sub[0].index,
                    count=len(sub),
                )
                continue
            for s, new_t in zip(sub, polished_targets):
                s.target = new_t
                s.polished = True
            store.save_chapter(chapter)

    def _process_batch(
        self,
        batch,
        terms,
        ctx_text: str,
        style: str,
        book_synopsis: str = "",
        chapter_digest: str = "",
        nlp_annotations: str = "",
    ) -> _BatchResult:
        """单个批次：整批翻译。

        每段都在自身上下文里翻译，不跨位置复用译文（避免丢失语境信息）。
        全书概览/本章梗概作为恒定前缀注入，让译者把握全局。
        标点规范化在章末统一执行，以维持跨段引号状态。
        LLM 审校不在翻译批内做；全书完成后由独立 Review 阶段统一执行。
        润色与翻译解耦：本方法只产出译文（polished=False），章末独立润色遍
        按 pipeline.polish 配置对未润色段送 LLM；章节级精修用独立 polish 命令。
        """
        # F2：优先用内联标注后的 source_annotated；未修正段回退原始 source（堵 None 致命）。
        sources = [s.source_annotated or s.source for s in batch]
        targets = self.translator.translate_batch(
            sources,
            glossary_terms=terms,
            style=style,
            context=ctx_text,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            nlp_annotations=nlp_annotations,
        )

        bt_samples: list[tuple[str, str]] = []
        rate = self.config.pipeline.backtranslate_sample
        if rate > 0:
            for s, t in zip(sources, targets):
                if random.random() < rate:
                    bt_samples.append((s, t or ""))

        return _BatchResult(targets=targets, bt_samples=bt_samples)

    # ── 可选步骤 / 连续全流程 ────────────────────────────────────────────────
    ALL_STEPS = ("translate", "review", "qa", "report", "assemble")

    def run_review(
        self,
        input_path: str,
        *,
        chapter: int | None = None,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """执行只读 Review（全书或指定章），保存正式结果、事件与用量。

        ``chapter`` 非 None 时工作项限该章，证据索引仍为全书；record 存
        双 digest（subject=章 / context=全书）。
        """
        store = self._locate_existing_store(input_path, progress=progress)
        with store.lock():
            manifest = store.load_manifest()
            self._apply_language(manifest.get("source_lang") or self.config.source_lang)
            terms = GlossaryStore.load_active_readonly(store.glossary_path)
            outcome = self._run_review_session(
                store,
                terms,
                progress=progress,
                chapter=chapter,
            )
        return {
            "store": store,
            "review_issues": outcome.issues,
            "review_changes": outcome.changes,
            "review_result": outcome.result,
            "review_dir": outcome.run_dir,
        }

    def run_polish(
        self,
        input_path: str,
        *,
        chapter: int,
        mode: str = "polish",
        full: bool = False,
        progress: ProgressFn | None = None,
    ) -> PolishOutcome:
        """章节级 polish（mutation stage）：同拓扑改写指定章 target 并记录快照。

        流程（store.lock() 内）：load_chapter → status gate → before 快照 →
        依 mode 调用 Polisher（等长契约）→ 覆写正文 → after 快照 + 章/全书
        digest。任何错误在覆写前抛出：stage 标 failed、正文未写、快照即回滚源。

        段级解耦：章内存在 ``polished is False`` 段且非 ``full`` 时，只对这些段
        送 LLM（其余原样通过等长契约、target 不变），成功即翻 ``polished=True``；
        无 False 段或 ``full=True`` 时全章照旧（全部段送 LLM）。
        """
        store = self._locate_existing_store(input_path, progress=progress)
        self.polisher.run_dir = store.run_dir
        with store.lock():
            manifest = store.load_manifest()
            self._apply_language(manifest.get("source_lang") or self.config.source_lang)
            chapter_status = next(
                (
                    item["status"]
                    for item in manifest.get("chapters", [])
                    if item["index"] == chapter
                ),
                None,
            )
            if chapter_status != STATUS_DONE:
                raise ValueError(
                    f"章节 {chapter} 尚未完成翻译（status={chapter_status or 'unknown'}），"
                    "无法润色。请先完成该章翻译。"
                )
            chapter_obj = store.load_chapter(chapter)
            analysis = store.load_analysis() or {}
            style = self.analyzer.style_brief(analysis)
            terms = GlossaryStore.load_active_readonly(store.glossary_path)
            if self.config.pipeline.glossary_scope == "chapter":
                src_text = "\n".join(s.source for s in chapter_obj.text_segments)
                hit = {t.source for t in GlossaryStore.terms_in(terms, src_text)}
                term_snapshot = [t for t in terms if t.source in hit]
            else:
                term_snapshot = terms

            if mode not in POLISH_MODES:
                raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")

            text_segs = chapter_obj.text_segments
            # 段级解耦：非 full 且存在未润色段 → 只补跑这些段；否则全章。
            has_false = any(s.polished is False for s in text_segs)
            use_subset = (not full) and has_false
            if use_subset:
                sub_segs = [s for s in text_segs if s.polished is False]
            else:
                sub_segs = text_segs
            targets = [s.target or "" for s in sub_segs]
            sources = [s.source for s in sub_segs]
            run = PolishRunStore(store.run_dir)
            run.start(chapter=chapter, before=chapter_obj.to_dict())
            store.log_event(
                "polish_started",
                polish_id=run.polish_id,
                polish_dir=run.run_dir,
                chapter=chapter,
                mode=mode,
                subset=use_subset,
                segment_count=len(targets),
            )
            usage_before = self.client.usage_summary()
            try:
                polished = self.polisher.rewrite(
                    mode,
                    targets,
                    sources=sources,
                    glossary_terms=term_snapshot,
                    style=style,
                )
                for segment, new_target in zip(sub_segs, polished):
                    segment.target = new_target
                    segment.polished = True
                # 全部校验通过后才覆写正文（原子写，失败不会留下半成品）。
                store.save_chapter(chapter_obj)
                run.write_after(chapter_obj.to_dict())
                subject_digest = content_digest([chapter_obj])
                loaded = [
                    store.load_chapter(item["index"]) for item in manifest.get("chapters", [])
                ]
                context_digest = content_digest(loaded)
                result = run.finish(
                    status="succeeded",
                    termination="completed",
                    summary={
                        "mode": mode,
                        "segment_count": len(targets),
                    },
                    subject_content_digest=subject_digest,
                    context_content_digest=context_digest,
                )
                usage = usage_delta(self.client.usage_summary(), usage_before)
                run.save_usage(usage)
                self._flush_usage(store, scope="polish")
                store.log_event(
                    "polish_finished",
                    polish_id=run.polish_id,
                    polish_dir=run.run_dir,
                    chapter=chapter,
                    mode=mode,
                    status="succeeded",
                    segment_count=len(targets),
                    subject_digest=subject_digest,
                    context_digest=context_digest,
                )
                return PolishOutcome(run_dir=run.run_dir, result=result, usage=usage)
            except Exception as error:  # noqa: BLE001 - 必须记录失败 stage 后保留原始异常
                usage = usage_delta(self.client.usage_summary(), usage_before)
                run.save_usage(usage)
                code = getattr(error, "reason", None) or type(error).__name__
                run.finish(
                    status="failed",
                    termination="error",
                    summary={"mode": mode, "segment_count": len(targets)},
                    subject_content_digest="",
                    context_content_digest="",
                    error={
                        "code": str(code),
                        "error_type": type(error).__name__,
                    },
                )
                self._flush_usage(store, scope="polish")
                store.log_event(
                    "polish_finished",
                    polish_id=run.polish_id,
                    polish_dir=run.run_dir,
                    chapter=chapter,
                    mode=mode,
                    status="failed",
                    error_code=str(code),
                    error_type=type(error).__name__,
                )
                raise

    def run_steps(
        self,
        input_path: str,
        steps,
        *,
        progress: ProgressFn | None = None,
        out_format: str = "epub",
        out_path: str | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """按需执行步骤子集（可单选可全选）。steps ⊆ ALL_STEPS。"""
        steps = set(steps)
        run_steps_input = sorted(steps)
        if steps == {"review"}:
            reviewed = self.run_review(input_path, progress=progress)
            return {
                "store": reviewed["store"],
                "output": None,
                "outputs": [],
                "report": None,
                "review_issues": reviewed["review_issues"],
                "review_changes": reviewed["review_changes"],
                "review_result": reviewed["review_result"],
                "review_dir": reviewed["review_dir"],
                "qa_issues": [],
            }

        if "translate" in steps:
            store = self.run(input_path, progress=progress)
        else:
            store = self.prepare(input_path, progress=progress)
            m = store.load_manifest()
            self._apply_language(m.get("source_lang") or self.config.source_lang)
        with store.lock():
            return self._finish_steps_locked(
                store,
                input_path=input_path,
                steps=steps,
                run_steps_input=run_steps_input,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                pdf_engine=pdf_engine,
            )

    def _finish_steps_locked(
        self,
        store: RunStore,
        *,
        input_path: str,
        steps: set[str],
        run_steps_input: list[str],
        progress: ProgressFn | None,
        out_format: str,
        out_path: str | None,
        pdf_engine: str,
    ) -> dict[str, Any]:
        """在书级锁内执行 QA、报告和导出收尾步骤并返回结果汇总。"""
        from ..agents.consistency import ConsistencyChecker
        from ..assemble.report import build_report
        from ..assemble.writer import assemble, bilingual_out_path

        store.log_event("run_steps_started", steps=run_steps_input, input_path=input_path)

        glossary = (
            GlossaryStore(store.glossary_path) if {"qa", "report"}.intersection(steps) else None
        )
        review_issues: list[dict] = []
        review_changes: list[dict] = []
        review_result: dict[str, Any] | None = None
        review_dir: str | None = None
        qa_issues: list[dict] = []
        report: dict[str, Any] | None = None
        try:
            if "review" in steps:
                # 先保存此前阶段的增量，使会话 usage.json 只包含 Review 调用。
                self._flush_usage(store, scope="pipeline")
                outcome = self._run_review_session(
                    store,
                    (
                        glossary.terms_active()
                        if glossary is not None
                        else GlossaryStore.load_active_readonly(store.glossary_path)
                    ),
                    progress=progress,
                )
                review_issues = outcome.issues
                review_changes = outcome.changes
                review_result = outcome.result
                review_dir = outcome.run_dir

            if "qa" in steps:
                if glossary is None:  # pragma: no cover - 由 needs 条件保证
                    raise RuntimeError("QA 需要术语库")
                if progress:
                    progress(0, 0, "一致性 QA…")
                qa_issues = ConsistencyChecker(self.client, self.config).check(store, glossary)
                store.log_event(
                    "consistency_qa_finished",
                    issue_count=len(qa_issues),
                    issues=qa_issues,
                )

            self._flush_usage(store, scope="pipeline")
            if "report" in steps:
                if glossary is None:  # pragma: no cover - 由 needs 条件保证
                    raise RuntimeError("报告生成需要术语库")
                if progress:
                    progress(0, 0, "生成报告…")
                report = build_report(store, glossary)
                report["consistency_issues"] = qa_issues
                store.save_report(report)
                store.log_event("report_saved", path=store.report_path)
        finally:
            if glossary is not None:
                glossary.close()
            self._flush_usage(store, scope="pipeline")

        outputs: list[str] = []
        if "assemble" in steps:
            if progress:
                progress(0, 0, "回填译文…")
            out_cfg = self.config.output
            do_mono, do_bilingual = out_cfg.mono, out_cfg.bilingual
            if not do_mono and not do_bilingual:
                do_mono = True  # 兜底：mono/bilingual 都关时至少产一个单语产物
            if do_mono:
                outputs.append(
                    assemble(
                        store,
                        input_path,
                        out_path=out_path,
                        out_format=out_format,
                        bilingual=False,
                        about_page=out_cfg.about_page,
                        pdf_engine=pdf_engine,
                    )
                )
            if do_bilingual:
                bi_out_path = bilingual_out_path(out_path) if out_path else None
                outputs.append(
                    assemble(
                        store,
                        input_path,
                        out_path=bi_out_path,
                        out_format=out_format,
                        bilingual=True,
                        order=out_cfg.bilingual_order,
                        preserve_source_style=(out_cfg.bilingual_preserve_source_style),
                        about_page=out_cfg.about_page,
                        pdf_engine=pdf_engine,
                    )
                )
            store.log_event("assembled", outputs=outputs, out_format=out_format)

        store.log_event(
            "run_steps_finished",
            steps=run_steps_input,
            outputs=outputs,
            qa_issue_count=len(qa_issues),
        )
        return {
            "store": store,
            "output": outputs[0] if outputs else None,
            "outputs": outputs,
            "report": report,
            "review_issues": review_issues,
            "review_changes": review_changes,
            "review_result": review_result,
            "review_dir": review_dir,
            "qa_issues": qa_issues,
        }

    def run_all(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
        out_format: str = "epub",
        out_path: str | None = None,
        do_qa: bool | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """翻译 → 最终审校 → 一致性 QA → 报告 → 回填，返回结果汇总。"""
        steps = {"translate", "report", "assemble"}
        if self.config.pipeline.review:
            steps.add("review")
        if do_qa if do_qa is not None else self.config.pipeline.consistency_qa:
            steps.add("qa")
        return self.run_steps(
            input_path,
            steps,
            progress=progress,
            out_format=out_format,
            out_path=out_path,
            pdf_engine=pdf_engine,
        )

"""HanLP 本地標註：tok + pos + ner，依 source_lang 切換模型。

prepare --nlp 使用。模型 lazy load、進程內單例（module-level cache）；
zh / ja 各一 MTL 模型，輸出統一正規化為 ``{tok, pos, ner}``。EOS 句分割
（``token_eos: yes``）為**可選投影**：對每段 source 產生語言學句界
``segments[].sentences``（寫入者僅本 runner），EOS 停用/失敗時不寫欄位。

模型授權：zh/ja 模型均為 CC BY-NC-SA 4.0（僅供研究/教學）——商用請改用
jieba（MIT）等方案；本模組只做標註，不把授權寫入任何產物。
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from typing import Any

from ..config import NlpConfig
from ..pipeline.runstore import source_chapter_digest
from .errors import UnsupportedLanguageError

#: 模組 logger（內部除錯用；EOS 載入/預測失敗記 warning，不配置 logging）。
_LOGGER = logging.getLogger(__name__)

#: 依 source_lang 選擇的 HanLP MTL 模型（註冊名，lazy load）。
_MODELS = {
    "zh": "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH",
    "ja": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
}

#: 已知可用 MTL 模型白名單（覆寫驗證用）。
_KNOWN_MODELS = {
    "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH",
    "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH",
    "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
}

#: 依 source_lang 選擇的 EOS 句分割模型（zh/ja 共用多語模型，lazy load）。
_EOS_MODELS = {
    "zh": "UD_CTB_EOS_MUL",
    "ja": "UD_CTB_EOS_MUL",
}

#: 已知可用 EOS 模型白名單。
_KNOWN_EOS_MODELS = {
    "UD_CTB_EOS_MUL",
}


def _validate_model_name(name: str) -> None:
    """驗證模型名是否在白名單內；未知則拋出明確錯誤（不靜默 fallback）。"""
    if name not in _KNOWN_MODELS:
        raise ValueError(
            f"未知 HanLP MTL 模型名：{name}\n可用模型：{', '.join(sorted(_KNOWN_MODELS))}"
        )


def _eos_model_name_for(lang: str, nlp_config: NlpConfig | None) -> str | None:
    """EOS 啟用（token_eos == "yes"）時回傳對應模型名（白名單校驗）；否則 None。"""
    if nlp_config is None or nlp_config.token_eos != "yes":
        return None
    model_name = _EOS_MODELS.get(lang)
    if model_name is not None and model_name not in _KNOWN_EOS_MODELS:
        raise ValueError(
            f"未知 HanLP EOS 模型名：{model_name}\n可用模型：{', '.join(sorted(_KNOWN_EOS_MODELS))}"
        )
    return model_name


#: POS 標籤以名詞類前綴開頭即視為名詞（zh=CTB 的 NN/NR/NT，ja=NPCMJ 的 N/NPR/N-MENTION）。
_NOUN_PREFIX = "N"

#: 名詞聚合上限：章級提示注入只取 top N，避免把整個 prompt 塞滿。
_TOP_NOUNS = 50
_TOP_ENTITIES = 50

#: 過濾單字 token（人名/身體詞幾乎都是 ≥2 字，單字多為助詞雜訊）。
_MIN_TOKEN_LENGTH = 2

#: 進程內模型單例快取（lazy load；同一進程只載入一次模型）。
_PIPE_CACHE: dict[str, Any] = {}

ProgressFn = Callable[[int, int, str], None]


def _noun_tag(tag: str) -> bool:
    """判斷 POS 標籤是否為名詞類。"""
    return bool(tag) and tag.startswith(_NOUN_PREFIX)


def _model_language(source_lang: str) -> str:
    """將 BCP 47/底線語言碼歸一為 HanLP 模型註冊表使用的主語言碼。"""
    return (source_lang or "").lower().replace("_", "-").split("-", 1)[0]


def analyzer_id_for(
    source_lang: str,
    nlp_config: NlpConfig | None = None,
    dict_identity: str | None = None,
) -> str | None:
    """返回指定语言对应的分析器标识（复合身份）；不支援语言或 MTL 停用时返回 None。

    复合格式（T04 REDESIGN，主上裁示 A 案）：
    ``"<mtl>"`` → ``"<mtl>|eos:<eos_model>"`` → 可再附
    ``"<mtl>|eos:<eos_model>|dict:<dict_identity>"``（dict 段 = NER 修正
    身分；dict 變 → analyzer_id 變 → sidecar 判無效重標註 → NER 變 →
    nlp_digest 變 → 重譯窗口）。**空 dict（無修正）→ 不附 dict 段，與現況
    byte 相同**（既有 sidecar 不因此失效）。

    ``dict_identity`` 由 T06 注入端計算（hash(手動白名單 + corrections
    ner_dict_tags revision/內容)）；本函式只負責併入複合身分。

    若 ``nlp_config`` 提供模型覆写，验证白名单后回传覆写值（sidecar 校验链不破）。
    """
    lang = _model_language(source_lang)
    if nlp_config is not None and nlp_config.token_mtl == "no":
        return None
    if nlp_config is not None:
        override = nlp_config.models.get(lang)
        if override is not None:
            _validate_model_name(override)
            mtl_id = override
        else:
            mtl_id = _MODELS.get(lang)
    else:
        mtl_id = _MODELS.get(lang)
    if mtl_id is None:
        return None
    parts = [mtl_id]
    eos_name = _eos_model_name_for(lang, nlp_config)
    if eos_name is not None:
        parts.append(f"eos:{eos_name}")
    if dict_identity:
        parts.append(f"dict:{dict_identity}")
    return "|".join(parts)


def aggregate_chapter(segments: list[dict]) -> dict:
    """產生章級詞彙證據：高頻名詞（依 POS）+ NER 實體（去重計數）。

    只依「名詞類標籤前綴」與「NER 實體存在與否」判斷，不硬編碼標籤名。
    輸出欄位：nouns[].surface/occurrence_count, entities[].surface/label/occurrence_count。

    module-level 供 overlay（``refine.apply_pos_overlay``）在修正後
    重聚 lexical_evidence 使用（sidecar 投影一致性）；HanLPRunner 方法委託。
    """
    nouns: Counter[str] = Counter()
    entities: Counter[tuple[str, str]] = Counter()
    for segment in segments:
        tok = segment.get("tok") or []
        pos = segment.get("pos") or []
        for token, tag in zip(tok, pos):
            if isinstance(token, str) and len(token) >= _MIN_TOKEN_LENGTH and _noun_tag(tag):
                nouns[token] += 1
        for ner in segment.get("ner") or []:
            if not isinstance(ner, (list, tuple)) or len(ner) < 2:
                continue
            term, entity_type = ner[0], ner[1]
            if isinstance(term, str) and term and isinstance(entity_type, str):
                entities[(term, entity_type)] += 1
    return {
        "nouns": [
            {"surface": term, "occurrence_count": count}
            for term, count in nouns.most_common(_TOP_NOUNS)
        ],
        "entities": [
            {"surface": term, "label": entity_type, "occurrence_count": count}
            for (term, entity_type), count in entities.most_common(_TOP_ENTITIES)
        ],
    }


class HanLPRunner:
    """依 source_lang 解析源文的 tok/pos/ner，並產生章級聚合清單。"""

    def __init__(
        self,
        source_lang: str,
        nlp_config: NlpConfig | None = None,
        dict_identity: str | None = None,
        dict_tags: dict[tuple[str, ...], tuple[str, ...]] | None = None,
    ):
        """绑定语言；不支持的語言直接抛错（prepare 捕获后警告跳过）。

        ``nlp_config`` 为可选：None 时等同现状（向后兼容）。
        ``token_mtl == "no"`` 时跳过 MTL（不载模型、不产 sidecar）。
        ``models`` 覆写必须在白名单内，否则抛出 ValueError。
        ``dict_identity``（T04 REDESIGN，T06 注入端提供）：NER dict 修正
        身份，并入 analyzer_id 复合身份——dict 变 → analyzer_id 变 →
        sidecar 判无效重标注 → NER 变 → nlp_digest 变 → 重译窗口。
        空值/None → 不附 dict 段（与现状 byte 相同）。
        ``dict_tags``（T06 契约 3 注入端提供）：NER dict_tags（N-gram
        tuple key → 等长 BMESO tuple value），建 pipe 时注入 MTL 的 ner
        task（``pipe.tasks["ner/..."].dict_tags``）；空/None → 不注入。
        """
        normalized_lang = _model_language(source_lang)
        self.source_lang = normalized_lang
        self._nlp_config = nlp_config
        self._mtl_disabled = nlp_config is not None and nlp_config.token_mtl == "no"
        self._dict_identity = dict_identity or None
        self._dict_tags = dict_tags or None

        if self._mtl_disabled:
            self._model_name: str | None = None
        else:
            if normalized_lang not in _MODELS:
                raise UnsupportedLanguageError(source_lang or "?")
            override = nlp_config.models.get(normalized_lang) if nlp_config else None
            if override is not None:
                _validate_model_name(override)
                self._model_name = override
            else:
                self._model_name = _MODELS[normalized_lang]
        self._pipe: Any | None = None
        self._eos_pipe: Any | None = None
        self._eos_ready = False

    @property
    def model_name(self) -> str | None:
        """返回本次使用的模型註冊名（寫入 nlp JSON 供追溯）；MTL 停用時為 None。"""
        return self._model_name

    @property
    def analyzer_id(self) -> str | None:
        """返回分析器标识（复合身份：MTL + 可选 EOS + 可选 dict），写入 nlp JSON 供校验。

        EOS 启用且载入成功 → 附 ``|eos:<eos_model>``；EOS 停用或载入
        失败 → 仅 ``"<mtl>"``（与 v1 之前 byte 相同，既有 sidecar 不因此
        失效）。dict_identity 非空 → 附 ``|dict:<dict_identity>``（T04
        REDESIGN A 案：NER 修正身份并入，空 dict 不附段）。MTL 停用时为 None。
        """
        if self._model_name is None:
            return None
        parts = [self._model_name]
        if self.eos_enabled and self._eos_ready:
            eos_name = self.eos_model_name
            if eos_name is not None:
                parts.append(f"eos:{eos_name}")
        if self._dict_identity:
            parts.append(f"dict:{self._dict_identity}")
        return "|".join(parts)

    @property
    def eos_enabled(self) -> bool:
        """是否啟用 EOS 句分割（token_eos == "yes"）。"""
        return self._nlp_config is not None and self._nlp_config.token_eos == "yes"

    @property
    def eos_model_name(self) -> str | None:
        """返回 EOS 模型名稱（載入用）；未啟用或無對應模型時為 None。"""
        if not self.eos_enabled:
            return None
        return _eos_model_name_for(self.source_lang, self._nlp_config)

    def _ensure_eos_pipe(self) -> Any | None:
        """lazy load 並快取 EOS 句分割管線；失敗 → warning 並降級（不中斷）。

        cache key 含 eos 身份（``eos:<model>``），與 MTL 管線共用
        ``_PIPE_CACHE`` 但不衝突（防 dictionary 污染）。
        失敗時 ``_eos_ready`` 保持 False：analyzer_id 回退為僅 MTL，
        ``sentences`` 不寫入——下次重跑模型可用時自動補上。
        """
        if not self.eos_enabled:
            self._eos_pipe = None
            self._eos_ready = False
            return None
        model_name = self.eos_model_name
        if model_name is None:
            self._eos_pipe = None
            self._eos_ready = False
            return None
        if self._eos_pipe is not None:
            return self._eos_pipe
        cache_key = f"eos:{model_name}"
        if cache_key not in _PIPE_CACHE:
            try:
                import hanlp
            except ImportError as error:
                _LOGGER.warning("EOS 句分割模型載入失敗（未安裝 hanlp）：%s", error)
                self._eos_ready = False
                return None
            try:
                _PIPE_CACHE[cache_key] = hanlp.load(model_name)
            except Exception as error:  # noqa: BLE001 — 降級不中斷，單點失敗不影響 MTL
                _LOGGER.warning("EOS 句分割模型載入失敗（%s）：%s", model_name, error)
                self._eos_ready = False
                return None
        self._eos_pipe = _PIPE_CACHE[cache_key]
        self._eos_ready = True
        return self._eos_pipe

    def _sentence_projection(self, source: str) -> dict[str, list[str]]:
        """對單段源文產生 EOS 句界投影；不可用/失敗/不符 → 空 dict（不寫欄位）。

        排版線索保護（2026-08-13 主上裁示，重排願景）：``\u3000``（U+3000 全形
        空格）是**小段落分隔（≈ 重排的 ``<br/>``）**——EOS ``strip=True`` 會吞掉
        它 → predict 前換佔位符（``\\x01``）保護、predict 後還原，使
        ``"".join(sentences) == source`` 逐字元成立且**排版線索保留**（實測：
        佔位符零干擾 EOS 斷句，5/5 一致；``\u3000`` 落在句首）。

        保真守則：``"".join(sentences) == source`` 才寫入；任何失敗一律
        降級不中斷（``_ask_json`` 默認回退精神：單點失敗不炸管線）。
        """
        if not self._eos_ready or self._eos_pipe is None or not source or not source.strip():
            return {}
        protected = source.replace("\u3000", "\x01")  # 保護排版線索（句首 \u3000）
        try:
            sentences = self._eos_pipe(protected)
        except Exception as error:  # noqa: BLE001 — 降級不中斷
            _LOGGER.warning("EOS 句界預測失敗（segment 略過）：%s", error)
            return {}
        if not isinstance(sentences, list) or not all(
            isinstance(sentence, str) for sentence in sentences
        ):
            return {}
        sentences = [sentence.replace("\x01", "\u3000") for sentence in sentences]
        if not sentences or "".join(sentences) != source:
            return {}
        return {"sentences": sentences}

    def _pipe_cache_key(self) -> str:
        """回傳 MTL pipe 的 cache key（含 dict 段，防跨書/跨 dict 污染）。

        T06 契約 3 第 4 項：NER dict 修正身分併入 cache key——不同
        dict_identity → 不同 pipe 實例（各自注入各自的 dict_tags），
        防跨書污染。**空 dict（無修正）→ 不附加，與現況 byte 相同**
        （既有 pipe 快取不因此失效）。
        """
        key = self._model_name
        if key is None:
            raise RuntimeError("MTL 模型未設定")
        if self._dict_identity:
            key = f"{key}|dict:{self._dict_identity}"
        return key

    def _inject_dict_tags(self, pipe: Any) -> None:
        """把 NER dict_tags 注入 MTL pipe 的 ner task（T06 契約 3 第 3 項）。

        ``pipe.tasks["ner/..."].dict_tags = {...}``——dict_tags 為
        N-gram tuple key → 等長 BMESO tuple value（官方 ner_stl.ipynb
        形狀）。task 名匹配 **裸 ``ner``（ja MTL，runner.py 讀
        ``raw.get("ner")``）或 ``ner/...``（zh MTL ``ner/msra``）**。
        **注入失敗 → raise ValueError（fail-fast，Oracle P0）**：
        analyzer_id 已含 dict 段，若 pipe 未注入則 sidecar 重跑但 NER
        修正無效（主契約失效）——靜默 = 最壞結果，不允許 warning-only
        fallback。空 dict_tags → 不注入（與現況 byte 相同）。
        """
        if not self._dict_tags:
            return
        tasks = getattr(pipe, "tasks", None)
        if not isinstance(tasks, dict):
            raise ValueError("invalid_ner_dict_tags:no_ner_task")
        injected = False
        for name, task in tasks.items():
            if isinstance(name, str) and (name == "ner" or name.startswith("ner/")):
                try:
                    task.dict_tags = self._dict_tags
                except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
                    raise ValueError(
                        f"invalid_ner_dict_tags:ner_task_inject_failed:{name}"
                    ) from error
                injected = True
        if not injected:
            raise ValueError("invalid_ner_dict_tags:no_ner_task")

    def _ensure_pipe(self) -> Any:
        """lazy load 並快取模型管線；hanlp 未安裝時拋出可讀錯誤。"""
        if self._mtl_disabled:
            raise RuntimeError("MTL 標註已停用（token_mtl: no），不載入模型")
        model_name = self._model_name
        if model_name is None:
            raise RuntimeError("MTL 模型未設定")
        if self._pipe is None:
            cache_key = self._pipe_cache_key()
            if cache_key not in _PIPE_CACHE:
                try:
                    import hanlp
                except ImportError as error:
                    raise RuntimeError(
                        "未安裝 hanlp/torch：prepare --nlp 需要 hanlp 2.1.x + torch"
                        "（模型已緩存在 ~/.hanlp）"
                    ) from error
                pipe = hanlp.load(model_name)
                # T06 契約 3：載入後立即注入 NER dict_tags（cache key 含
                # dict 段 → 同 dict 的後續呼叫直接命中已注入的 pipe）。
                self._inject_dict_tags(pipe)
                _PIPE_CACHE[cache_key] = pipe
            self._pipe = _PIPE_CACHE[cache_key]
        return self._pipe

    def parse_segment(self, source: str) -> dict[str, list]:
        """解析單段源文，回傳正規化後的 ``{tok, pos, ner}``（與 tok 對齊）。

        空段直接回空清單，不呼叫模型。MTL 停用時亦回空清單。
        """
        if self._mtl_disabled:
            return {"tok": [], "pos": [], "ner": []}
        if not source or not source.strip():
            return {"tok": [], "pos": [], "ner": []}
        raw = self._ensure_pipe()(source)
        if self.source_lang == "zh":
            tok = raw.get("tok/fine") or []
            pos = raw.get("pos/ctb") or []
            ner = raw.get("ner/msra") or []
        else:
            tok = raw.get("tok/fine") or []
            pos = raw.get("pos/npcmj") or []
            ner = raw.get("ner") or []
        return {"tok": list(tok), "pos": list(pos), "ner": list(ner)}

    def aggregate_chapter(self, segments: list[dict]) -> dict:
        """產生章級詞彙證據（委託 module-level ``aggregate_chapter``）。"""
        return aggregate_chapter(segments)

    def run_document(self, doc, store, progress: ProgressFn | None = None) -> dict:
        """逐章逐段解析源文並落盤 ``nlp/ch{N}.nlp.json``，回傳統計。

        ``store`` 需提供 ``save_nlp_chapter(ci, data)``（RunStore 擴充）。

        冪等：已存在且 sidecar 校驗通過（source_digest/analyzer_id 匹配）的章節
        會被跳過，不重複解析。

        ``token_mtl == "no"`` 時不載模型、不產 sidecar，直接回空統計。

        EOS 啟用時先載入句分割管線（失敗降級不中斷），每段 source 產生
        ``segments[].sentences`` 可選投影（保真守則：拼接 == source 才寫）。

        **T05（2026-08-13）**：sidecar 不再寫 ``schema_version`` / ``source_lang``
        （零讀者）；遍歷 ``chapter.segments`` 全量（含空段）使 sidecar segments
        與 chapter JSON segments 同構（同長、同序、同 index，消費端以 index
        值配對）。
        """
        if self._mtl_disabled:
            return {"chapters": 0, "segments": 0}
        # 提前載入 EOS：analyzer_id 依載入結果決定是否含 eos 段（影響冪等校驗）
        self._ensure_eos_pipe()
        chapters = doc.chapters
        total = len(chapters)
        segment_count = 0
        for index, chapter in enumerate(chapters):
            label = f"NLP 標註：{chapter.title or f'第 {chapter.index + 1} 章'}…"
            if progress:
                progress(index, total, label)
            digest = source_chapter_digest(chapter)
            # 冪等：已存在且校驗通過的章節跳過
            if store.nlp_chapter_is_valid(
                chapter.index, analyzer_id=self.analyzer_id, chapter_obj=chapter
            ):
                continue
            parsed = []
            # T05：遍歷全量 segments（含空段）——空段也產條目（tok/pos/ner 空、
            # sentences 缺省），維持與 chapter JSON segments 同構（不跳過）。
            for segment in chapter.segments:
                parsed.append(
                    {
                        "index": segment.index,
                        **self.parse_segment(segment.source),
                        **self._sentence_projection(segment.source),
                    }
                )
            segment_count += len(parsed)
            store.save_nlp_chapter(
                chapter.index,
                {
                    "chapter": chapter.index,
                    "analyzer_id": self.analyzer_id,
                    "source_digest": digest,
                    "segments": parsed,
                    "lexical_evidence": self.aggregate_chapter(parsed),
                },
            )
        return {"chapters": total, "segments": segment_count}


__all__ = ["HanLPRunner", "ProgressFn", "aggregate_chapter", "analyzer_id_for"]

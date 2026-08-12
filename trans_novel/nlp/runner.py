"""HanLP 本地標註：tok + pos + ner，依 source_lang 切換模型。

prepare --nlp 使用。模型 lazy load、進程內單例（module-level cache）；
zh / ja 各一 MTL 模型，輸出統一正規化為 ``{tok, pos, ner}``。

模型授權：zh/ja 模型均為 CC BY-NC-SA 4.0（僅供研究/教學）——商用請改用
jieba（MIT）等方案；本模組只做標註，不把授權寫入任何產物。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from ..config import NlpConfig
from ..pipeline.runstore import NLP_SCHEMA_VERSION, source_chapter_digest
from .errors import UnsupportedLanguageError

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

#: 依 source_lang 選擇的 EOS 句分割模型（T04 載入/句界專用）。
_EOS_MODELS = {
    "zh": "UD_CTB_EOS_MUL",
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


def analyzer_id_for(source_lang: str, nlp_config: NlpConfig | None = None) -> str | None:
    """返回指定語言對應的分析器標識（模型名稱）；不支援語言或 MTL 停用時返回 None。

    若 ``nlp_config`` 提供模型覆寫，驗證白名單後回傳覆寫值（sidecar 校驗鏈不破）。
    """
    lang = _model_language(source_lang)
    if nlp_config is not None and nlp_config.token_mtl == "no":
        return None
    if nlp_config is not None:
        override = nlp_config.models.get(lang)
        if override is not None:
            _validate_model_name(override)
            return override
    return _MODELS.get(lang)


def aggregate_chapter(segments: list[dict]) -> dict:
    """產生章級詞彙證據：高頻名詞（依 POS）+ NER 實體（去重計數）。

    只依「名詞類標籤前綴」與「NER 實體存在與否」判斷，不硬編碼標籤名。
    輸出欄位：nouns[].surface/occurrence_count, entities[].surface/label/occurrence_count。

    module-level 供 overlay（``refine.apply_pos_ner_overlay``）在修正後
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

    def __init__(self, source_lang: str, nlp_config: NlpConfig | None = None):
        """綁定語言；不支援的語言直接拋錯（prepare 捕獲後警告跳過）。

        ``nlp_config`` 為可選：None 時等同現狀（向後兼容）。
        ``token_mtl == "no"`` 時跳過 MTL（不載模型、不產 sidecar）。
        ``models`` 覆寫必須在白名單內，否則拋出 ValueError。
        """
        normalized_lang = _model_language(source_lang)
        self.source_lang = normalized_lang
        self._nlp_config = nlp_config
        self._mtl_disabled = nlp_config is not None and nlp_config.token_mtl == "no"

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

    @property
    def model_name(self) -> str | None:
        """返回本次使用的模型註冊名（寫入 nlp JSON 供追溯）；MTL 停用時為 None。"""
        return self._model_name

    @property
    def analyzer_id(self) -> str | None:
        """返回分析器標識（模型名稱），寫入 nlp JSON 供校驗；MTL 停用時為 None。"""
        return self._model_name

    @property
    def eos_enabled(self) -> bool:
        """是否啟用 EOS 句分割（token_eos == "yes"）。載入/句界屬 T04。"""
        return self._nlp_config is not None and self._nlp_config.token_eos == "yes"

    @property
    def eos_model_name(self) -> str | None:
        """返回 EOS 模型名稱（T04 載入用）；未啟用或無對應模型時為 None。"""
        if not self.eos_enabled:
            return None
        model_name = _EOS_MODELS.get(self.source_lang)
        if model_name is not None and model_name not in _KNOWN_EOS_MODELS:
            raise ValueError(
                f"未知 HanLP EOS 模型名：{model_name}\n"
                f"可用模型：{', '.join(sorted(_KNOWN_EOS_MODELS))}"
            )
        return model_name

    def _ensure_pipe(self) -> Any:
        """lazy load 並快取模型管線；hanlp 未安裝時拋出可讀錯誤。"""
        if self._mtl_disabled:
            raise RuntimeError("MTL 標註已停用（token_mtl: no），不載入模型")
        model_name = self._model_name
        if model_name is None:
            raise RuntimeError("MTL 模型未設定")
        if self._pipe is None:
            if model_name not in _PIPE_CACHE:
                try:
                    import hanlp
                except ImportError as error:
                    raise RuntimeError(
                        "未安裝 hanlp/torch：prepare --nlp 需要 hanlp 2.1.x + torch"
                        "（模型已緩存在 ~/.hanlp）"
                    ) from error
                _PIPE_CACHE[model_name] = hanlp.load(model_name)
            self._pipe = _PIPE_CACHE[model_name]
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

        冪等：已存在且 sidecar 校驗通過（schema_version/digest/analyzer_id 匹配）
        的章節會被跳過，不重複解析。

        ``token_mtl == "no"`` 時不載模型、不產 sidecar，直接回空統計。
        """
        if self._mtl_disabled:
            return {"chapters": 0, "segments": 0}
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
            for segment in chapter.text_segments:
                parsed.append({"index": segment.index, **self.parse_segment(segment.source)})
            segment_count += len(parsed)
            store.save_nlp_chapter(
                chapter.index,
                {
                    "chapter": chapter.index,
                    "source_lang": self.source_lang,
                    "analyzer_id": self.analyzer_id,
                    "schema_version": NLP_SCHEMA_VERSION,
                    "source_digest": digest,
                    "segments": parsed,
                    "lexical_evidence": self.aggregate_chapter(parsed),
                },
            )
        return {"chapters": total, "segments": segment_count}


__all__ = ["HanLPRunner", "ProgressFn", "aggregate_chapter", "analyzer_id_for"]

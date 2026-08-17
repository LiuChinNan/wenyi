"""HanLP 本地標註：tok + pos + ner，依 source_lang 切換模型。

prepare --nlp 使用。模型 lazy load、進程內單例（module-level cache）；
zh / ja 各一 MTL 模型，輸出統一正規化為 ``{tok, pos, ner}``。句子切分
三態分流（2026-08-17 主上裁示）：EOS 模型模式（``token_eos: yes`` 全語言、
``auto`` 僅 zh/en）用 HanLP EOS 模型產語言學句界 ``segments[].sentences``
（寫入者僅本 runner，載入/預測失敗降級不產）；regex 模式（``no`` 全語言、
``auto`` 僅 ja）用 repo ``_SENT_SPLIT`` 切句（join == source 天然成立，
非空段必產）。

模型授權：zh/ja 模型均為 CC BY-NC-SA 4.0（僅供研究/教學）——商用請改用
jieba（MIT）等方案；本模組只做標註，不把授權寫入任何產物。
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from typing import Any

from ..config import NlpConfig
from ..ingest.models import Chapter
from ..ingest.segmenter import _SENT_SPLIT
from ..pipeline.runstore import source_chapter_digest
from .errors import UnsupportedLanguageError
from .ledger import ner_blacklist_identity_suffix

#: 模組 logger（內部除錯用；EOS 載入/預測失敗記 warning，不配置 logging）。
_LOGGER = logging.getLogger(__name__)

#: 依 source_lang 選擇的 HanLP MTL 模型（註冊名，lazy load）。
_MODELS = {
    "zh": "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH",
    "ja": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
}


_HANLP_DEVICE_UNSET = object()
#: device 偵測結果快取（防 torch 2.6.0 macOS 二次 import 崩潰，見 _hanlp_device）。
_HANLP_DEVICE_CACHE: Any = _HANLP_DEVICE_UNSET


def _hanlp_device() -> Any:
    """回傳 HanLP 模型載入目標 device；MPS 可用時用 Apple GPU，否則 CPU。

    2026-08-16 主上裁示：hanlp 要用 GPU。實錘：``hanlp.load`` 預設
    ``devices=None`` 走 CPU（即使 MPS 可用）；傳字串 ``'mps'`` 被
    ``TorchComponent.to`` 拒（``Unrecognized devices``）——須傳
    ``torch.device('mps:0')`` 實例（``to()`` 的 ``isinstance(devices,
    torch.device)`` 分支直接 ``self.model.to(devices)``，實測 device 變
    ``mps:0`` 且推理正常）。MPS 不可用（無 Apple Silicon / torch 無
    MPS build）→ 回 None（CPU fallback，HanLP 預設行為）。

    實錘陷阱（2026-08-16）：torch 2.6.0 macOS 上，``mps.is_available()``
    之後再次 ``import torch`` 會拋 ``function '_has_torch_function' already
    has a docstring``（``torch.overrides._add_docstr`` 二次設定）——所以
    device 偵測結果**模組級快取**，且偵測只做一次，避免二次 import。
    """
    global _HANLP_DEVICE_CACHE
    if _HANLP_DEVICE_CACHE is not _HANLP_DEVICE_UNSET:
        return _HANLP_DEVICE_CACHE
    device = None
    try:
        import torch

        if torch.backends.mps.is_available():
            device = torch.device("mps:0")
    except Exception:  # noqa: BLE001 — device 偵測失敗一律 CPU fallback，不炸管線
        device = None
    _HANLP_DEVICE_CACHE = device
    return device

#: 已知可用 MTL 模型白名單（覆寫驗證用）。
_KNOWN_MODELS = {
    "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH",
    "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH",
    "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
}

#: 單任務 tok 模型白名單（架構 C，2026-08-15；zh/en 用，dict_force 執行時有效）。
_KNOWN_TOK_MODELS = {
    "UD_TOK_MMINILMV2L6",
    "UD_TOK_MMINILMV2L12",
    "COARSE_ELECTRA_SMALL_ZH",
    "MSR_TOK_ELECTRA_BASE_CRF",
    "SIGHAN2005_PKU_BERT_BASE_ZH",
}

#: 單任務 pos 模型白名單（架構 C；zh/en 用，吃已分詞 token 列表 + dict_tags）。
_KNOWN_POS_MODELS = {
    "CTB9_POS_ELECTRA_SMALL",
    "CTB5_POS_RNN_FASTTEXT_ZH",
    "C863_POS_RNN_FASTTEXT_ZH",
    "PKU_POS_RNN_FASTTEXT_ZH",
    "PTB_POS_RNN_FASTTEXT_EN",
}

#: 單任務 ner 模型白名單（架構 C；zh/en 用，吃已分詞 token 列表 + dict_tags）。
_KNOWN_NER_MODELS = {
    "MSRA_NER_ELECTRA_SMALL_ZH",
    "MSRA_NER_BERT_BASE_ZH",
    "MSRA_NER_ALBERT_BASE_ZH",
    "CONLL03_NER_BERT_BASE_CASED_EN",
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


def _validate_phase_model_name(name: str, phase: str) -> None:
    """驗證單任務模型名是否在對應 phase 白名單內（架構 C）。"""
    known = {
        "tok": _KNOWN_TOK_MODELS,
        "pos": _KNOWN_POS_MODELS,
        "ner": _KNOWN_NER_MODELS,
    }.get(phase)
    if known is None:
        raise ValueError(f"未知 phase：{phase}")
    if name not in known:
        raise ValueError(
            f"未知 HanLP {phase} 單任務模型名：{name}\n可用模型：{', '.join(sorted(known))}"
        )


def _phase_models_id(phase: Any) -> str:
    """per-phase 模型的 canonical 身份（analyzer_id 用）：``tok|pos|ner``。

    任一 phase 缺省（None）以 ``-`` 表示（該 phase 走 MTL fallback）。
    """
    names = [phase.tok or "-", phase.pos or "-", phase.ner or "-"]
    return "|".join(names)


def _eos_model_name_for(lang: str, nlp_config: NlpConfig | None) -> str | None:
    """EOS 模型模式（yes 全語言；auto 僅 zh/en）時回傳對應模型名（白名單校驗）；否則 None。

    三態分流（2026-08-17 主上裁示）：``no`` 或（``auto`` 且 ``lang == "ja"``）
    → None（該模式用 repo regex 切句，不載 EOS 模型）；``yes`` 或
    （``auto`` 且 lang ≠ ja）→ 回傳模型名。
    """
    if nlp_config is None or nlp_config.token_eos == "no":
        return None
    if nlp_config.token_eos == "auto" and lang == "ja":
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
        # 架構 C（2026-08-15）：models[lang] 為 dict 值（per-phase）時，
        # analyzer_id 以 phase 標記開頭（不含 MTL 名）——MTL 段不參與
        # per-phase 身份；legacy 字串值維持 MTL 覆寫語意。
        entry = nlp_config.models.get(lang)
        if isinstance(entry, dict) and nlp_config is not None:
            phase = nlp_config.phase_models(lang)
            assert phase is not None
            # 全 null = MTL 整包 fallback（與 HanLPRunner.__init__ 一致）
            if phase.tok is None and phase.pos is None and phase.ner is None:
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
            parts = [f"phase:{_phase_models_id(phase)}"]
            eos_name = _eos_model_name_for(lang, nlp_config)
            if eos_name is not None:
                parts.append(f"eos:{eos_name}")
            if dict_identity:
                parts.append(f"dict:{dict_identity}")
            return "|".join(parts)
        override = entry if isinstance(entry, str) else None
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
        tok_dict: dict[tuple[str, ...], list[str]] | None = None,
        pos_dict_tags: dict[tuple[str, ...], tuple[str, ...]] | None = None,
        ner_blacklist: set[str] | None = None,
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
        ``tok_dict``（架构 C 三通道白名单，Q4-B）：tok 修正——错切
        N-gram token tuple → 期望切分 list（``("羽根","田","ゼミ") →
        ["羽根田","ゼミ"]``）。per-phase tok pipe → ``dict_force``
        （``{"".join(tokens): split}``，执行时有效）；ja MTL → runner
        后处理重切（tok/fine 序列匹配替换，pos 同步取首 tag）。空 → 不修正。
        ``pos_dict_tags``（架构 C 三通道白名单，Q7）：pos 修正——N-gram
        tuple key → 等长 tag tuple。per-phase pos pipe / MTL pos task
        ``dict_tags``（实锤：京都 MTL pos/npcmj task 有 dict_tags）。
        空 → 不注入。
        ``ner_blacklist``（2026-08-16）：NER 黑名单 surface 集合——命中者
        绝对不被标为命名实体（HanLP ``dict_blacklist``，decode 后 prune）。
        建 pipe 时注入 MTL ner task / per-phase ner pipe；空/None → 不注入
        （与现状 byte 相同）。**未提供 ``dict_identity`` 时自动并入
        ``blk:{sha256}`` 段**（cache key / analyzer_id 都含 blk，防跨书
        污染；orchestrator 已并入时不再重复）。
        """
        normalized_lang = _model_language(source_lang)
        self.source_lang = normalized_lang
        self._nlp_config = nlp_config
        self._mtl_disabled = nlp_config is not None and nlp_config.token_mtl == "no"
        self._dict_identity = dict_identity or None
        self._dict_tags = dict_tags or None
        self._tok_dict = tok_dict or None
        self._pos_dict_tags = pos_dict_tags or None
        self._ner_blacklist = ner_blacklist or None
        if self._ner_blacklist and not self._dict_identity:
            # 直接建構（無 orchestrator 提供 dict_identity）時，blacklist
            # 身分併入 dict_identity（``blk:{sha256}``，ledger 單一 owner
            # 組裝；無 dict 段 → 去掉前導 pipe）——cache key 與 analyzer_id
            # 都含 blk 段，防跨書 / 跨 blacklist 的 ``_PIPE_CACHE`` 污染。
            self._dict_identity = ner_blacklist_identity_suffix(self._ner_blacklist)[1:]
        self._phase: Any | None = None

        if self._mtl_disabled:
            self._model_name: str | None = None
        else:
            if normalized_lang not in _MODELS:
                raise UnsupportedLanguageError(source_lang or "?")
            entry = nlp_config.models.get(normalized_lang) if nlp_config else None
            if isinstance(entry, dict) and nlp_config is not None:
                # 架構 C（2026-08-15）：per-phase 模式——MTL 段不載入，
                # tok/pos/ner 各自單任務模型（缺省 phase → MTL fallback）。
                phase_models = nlp_config.phase_models(normalized_lang)
                assert phase_models is not None
                # 全 null = MTL 整包 fallback（ja 現況語意）——等同未設定
                if phase_models.tok is None and phase_models.pos is None and phase_models.ner is None:
                    self._phase = None
                    self._model_name = _MODELS[normalized_lang]
                else:
                    self._phase = phase_models
                    for phase_name, model_name in (
                        ("tok", self._phase.tok),
                        ("pos", self._phase.pos),
                        ("ner", self._phase.ner),
                    ):
                        if model_name is not None:
                            _validate_phase_model_name(model_name, phase_name)
                    self._model_name: str | None = None
            else:
                self._phase = None
                override = entry if isinstance(entry, str) else None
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

        架构 C（2026-08-15）：per-phase 模式 → ``phase:<tok>|<pos>|<ner>``
        前缀（缺省 phase 以 ``-`` 表示）——与 ``analyzer_id_for`` 同构。
        """
        if self._model_name is None:
            if self._phase is not None:
                parts = [f"phase:{_phase_models_id(self._phase)}"]
                if self.eos_enabled and self._eos_ready:
                    eos_name = self.eos_model_name
                    if eos_name is not None:
                        parts.append(f"eos:{eos_name}")
                if self._dict_identity:
                    parts.append(f"dict:{self._dict_identity}")
                return "|".join(parts)
            return None
        parts = [self._model_name]
        if self.eos_enabled and self._eos_ready:
            eos_name = self.eos_model_name
            if eos_name is not None:
                parts.append(f"eos:{eos_name}")
        if self._dict_identity:
            parts.append(f"dict:{self._dict_identity}")
        return "|".join(parts)

    def _uses_eos_model(self) -> bool:
        """此模式句子切分是否用 HanLP EOS 模型（單一 SSOT，2026-08-17 三態分流）。

        ``token_mtl == "no"``（MTL 停用、不產 sidecar）→ False；``token_eos
        == "no"`` → False（全語言 repo regex）；``yes`` → True（全語言 EOS
        模型）；``auto`` → 僅 zh/en 用 EOS 模型（ja → repo regex
        ``_SENT_SPLIT``）；``nlp_config is None`` → False（與現況 byte
        相同）。
        """
        if self._mtl_disabled or self._nlp_config is None or self._nlp_config.token_eos == "no":
            return False
        if self._nlp_config.token_eos == "yes":
            return True
        return self.source_lang != "ja"  # auto：ja → regex

    @property
    def eos_enabled(self) -> bool:
        """此模式句子切分是否用 HanLP EOS 模型（token_eos: yes 全語言；auto 僅 zh/en）。"""
        return self._uses_eos_model()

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
                _PIPE_CACHE[cache_key] = hanlp.load(model_name, devices=_hanlp_device())
            except Exception as error:  # noqa: BLE001 — 降級不中斷，單點失敗不影響 MTL
                _LOGGER.warning("EOS 句分割模型載入失敗（%s）：%s", model_name, error)
                self._eos_ready = False
                return None
        self._eos_pipe = _PIPE_CACHE[cache_key]
        self._eos_ready = True
        return self._eos_pipe

    def _sentence_projection(self, source: str) -> dict[str, list[str]]:
        """對單段源文產生句界投影；不可用/失敗/不符 → 空 dict（不寫欄位）。

        三態分流（2026-08-17 主上裁示）：
        - **EOS 模型模式**（``_uses_eos_model()`` True）：現況 HanLP 路徑——
          排版線索保護（``\u3000`` 佔位）、保真守則（join == source 才寫）。
        - **regex 模式**（False）：repo ``_SENT_SPLIT``（ingest/segmenter.py
          SSOT，lookbehind 切在句末標點後）——分隔符保留 → join == source
          天然成立（無需保真檢查）；``\u3000`` 落在句首保留（regex 不吞
          空白）、``…`` 是句界標點（L4 語氣單位語意保留，layout-clues-
          reflow.md §2.1）。

        排版線索保護（EOS 模型模式，2026-08-13 主上裁示，重排願景）：
        ``\u3000``（U+3000 全形空格）是**小段落分隔（≈ 重排的 ``<br/>``）**——
        EOS ``strip=True`` 會吞掉它 → predict 前換佔位符（``\\x01``）保護、
        predict 後還原，使 ``"".join(sentences) == source`` 逐字元成立且
        **排版線索保留**（實測：佔位符零干擾 EOS 斷句，5/5 一致；
        ``\u3000`` 落在句首）。

        保真守則：``"".join(sentences) == source`` 才寫入；任何失敗一律
        降級不中斷（``_ask_json`` 默認回退精神：單點失敗不炸管線）。
        """
        if not self._uses_eos_model():
            if not source or not source.strip():
                return {}
            sentences = [s for s in _SENT_SPLIT.split(source) if s]
            if not sentences:
                return {}
            return {"sentences": sentences}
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
        key = self._model_name or _MODELS.get(self.source_lang)
        if key is None:
            raise RuntimeError("MTL 模型未設定")
        if self._dict_identity:
            key = f"{key}|dict:{self._dict_identity}"
        return key

    def _inject_dict_tags(self, pipe: Any) -> None:
        """把 NER/pos dict_tags 注入 MTL pipe 的對應 task（T06 契約 3 第 3 項）。

        ``pipe.tasks["ner/..."].dict_tags = {...}``——dict_tags 為
        N-gram tuple key → 等長 BMESO tuple value（官方 ner_stl.ipynb
        形狀）。task 名匹配 **裸 ``ner``（ja MTL，runner.py 讀
        ``raw.get("ner")``）或 ``ner/...``（zh MTL ``ner/msra``）**；
        pos 修正注入 **``pos/npcmj``（ja MTL，實錘有 dict_tags）或
        ``pos/ctb``（zh MTL）**。
        **注入失敗 → raise ValueError（fail-fast，Oracle P0）**：
        analyzer_id 已含 dict 段，若 pipe 未注入則 sidecar 重跑但 NER
        修正無效（主契約失效）——靜默 = 最壞結果，不允許 warning-only
        fallback。空 dict_tags → 不注入（與現況 byte 相同）。
        """
        injections: list[tuple[str, dict | None]] = [
            ("ner", self._dict_tags),
            ("pos", self._pos_dict_tags),
        ]
        for prefix, payload in injections:
            if not payload:
                continue
            tasks = getattr(pipe, "tasks", None)
            if not isinstance(tasks, dict):
                raise ValueError(f"invalid_{prefix}_dict_tags:no_task")
            injected = False
            for name, task in tasks.items():
                if isinstance(name, str) and (
                    name == prefix or name.startswith(f"{prefix}/")
                ):
                    try:
                        task.dict_tags = payload
                    except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
                        raise ValueError(
                            f"invalid_{prefix}_dict_tags:task_inject_failed:{name}"
                        ) from error
                    injected = True
            if not injected:
                raise ValueError(f"invalid_{prefix}_dict_tags:no_task:no_{prefix}_task")

    def _inject_ner_blacklist(self, pipe: Any) -> None:
        """把 NER 黑名單注入 MTL/per-phase pipe 的 ner task（``dict_blacklist``）。

        ``pipe.tasks["ner/..."].dict_blacklist = set(...)``——HanLP 2.1.3
        ``TagNamedEntityRecognizer`` 原生支援（tag_ner.py:62），decode 後對
        每個 entity 重建 surface，命中黑名單即 prune 移除
        （transformer_ner.py:93-100）——黑名單中的詞**絕對不會**被當做
        命名實體。

        task 名匹配 **裸 ``ner``（ja MTL）或 ``ner/...``（zh MTL
        ``ner/msra``）**；per-phase 單任務 ner pipe（無 ``.tasks``，pipe
        本身即 ner 組件）→ 直接 ``pipe.dict_blacklist = ...``。
        **注入失敗 → raise ValueError（fail-fast，同 dict_tags 風格）**：
        analyzer_id 已含 blk 段，若 pipe 未注入則 sidecar 重跑但黑名單
        無效（主契約失效）——靜默 = 最壞結果，不允許 warning-only fallback。
        ja MTL ner task 無 ``dict_blacklist`` 屬性 → 同錯誤碼區分
        （hasattr 檢查，勿假設 ja 一定有）。**空 blacklist → 不注入**
        （與現況 byte 相同）。
        """
        if not self._ner_blacklist:
            return
        tasks = getattr(pipe, "tasks", None)
        if isinstance(tasks, dict):
            injected = False
            for name, task in tasks.items():
                if isinstance(name, str) and (name == "ner" or name.startswith("ner/")):
                    if not hasattr(task, "dict_blacklist"):
                        raise ValueError(f"invalid_ner_blacklist:task_inject_failed:{name}")
                    try:
                        task.dict_blacklist = set(self._ner_blacklist)
                    except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
                        raise ValueError(
                            f"invalid_ner_blacklist:task_inject_failed:{name}"
                        ) from error
                    injected = True
            if not injected:
                raise ValueError("invalid_ner_blacklist:no_task:no_ner_task")
            return
        # per-phase 單任務 ner pipe：pipe 本身即 ner 組件（無 .tasks）
        if not hasattr(pipe, "dict_blacklist"):
            raise ValueError("invalid_ner_blacklist:no_task:no_ner_task")
        try:
            pipe.dict_blacklist = set(self._ner_blacklist)
        except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
            raise ValueError("invalid_ner_blacklist:task_inject_failed:ner") from error

    def _ensure_pipe(self) -> Any:
        """lazy load 並快取模型管線；hanlp 未安裝時拋出可讀錯誤。"""
        if self._mtl_disabled:
            raise RuntimeError("MTL 標註已停用（token_mtl: no），不載入模型")
        # per-phase dict 可只覆寫部分 phase；缺省 phase 必須回退同語言 MTL
        # 整包，而非靜默產生空 tok/pos/ner。
        model_name = self._model_name or _MODELS.get(self.source_lang)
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
                pipe = hanlp.load(model_name, devices=_hanlp_device())
                # T06 契約 3：載入後立即注入 NER/pos dict_tags（cache key 含
                # dict 段 → 同 dict 的後續呼叫直接命中已注入的 pipe）。
                self._inject_dict_tags(pipe)
                # 2026-08-16：NER 黑名單（dict_blacklist）隨 dict 段注入；
                # 空 blacklist → 不注入（byte 一致）。
                self._inject_ner_blacklist(pipe)
                _PIPE_CACHE[cache_key] = pipe
            self._pipe = _PIPE_CACHE[cache_key]
        return self._pipe

    def _phase_pipe(self, phase: str) -> Any:
        """lazy load 並快取 per-phase 單任務模型管線（架構 C）。

        ``phase`` 為 ``tok`` / ``pos`` / ``ner``；對應模型名取自
        ``self._phase``（缺省 → None，表示該 phase 走 MTL fallback）。
        cache key 含模型名 + dict 段（防跨書/跨 dict 污染）：
        - tok pipe：注入 ``dict_force``（``{"".join(tokens): split}``，
          錯切 N-gram → 期望切分，執行時有效——實錘）。
        - pos/ner pipe：注入 ``dict_tags``（N-gram tuple → tag tuple）。
        """
        if self._phase is None:
            raise RuntimeError("per-phase 模型未設定")
        model_name = {
            "tok": self._phase.tok,
            "pos": self._phase.pos,
            "ner": self._phase.ner,
        }.get(phase)
        if model_name is None:
            raise RuntimeError(f"{phase} phase 未設定（應走 MTL fallback）")
        if self._dict_identity:
            cache_key = f"phase:{phase}:{model_name}|dict:{self._dict_identity}"
        else:
            cache_key = f"phase:{phase}:{model_name}"
        if cache_key not in _PIPE_CACHE:
            try:
                import hanlp
            except ImportError as error:
                raise RuntimeError(
                    "未安裝 hanlp/torch：prepare --nlp 需要 hanlp 2.1.x + torch"
                    "（模型已緩存在 ~/.hanlp）"
                ) from error
            pipe = hanlp.load(model_name, devices=_hanlp_device())
            if phase == "tok":
                if self._tok_dict:
                    # dict_force 語意：key = 錯切 N-gram 原文子串，value = 期望切分
                    dict_force = {"".join(keys): splits for keys, splits in self._tok_dict.items()}
                    try:
                        pipe.dict_force = dict_force
                    except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
                        raise ValueError("invalid_tok_dict:dict_force_inject_failed") from error
            else:
                payload = self._dict_tags if phase == "ner" else self._pos_dict_tags
                if payload:
                    try:
                        pipe.dict_tags = payload
                    except Exception as error:  # noqa: BLE001 — 包成契約錯誤碼
                        raise ValueError(
                            f"invalid_{phase}_dict_tags:inject_failed"
                        ) from error
                if phase == "ner":
                    # 2026-08-16：NER 黑名單（dict_blacklist）隨 ner phase 注入
                    self._inject_ner_blacklist(pipe)
            _PIPE_CACHE[cache_key] = pipe
        return _PIPE_CACHE[cache_key]

    def _apply_tok_dict(self, tok: list[str], pos: list[str]) -> tuple[list[str], list[str]]:
        """ja MTL 的 tok 修正：runner 後處理重切（自研字元層規則，架構 C Q4-B）。

        ``self._tok_dict``：錯切 N-gram token tuple → 期望切分 list
        （``("羽根","田","ゼミ") → ["羽根田","ゼミ"]``）。對 MTL tok/fine
        輸出做**序列匹配**：連續 token 拼接 == 錯切 N-gram 原文子串
        （``"".join(keys)``）→ 替換為期望切分；pos 同步取被替換段的首個
        tag（錯切段通常同詞性，實錘 羽根/田/ゼミ 全為名詞類）。無命中 →
        原樣返回（與現況 byte 相同）。
        """
        if not self._tok_dict or not tok:
            return tok, pos
        # 錯切 N-gram 原文子串 → 期望切分。手動 NER 推導的 ``[term]``
        # 規則也必須能合併 MTL 已拆成多個 token 的同一原文子串，故不可依
        # key 的 token 數限定掃描長度。
        rules: list[tuple[str, list[str]]] = []
        for keys, splits in self._tok_dict.items():
            joined = "".join(keys)
            rules.append((joined, splits))
        out_tok: list[str] = []
        out_pos: list[str] = []
        i = 0
        n = len(tok)
        while i < n:
            matched = False
            for joined, splits in rules:
                candidate = ""
                for end in range(i, n):
                    candidate += tok[end]
                    if candidate == joined:
                        out_tok.extend(splits)
                        out_pos.extend([pos[i]] * len(splits))
                        i = end + 1
                        matched = True
                        break
                    if not joined.startswith(candidate):
                        break
                if matched:
                    break
            if not matched:
                out_tok.append(tok[i])
                out_pos.append(pos[i] if i < len(pos) else "")
                i += 1
        return out_tok, out_pos

    def parse_segment(self, source: str) -> dict[str, list]:
        """解析單段源文，回傳正規化後的 ``{tok, pos, ner}``（與 tok 對齊）。

        空段直接回空清單，不呼叫模型。MTL 停用時亦回空清單。

        架構 C（2026-08-15）：per-phase 模式（``models[lang]`` 為 dict
        值）→ ``tok(source) → pos(tokens) → ner(tokens)`` 串接呼叫
        （tok()/pos()/ner() 分開呼叫，非 MTL pipeline——ner_stl.ipynb
        契約「輸入為已分詞句子」）。MTL 模式 → 現況 + tok_dict 後處理
        重切（ja）。
        """
        if self._mtl_disabled:
            return {"tok": [], "pos": [], "ner": []}
        if not source or not source.strip():
            return {"tok": [], "pos": [], "ner": []}
        if self._phase is not None:
            # 架構 C：per-phase 串接（缺省 phase → MTL fallback）
            fallback_tok: list[str] = []
            fallback_pos: list[str] = []
            fallback_ner: list = []
            if (
                self._phase.tok is None
                or self._phase.pos is None
                or self._phase.ner is None
            ):
                raw = self._ensure_pipe()(source)
                if self.source_lang == "zh":
                    fallback_tok = list(raw.get("tok/fine") or [])
                    fallback_pos = list(raw.get("pos/ctb") or [])
                    fallback_ner = list(raw.get("ner/msra") or [])
                else:
                    fallback_tok = list(raw.get("tok/fine") or [])
                    fallback_pos = list(raw.get("pos/npcmj") or [])
                    fallback_ner = list(raw.get("ner") or [])
            tok = fallback_tok
            pos = fallback_pos
            ner = fallback_ner
            if self._phase.tok is not None:
                tok = list(self._phase_pipe("tok")(source) or [])
            if self._phase.pos is not None:
                pos = list(self._phase_pipe("pos")(tok) or [])
            if self._phase.ner is not None:
                ner = list(self._phase_pipe("ner")(tok) or [])
            return {"tok": tok, "pos": pos, "ner": ner}
        raw = self._ensure_pipe()(source)
        if self.source_lang == "zh":
            tok = raw.get("tok/fine") or []
            pos = raw.get("pos/ctb") or []
            ner = raw.get("ner/msra") or []
        else:
            tok = raw.get("tok/fine") or []
            pos = raw.get("pos/npcmj") or []
            ner = raw.get("ner") or []
        # ja MTL：tok_dict 後處理重切（tok/pos 同步）；無命中 → 原樣
        if self._tok_dict:
            tok, pos = self._apply_tok_dict(list(tok), list(pos))
        return {"tok": list(tok), "pos": list(pos), "ner": list(ner)}

    def aggregate_chapter(self, segments: list[dict]) -> dict:
        """產生章級詞彙證據（委託 module-level ``aggregate_chapter``）。"""
        return aggregate_chapter(segments)

    def _nlp_sidecar_missing_sentences(self, store, chapter) -> bool:
        """D4（2026-08-17）：regex 模式 sidecar 有效但任一段（非空段）缺 sentences。

        空段（source 空白）依契約 sentences 缺省（``_sentence_projection``
        回 {}），不視為缺失——否則每次重跑都重標、永不收斂。
        """
        data = store.load_nlp_chapter(chapter.index)
        if not isinstance(data, dict):
            return False
        sidecar_segments = data.get("segments")
        if not isinstance(sidecar_segments, list):
            return False
        by_index = {seg.get("index"): seg for seg in sidecar_segments if isinstance(seg, dict)}
        for segment in chapter.segments:
            if not segment.source or not segment.source.strip():
                continue
            sidecar = by_index.get(segment.index)
            if sidecar is None or not isinstance(sidecar.get("sentences"), list):
                return True
        return False

    def run_document(
        self, chapters: list[Chapter] | None, store, progress: ProgressFn | None = None
    ) -> dict:
        """逐章逐段解析源文並落盤 ``nlp/ch{N}.nlp.json``，回傳統計。

        ``chapters`` 是本次要標註的章節；``store`` 需提供
        ``save_nlp_chapter(ci, data)``（RunStore 擴充）。

        冪等：已存在且 sidecar 校驗通過（source_digest/analyzer_id 匹配）的章節
        會被跳過，不重複解析。

        ``token_mtl == "no"`` 時不載模型、不產 sidecar，直接回空統計。

        句子切分三態分流（2026-08-17 主上裁示）：EOS 模型模式（yes 全語言；
        auto 僅 zh/en）先載入句分割管線（失敗降級不中斷），每段 source 產生
        ``segments[].sentences`` 可選投影（保真守則：拼接 == source 才寫）；
        regex 模式（no 全語言；auto+ja）用 repo ``_SENT_SPLIT`` 切句
        （join == source 天然成立，非空段必產 sentences）。

        **D4（2026-08-17，regex 模式限定）**：sidecar 有效
        （analyzer_id + source_digest 匹配）但任一段缺 ``sentences`` →
        不跳過、重標補——regex 永不失敗，缺 sentences = 舊版產物（EOS 從未
        啟用時代），補上無成本風險。EOS 模型模式不加此條件（降級語意保留：
        載入失敗 → 不產 → analyzer_id 無 eos 段 → 下次重跑自動重標，現況
        行為）。

        **T05（2026-08-13）**：sidecar 不再寫 ``schema_version`` / ``source_lang``
        （零讀者）；遍歷 ``chapter.segments`` 全量（含空段）使 sidecar segments
        與 chapter JSON segments 同構（同長、同序、同 index，消費端以 index
        值配對）。
        """
        if self._mtl_disabled:
            return {"chapters": 0, "segments": 0}
        assert chapters is not None
        # 提前載入 EOS：analyzer_id 依載入結果決定是否含 eos 段（影響冪等校驗）
        self._ensure_eos_pipe()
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
                # D4（2026-08-17，regex 模式限定）：sidecar 有效但任一段缺
                # sentences → 不跳過（重標補）。EOS 模型模式不加此條件
                # （降級語意保留：載入失敗 → 不產 → analyzer_id 無 eos 段
                # → 下次重跑自動重標，現況行為）。
                if self._uses_eos_model() or not self._nlp_sidecar_missing_sentences(
                    store, chapter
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

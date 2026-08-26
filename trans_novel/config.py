"""配置加载。读取 config.yaml，提供带默认值的类型化访问（pydantic v2）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# 採樣參數透傳：僅這些 provider 家族發送 vLLM 擴展欄位（top_k/min_p/
# repetition_penalty/chat_template）；其餘家族配了擴展鍵 → 啟動 fail fast。
COMPATIBLE_SAMPLING_FAMILY = {"openai-compatible", "vllm", "ollama"}

# 採樣擴展欄位（非標準 OpenAI，僅兼容家族可透傳）
_SAMPLING_EXTENDED_KEYS = {"top_k", "min_p", "repetition_penalty"}


class SamplingConfig(BaseModel):
    """採樣參數（可選）；範圍校驗按 vLLM 文檔，未知鍵報錯。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    top_k: int | None = Field(default=None, ge=0)
    min_p: float | None = Field(default=None, ge=0, le=1)
    presence_penalty: float | None = Field(default=None, ge=-2, le=2)
    frequency_penalty: float | None = Field(default=None, ge=-2, le=2)
    repetition_penalty: float | None = Field(default=None, gt=0)


_DEFAULT_CONFIG_YAML = """\
# trans-novel 配置（多语言小说 → 中文）
# 修改后无需改代码；模型提供商、流水线和输出开关都在这里。

language:
  source: auto # auto 由模型识别来源语言；也可写死 ja / en / ko / ru / de 等语言代码
  target: zh # 译文语言

# ── LLM ──────────────────────────────────────────────────────────────────
llm:
  # deepseek | openai | openrouter | openai-compatible | ollama | vllm | fake
  provider: deepseek
  base_url: https://api.deepseek.com
  api_key_env: DEEPSEEK_API_KEY
  timeout: 600
  max_retries: 4
  # ── 採樣參數透傳（可選，僅 openai-compatible / vllm / ollama 家族發送擴展欄位）──
  # 全域預設；tiers.<tier>.options.sampling 可逐鍵覆蓋同名鍵。
  # 標準欄位（temperature/top_p/presence_penalty/frequency_penalty）走請求頂層；
  # 擴展欄位（top_k/min_p/repetition_penalty）走 extra_body。
  # 範圍：temperature∈[0,2]、top_p∈(0,1]、top_k≥0、min_p∈[0,1]、
  #       presence_penalty/frequency_penalty∈[-2,2]、repetition_penalty>0。
  # Qwen3.5-27B 建議（主上提供，模型卡實證）：
  #   strong（thinking: true）：temperature=1.0 top_p=0.95 top_k=20 min_p=0.0
  #                            presence_penalty=0.0 repetition_penalty=1.0
  #   fast（thinking: false）： temperature=0.7 top_p=0.80 top_k=20 min_p=0.0
  #                            presence_penalty=1.5 repetition_penalty=1.0
  # 段落複製復發時，升 presence_penalty 是第一調節旋鈕（對卡片基準的刻意偏離，需實測）。
  # sampling:
  #   temperature: 1.0
  #   top_p: 0.95
  #   top_k: 20
  #   min_p: 0.0
  #   presence_penalty: 0.0
  #   repetition_penalty: 1.0
  # chat_template: path/to/chat_template.jinja
  #   # 可選；僅兼容家族透傳。尚未在本機 vLLM 版本驗證每請求 chat_template；
  #   # 若服務端拒絕，改用服務端 --chat-template 啟動參數。
  tiers:
    strong:
      model: deepseek-v4-pro
      options:
        thinking: true
        reasoning_effort: high
    cheap:
      model: deepseek-v4-flash
      options:
        thinking: true
        reasoning_effort: high
    fast:
      model: deepseek-v4-flash
      options:
        thinking: false

# ── 切分 ─────────────────────────────────────────────────────────────────
segment:
  # 一个翻译批次（句群）的目标大小，按字符粗略估算 token。
  max_chars_per_batch: 1800
  # 单个段落超过该长度时按句末标点再切成多段（续段回填时并回同段），避免超长段。
  max_chars_per_segment: 1200

# ── 流水线开关（质量/成本平衡）───────────────────────────────────────────
pipeline:
  review: false # 默认关闭；开启后在全书翻译完成后自动执行最终审校
  polish: false # 默认关闭；开启后 translate 批内内联润色（强档，等长契约）；章节级精修用独立 polish 命令
  align_retry_limit: 2
  backtranslate_sample: 0 # 回译抽检比例（0 关闭）
  consistency_qa: false # 全书跨章一致性收尾扫描
  rolling_context_segments: 6 # 注入的前文译文尾段数；兼作 nlp_digest 失效窗口 N（T04：标注变更 → 重译该句 + 后 N 句）
  book_understanding: true # 翻译前预扫源文，生成全书概览+逐章梗概注入翻译
  prescan_concurrency: 4 # 预扫逐章梗概的并发线程数（各章独立，1=串行）
  annotation_alignment: true # 逐段定位 EPUB 注释链接；关闭时仅译文侧退化为段末标记
  review_concurrency: 4 # 最终审校连续分块的并发数（只读最终译文/术语快照，1=串行）
  review_output_retries: 2 # 单段审校输出畸形时额外重试次数（初次+2=最多 3 次）
  review_agent_loop: true # 初审发现候选后，使用强档按需取证并复核
  review_agent_tier: strong # 取证复核与全书冲突仲裁使用的模型档位；ReviewFixer 自动降一档
  review_agent_max_evidence_rounds: 2 # 最多两轮选择性取证，之后必须裁决
  review_conflict_arbitration: true # 全部审校块完成后仲裁互相矛盾的一致性建议
  review_fix_loop: true # 只在内存影子译文上暂改并盲复审，不写回正式正文
  review_fix_max_rounds: 2 # 最多生成两轮临时替换；完整 Review 轮数另受连续 clean 确认影响
  review_clean_confirmations: 2 # 连续两轮未发现问题才视为影子译文通过
  glossary_scope: chapter # chapter=本章相关词条；full=全量表

# ── 敬称策略（日语源文本时生效，其它语言通常不会用到）────────────────────
honorific:
  # keep_style: 体现语气（前辈/小X/X君…）; normalize: 按统一规则；drop: 省略
  strategy: keep_style

# ── 标点规范化（统一为简体中文大陆通用全角标点）────────────────────────────
punctuation:
  normalize: true

# ── NLP 標註（prepare --nlp）────────────────────────────────────────────────
# 模型授權：zh/ja MTL 模型為 CC BY-NC-SA 4.0（僅供研究/教學），商用請改用 jieba（MIT）。
nlp:
  token_mtl: auto   # auto | yes | no —— 是否用 MTL tok/pos/ner 模型標註源文
  confidence_upper: 0.9      # LLM 修正 POS/NER 標注的回寫門檻（prepare-nlp / review-nlp）
  refine_tier: strong        # LLM 修正/審校用的模型檔位
  refine_batch_size: 20      # 每章 LLM refine 的單批段數上限
  refine_enabled: true       # prepare-nlp 是否跑 LLM 修正 pass（false = 只標注產 sidecar，省用量）
  # models:          # 可選：覆寫語言預設模型（兩種形狀，架構 C 2026-08-15）
  #                   # 字串 = 覆寫該語言 MTL 整包（現況語意）：
  #   zh: CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH
  #                   # per-phase dict = 每 phase 獨立單任務模型（None = MTL fallback）：
  #   zh: {tok: COARSE_ELECTRA_SMALL_ZH, pos: CTB9_POS_ELECTRA_SMALL, ner: MSRA_NER_ELECTRA_SMALL_ZH}

# ── 路径 ─────────────────────────────────────────────────────────────────
paths:
  state_dir: state # 运行状态、各章中间产物、术语库

# ── 双语输出 ───────────────────────────────────────────────────────────────
output:
  mono: true # 产出单语中文版（<书名>.zh.epub）
  bilingual: false # 产出原文与译文对照版（<书名>.zh-bi.epub）
  bilingual_order: target_first # target_first=译文在上；source_first=原文在上
  bilingual_preserve_source_style: false # true=原文继承原书样式；false=灰色淡化显示
  about_page: true # 在书末附加“关于此翻译”说明页
"""


class TierConfig(BaseModel):
    """跨 provider 通用的档位覆盖；专属参数由 provider 解析 options。"""

    model_config = ConfigDict(extra="forbid")

    model: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    # 採樣參數（可選）：從 options.sampling 抽取並校驗，避免污染 provider 专属
    # options 模型（其 extra="forbid" 會拒絕未知鍵）。
    sampling: SamplingConfig | None = None

    @model_validator(mode="before")
    @classmethod
    def _extract_sampling(cls, data: Any) -> Any:
        """把 options.sampling 抽取為獨立欄位，並從 options 移除。"""
        if isinstance(data, dict):
            options = data.get("options")
            if isinstance(options, dict) and "sampling" in options:
                data = dict(data)
                options = dict(options)
                sampling = options.pop("sampling")
                data["options"] = options
                if sampling is not None:
                    data["sampling"] = sampling
        return data


ReasoningStyle = Literal["none", "deepseek", "openai", "openrouter", "qwen"]


class LLMConfig(BaseModel):
    provider: str = "deepseek"
    base_url: str | None = None
    api_key_env: str | None = None
    reasoning_style: ReasoningStyle = "none"
    timeout: int = 600
    max_retries: int = 4
    # 全局输出上限（token）；None = 交给服务端默认。显式传入 complete() 的
    # max_tokens 优先于此值。
    max_tokens: int | None = Field(default=None, ge=1)
    tiers: dict[str, TierConfig] = Field(default_factory=dict)
    # 全域採樣參數（可選）；tiers.<tier>.options.sampling 逐鍵覆蓋同名鍵。
    sampling: SamplingConfig | None = None
    # chat template 檔案路徑（可選）；僅 openai-compatible / vllm / ollama 家族透傳。
    chat_template: str | None = None
    # chat_template 檔案內容快取（啟動時讀入；檔案不存在 → 啟動報錯）。
    chat_template_content: str | None = None
    # events.jsonl 中 llm_response 是否記錄完整 content/reasoning。
    # 預設 False（僅中繼資料 content_len/reasoning_len）；True = debug 用。
    log_raw_llm_io: bool = False

    @model_validator(mode="after")
    def _validate_sampling_family_and_chat_template(self) -> "LLMConfig":
        """家族門禁：擴展欄位/chat_template 僅兼容家族可透傳；chat_template 讀入快取。"""
        provider = self.provider.strip().lower().replace("_", "-")
        compatible = provider in COMPATIBLE_SAMPLING_FAMILY

        def _check_extended(sampling: SamplingConfig | None, where: str) -> None:
            if sampling is None:
                return
            present = set(sampling.model_dump(exclude_none=True).keys())
            bad = present & _SAMPLING_EXTENDED_KEYS
            if bad and not compatible:
                raise ValueError(
                    f"provider={self.provider} 不支援採樣擴展欄位 {sorted(bad)}"
                    f"（僅 openai-compatible / vllm / ollama 家族可透傳；{where} 請移除）"
                )

        _check_extended(self.sampling, "llm.sampling")
        for name, tier in self.tiers.items():
            _check_extended(tier.sampling, f"llm.tiers.{name}.options.sampling")

        if self.chat_template is not None:
            if not compatible:
                raise ValueError(
                    f"provider={self.provider} 不支援 llm.chat_template"
                    f"（僅 openai-compatible / vllm / ollama 家族可透傳 chat_template）"
                )
            path = Path(self.chat_template)
            if not path.is_file():
                raise ValueError(f"llm.chat_template 指向的檔案不存在：{self.chat_template}")
            self.chat_template_content = path.read_text(encoding="utf-8")
        return self


class SegmentConfig(BaseModel):
    max_chars_per_batch: int = 1800
    max_chars_per_segment: int = 1200


class CanonicalConfig(BaseModel):
    """canonical 歸一開關（R6，2026-08-22 主上裁示）。

    ``drop_speech_marks=True``（長篇家族小說）：口癖/敬語——代名詞
    （俺/僕/私/君/お前 等）+ 敬語後綴（さん/くん/ちゃん/君/様/殿/先生，
    含 人名+敬語 如 波多江くん）——**不得獨立成 canonical 主條目**、不同步為
    glossary 獨立行；僅可在與明確人名同章共現且有語境證據時作為該人名 alias。
    關閉（小品 R-18，預設）：俺 等 1-vs-1 解消照舊。不刪既有 alias。
    """

    drop_speech_marks: bool = False


class PipelineConfig(BaseModel):
    review: bool = False
    polish: bool = False  # 默认关；translate 批内内联润色（强档），开启后每批译文润色；章节级精修用独立 polish 命令
    align_retry_limit: int = 2  # 批次翻译段数不符时的整批重试次数，超限后逐段兜底
    backtranslate_sample: float = 0.0
    consistency_qa: bool = False
    rolling_context_segments: int = 6
    # 翻译前预扫源文，生成全书概览+逐章梗概注入翻译 prompt（让译者对全书有理解）。
    # fast 档（免思考），且全局概览为恒定前缀可命中缓存复用；关掉可省去预扫成本。
    book_understanding: bool = True
    prescan_concurrency: int = 4  # 预扫逐章梗概的并发线程数（各章独立，1=串行）
    annotation_alignment: bool = True  # 每个含注释逻辑段定稿后串行定位链接
    review_concurrency: int = 4  # 最终审校连续分块并发数（结果按原块序合并，1=串行）
    review_output_retries: int = Field(
        default=2,
        ge=0,
        le=5,
    )  # 单段畸形输出的额外重试次数
    review_agent_loop: bool = True  # 初审发现候选后，启动有界取证 Agent Loop
    review_agent_tier: Literal["strong", "cheap", "fast"] = "strong"
    review_agent_max_evidence_rounds: int = Field(
        default=2,
        ge=0,
        le=2,
    )
    review_conflict_arbitration: bool = True  # 全部块完成后仲裁互相矛盾的一致性建议
    review_fix_loop: bool = True  # 仅在内存影子译文上生成临时替换并盲复审
    review_fix_max_rounds: int = Field(default=2, ge=0, le=4)
    review_clean_confirmations: int = Field(default=2, ge=1, le=2)
    glossary_scope: str = "chapter"  # chapter=只注入本章出现的词条（省 token）；full=全量表
    ner_scope: str = "all"  # NER reviewed 实体源（ner_candidates.csv）聚合范围：all=全书聚合；chapter=仅本章（08-18-csv-glossary-ner）


class OutputConfig(BaseModel):
    mono: bool = True  # 产出单语版
    bilingual: bool = False  # 产出双语版
    bilingual_order: str = (
        "target_first"  # target_first=译文在上原文在下(默认); source_first=原文在上
    )
    bilingual_preserve_source_style: bool = False
    about_page: bool = True  # 在书末附加项目说明页


class PhaseModels(BaseModel):
    """架構 C（2026-08-15）：每 phase 獨立模型選擇（tok/pos/ner）。

    ``None``（缺省）= 該 phase 用 MTL 整包 fallback（ja 現況）；非 None =
    單任務模型名（zh/en 用，pipeline 串接：tok → pos(input tok) →
    ner(input tok)，各自 dict 修正——tok 用 dict_force、pos/ner 用
    dict_tags，主上 2026-08-15 裁示）。模型名必須在 runner 白名單內。
    """

    model_config = ConfigDict(extra="forbid")

    tok: str | None = None
    pos: str | None = None
    ner: str | None = None


class NlpConfig(BaseModel):
    """NLP 標註開關與模型選擇（prepare --nlp 用）。

    固定策略（寫死在 code）：語言→預設模型映射表。
    config 只做：開關（auto/yes/no）+ 選模型變體（可選覆寫）。
    模型授權：zh/ja MTL 模型為 CC BY-NC-SA 4.0（僅供研究/教學）。

    ``confidence_upper``：LLM 修正 POS/NER 標注的回寫門檻（prepare-nlp /
    review-nlp 共用，review-nlp 可 ``--confidence`` 覆蓋）；低於門檻的
    修正留 correction ledger 不套用（``--show-low`` 掃描）。
    ``refine_tier``：LLM 修正/審校用的 model tier。
    ``refine_batch_size``：每章 LLM refine 的單批段數上限（控制 prompt
    長度）。

    ``models``（架構 C，2026-08-15）：每語言兩種形狀——
    - legacy 字串值：``{lang: "MTL_MODEL"}`` = 覆寫該語言 MTL 整包（現況
      語意，向後相容 byte 不變）。
    - per-phase dict 值：``{lang: {tok: ..., pos: ..., ner: ...}}`` =
      每 phase 獨立單任務模型（None = MTL fallback）；一次 dict 值即切
      換架構 C 串接模式。

    ``token_eos`` 已隨 2026-08-17 主上裁示移除段內切句而整棵退役（不再
    有句子切分器分流；``segments[].sentences = [source]`` 由
    ``HanLPRunner._sentence_projection`` 統一投影）。使用者 YAML 若仍含
    ``nlp.token_eos`` 將因 ``extra="forbid"`` 校驗失敗——需手動移除。
    """

    model_config = ConfigDict(extra="forbid")

    token_mtl: Literal["auto", "yes", "no"] = "auto"
    models: dict[str, str | dict[str, str | None]] = Field(default_factory=dict)
    confidence_upper: float = Field(default=0.9, ge=0.0, le=1.0)
    refine_tier: Literal["strong", "cheap", "fast"] = "strong"
    refine_batch_size: int = Field(default=20, ge=1)
    # LLM 修正 pass 開關（prepare-nlp 專用）：False → 只做 HanLP 標注
    # （產 sidecar），跳過 LLM 全書修正（省 provider 用量）；review-nlp
    # 不受影響（其語義就是 LLM 審校）。
    refine_enabled: bool = True

    @field_validator("models")
    @classmethod
    def _validate_models(cls, value: dict[str, str | dict[str, str | None]]) -> dict:
        """正規化 models：per-phase dict 值經 PhaseModels 嚴格校驗（extra=forbid）。"""
        for lang, entry in value.items():
            if isinstance(entry, dict):
                PhaseModels.model_validate(entry)
        return value

    def phase_models(self, lang: str) -> PhaseModels | None:
        """回傳某語言的 per-phase 模型選擇；無 dict 值（legacy/缺省）→ None。

        None = 該語言走 MTL 整包（架構 C fallback 語意）。
        """
        entry = self.models.get(lang)
        if isinstance(entry, dict):
            return PhaseModels.model_validate(entry)
        return None


class Config(BaseModel):
    source_lang: str = "auto"  # auto | ja | en | …（auto 时由模型检测）
    target_lang: str = "zh"
    llm: LLMConfig = Field(default_factory=LLMConfig)
    segment: SegmentConfig = Field(default_factory=SegmentConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    canonical: CanonicalConfig = Field(default_factory=CanonicalConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    nlp: NlpConfig = Field(default_factory=NlpConfig)
    honorific_strategy: str = "keep_style"
    punctuation_normalize: bool = True  # 译文标点规范化为简体中文通用
    state_dir: str = "state"

    @staticmethod
    def create_default_file(path: str) -> bool:
        """在 path 不存在时原子创建默认配置，返回是否由本次创建。"""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("x", encoding="utf-8") as f:
                f.write(_DEFAULT_CONFIG_YAML)
            return True
        except FileExistsError:
            return False

    @classmethod
    def load(cls, path: str = "config.yaml") -> Config:
        """从 YAML 文件加载配置，并应用缺失字段的类型化默认值。"""
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Config:
        """把 YAML 对应的嵌套字典转换为运行时配置模型。"""
        lang = raw.get("language", {})
        llm_raw = raw.get("llm", {})
        tiers = {
            name: TierConfig.model_validate(t)
            for name, t in (llm_raw.get("tiers", {}) or {}).items()
        }
        llm = LLMConfig(
            provider=llm_raw.get("provider", "deepseek"),
            base_url=llm_raw.get("base_url"),
            api_key_env=llm_raw.get("api_key_env"),
            reasoning_style=llm_raw.get("reasoning_style", "none"),
            timeout=llm_raw.get("timeout", 600),
            max_retries=llm_raw.get("max_retries", 4),
            max_tokens=llm_raw.get("max_tokens"),
            sampling=llm_raw.get("sampling"),
            chat_template=llm_raw.get("chat_template"),
            tiers=tiers,
        )
        segment = SegmentConfig.model_validate(raw.get("segment", {}) or {})
        pipeline = PipelineConfig.model_validate(raw.get("pipeline", {}) or {})
        canonical = CanonicalConfig.model_validate(raw.get("canonical", {}) or {})
        output = OutputConfig.model_validate(raw.get("output", {}) or {})
        nlp = NlpConfig.model_validate(raw.get("nlp", {}) or {})
        punct = raw.get("punctuation", {}) or {}
        return cls(
            source_lang=lang.get("source", "auto"),
            target_lang=lang.get("target", "zh"),
            llm=llm,
            segment=segment,
            pipeline=pipeline,
            canonical=canonical,
            output=output,
            nlp=nlp,
            honorific_strategy=raw.get("honorific", {}).get("strategy", "keep_style"),
            punctuation_normalize=bool(punct.get("normalize", True)),
            state_dir=raw.get("paths", {}).get("state_dir", "state"),
        )

"""配置加载。读取 config.yaml，提供带默认值的类型化访问（pydantic v2）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .regional.manifest import DEFAULT_STAGE_FILES

# 注意：preset 全集 SSOT 在 `agents/editor_notes.py`，但**不得**在模块層 import
# ——agent 模組會 import `agents.prompts`，而 prompts 又 import 本模組的
# EMOTION_GAIN_*，模組層互指會形成 circular import。因此改在用到它的兩個
# 函式內延遲 import（`_parse_editor_notes` / `enabled_editor_note_kinds`）。

_DEFAULT_CONFIG_YAML = """\
# trans-novel 配置（多语言小说 → 中文）
# 修改后无需改代码；模型提供商、流水线和输出开关都在这里。

language:
  source: auto # auto 由模型识别来源语言；也可写死 ja / en / ko / ru / de 等语言代码
  target: zh # 译文语言
  # 情緒增益檔位（翻譯強度；全系統共享，爭執以檔位消除）
  # faithful：忠實（預設；現狀行為＋低承諾判準——只能重建原文形式層已直接編碼的語用功能）
  # amplified：情緒顯化——允許把原文形式手段（感嘆詞/省略/拖音/破折/句末助詞）承載的
  #            心理狀態顯化為目標語具體語言（如「あっ……」→「糟了……」）
  # loud：在 amplified 之上再加強顯化（跨句情緒標記統一強化、R-18 氛圍段感官短語增密）
  # 三檔皆禁事實層放大（新增人物/因果/時空/數量、曖昧指涉定型）。
  emotion_gain: faithful
  # ── 編者註記層 editor notes（平行註記層；永不改動正文）────────────────────
  # 總閘：no 時 `editor-notes` 指令與主流程 hook 皆 no-op，渲染全跳過。
  # 註記存於 Segment.meta["editor_notes"]，由 assemble 依輸出格式渲染
  # （epub 章末腳注 / txt 段尾〔編注〕〔編描〕〔攻略〕〔編補〕）。
  editor_notes: no
  # 分閘：preset key → yes/no（未列出即 off）。preset 全集 SSOT 在 code
  # （trans_novel/agents/editor_notes.py 的 EDITOR_NOTE_PRESETS）；未知 key fail-loud。
  editor_presets:
    preset_translator_master: no # 語文教學註記（kind=lang_teaching，標籤「編注」）
    preset_R18_literary_master: no # R-18 男凝文學（kind=r18_literary，標籤「編描」；刺激→開關→感受→反應鏈）
    preset_R18_coach_master: no # R-18 實戰攻略（kind=r18_coach，標籤「攻略」；同因果鏈＋男讀者訊號判讀）
    preset_R18_female_master: no # R-18 女角第一人稱意識流（kind=r18_supplement，標籤「編補」；「我」自述＋三態加料）
    preset_R18_director_master: no # R-18 編導拆解（kind=r18_director_supplement，標籤「編導」；第三人稱手法機制與下一拍）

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
  chapter_analysis_concurrency: 4 # 逐章分析（digest+scope）的 wave 并发数（wave 内并行 LLM，wave 末主线程归并，1=串行）
  annotation_alignment: true # 逐段定位 EPUB 注释链接；关闭时仅译文侧退化为段末标记
  review_concurrency: 4 # 最终审校连续分块的并发数（只读最终译文/术语快照，1=串行）
  editor_notes_concurrency: 1 # 编者注记逐章 wave 并发数（wave 内并行 LLM，wave 末主线程按章序落盘，1=串行；预设 1 保证与串行逐字节相同）
  review_output_retries: 2 # 单段审校输出畸形时额外重试次数（初次+2=最多 3 次）
  review_agent_loop: true # 初审发现候选后，使用强档按需取证并复核
  review_agent_tier: strong # 取证复核与全书冲突仲裁使用的模型档位；ReviewFixer 自动降一档
  review_agent_max_evidence_rounds: 2 # 最多两轮选择性取证，之后必须裁决
  review_conflict_arbitration: true # 全部审校块完成后仲裁互相矛盾的一致性建议
  review_fix_loop: true # 只在内存影子译文上暂改并盲复审，不写回正式正文
  review_fix_max_rounds: 2 # 最多生成两轮临时替换；完整 Review 轮数另受连续 clean 确认影响
  review_clean_confirmations: 2 # 连续两轮未发现问题才视为影子译文通过
  glossary_scope: chapter # chapter=本章相关词条；full=全量表

bible:
  # 术语投票归并批大小（10-20 词/请求）；0 = 关闭，走既有单词路径（回退开关）
  term_merge_batch_size: 20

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

# ── regional 參考層（預設關閉；不影響既有流程）────────────────────────────
regional:
  enabled: false
  db_path: state/regional_reference.db
  max_rows_per_batch: 20
  target_langs: [zh_TW]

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
    sampling: SamplingConfig | None = None  # 可选采样参数（vLLM / openai-compatible / ollama 透传）


ReasoningStyle = Literal["none", "deepseek", "openai", "openrouter", "qwen"]


class LLMConfig(BaseModel):
    provider: str = "deepseek"
    base_url: str | None = None
    api_key_env: str | None = None
    reasoning_style: ReasoningStyle = "none"
    timeout: int = 600
    max_retries: int = 4
    max_tokens: int | None = Field(default=None, ge=1)  # 覆盖档位 options 的 max_tokens
    tiers: dict[str, TierConfig] = Field(default_factory=dict)
    sampling: SamplingConfig | None = None  # 可选采样参数（vLLM / openai-compatible / ollama 透传）
    # events.jsonl 中 llm_response 是否记录完整 content/reasoning。
    # 预设 False（仅中繼資料 content_len/reasoning_len）；True = debug 用。
    log_raw_llm_io: bool = False
    # 全量 LLM I/O 审计日志（llm_request_logs.jsonl 单文件，request/response 成对相邻），预设关。
    # 与 log_raw_llm_io（events.jsonl 详细度）语义分离：本开关控制独立文件。
    log_llm_io: bool = False
    # LLM 请求位元组级 replay 缓存（state/<book>/llm_replay_cache.json）：
    # 同一 payload 重放直接回放缓存回应（零网络），2026-10-22 vote-replay-memoize。
    # CLI 运行预设开；测试预设关（测试显式置 False）。
    replay_cache: bool = True
    # 可选 chat_template 文件路径；加载后缓存为 chat_template_content 透传 extra_body。
    chat_template: str | None = None
    chat_template_content: str | None = None

    @model_validator(mode="after")
    def _load_chat_template(self) -> "LLMConfig":
        if self.chat_template:
            path = Path(self.chat_template)
            if not path.exists():
                raise ValueError(f"chat_template 文件不存在: {self.chat_template}")
            self.chat_template_content = path.read_text(encoding="utf-8")
        return self


class SegmentConfig(BaseModel):
    max_chars_per_batch: int = 1800
    max_chars_per_segment: int = 1200
    # 對話歸屬專用字元預算（09-17 主上決策 B）：
    # 覆蓋固定開銷（roster（X-NER PERSON 子集＋辨別欄位或 source-only）+ N-1/N
    # 章梗概；book_synopsis 已移出 dialog payload）+ 段文本餘量。
    # 量測依據：enriched 固定開銷 max 2194、中位 1033；預算須覆蓋 max + 段文本餘量。
    dialog_max_chars_per_batch: int = 4000


class PipelineConfig(BaseModel):
    review: bool = False
    align_retry_limit: int = 2  # 批次翻译段数不符时的整批重试次数，超限后逐段兜底
    polish: bool = False  # 默认关；translate 批内内联润色（强档），开启后每批译文润色；章节级精修用独立 polish 命令
    rolling_context_segments: int = 6
    backtranslate_sample: float = 0.0  # 回译抽检比例（0 关闭）
    consistency_qa: bool = False  # 全书跨章一致性收尾扫描
    # 翻译前预扫源文，生成全书概览+逐章梗概注入翻译 prompt；关掉可省去预扫成本。
    book_understanding: bool = True
    prescan_concurrency: int = 4  # 预扫逐章梗概的并发线程数（各章独立，1=串行）
    chapter_analysis_concurrency: int = 4  # 逐章分析 wave 并发数（wave 内并行 LLM，wave 末主线程归并，1=串行）
    annotation_alignment: bool = True  # 每个含注释逻辑段定稿后串行定位链接
    # 单个逻辑段内注释数 >1 时，改为逐条并发请求（每请求只定位一条注释），
    # 避免单次响应要求模型同时摆对多条标记而整体回退到段末；此为并发上限。
    annotation_alignment_concurrency: int = 4
    review_concurrency: int = 4  # 最终审校连续分块并发数（结果按原块序合并，1=串行）
    editor_notes_concurrency: int = Field(default=1, ge=1, le=8)  # 编者注记逐章 wave 并发数（1=串行）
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
    ner(input tok)，各自 dict 修正）。模型名必須在 runner 白名單內。
    """

    model_config = ConfigDict(extra="forbid")

    tok: str | None = None
    pos: str | None = None
    ner: str | None = None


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


class NlpConfig(BaseModel):
    """NLP 標註開關與模型選擇（prepare --nlp 用）。"""

    model_config = ConfigDict(extra="forbid")

    token_mtl: Literal["auto", "yes", "no"] = "auto"
    models: dict[str, str | dict[str, str | None]] = Field(default_factory=dict)
    confidence_upper: float = Field(default=0.9, ge=0.0, le=1.0)
    refine_tier: Literal["strong", "cheap", "fast"] = "strong"
    refine_batch_size: int = Field(default=20, ge=1)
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
        """回傳某語言的 per-phase 模型選擇；無 dict 值（legacy/缺省）→ None。"""
        entry = self.models.get(lang)
        if isinstance(entry, dict):
            return PhaseModels.model_validate(entry)
        return None


class CanonicalConfig(BaseModel):
    """canonical 归一开关（R6）。

    ``drop_speech_marks=True``（长篇家族小说）：口癖/敬语——代名词
    （俺/僕/私/君/お前 等）+ 敬语后缀（さん/くん/ちゃん/君/様/殿/先生，
    含 人名+敬语 如 波多江くん）——不得独立成 canonical 主条目、不同步为
    glossary 独立行；仅可在与明确人名同章共现且有语境证据时作为该人名 alias。
    关闭（小品 R-18，预设）：俺 等 1-vs-1 解消照旧。不删既有 alias。
    """

    drop_speech_marks: bool = False


class BibleConfig(BaseModel):
    """Bible 归并批参数（M3 术语批合并，2026-10-22 LLM 重复请求修复）。

    ``term_merge_batch_size=0`` = 关闭，全走既有单词路径（回退开关，
    主上可随时关）。批合并只改 LLM 调用形态（10-20 词/请求），
    术语 SSOT（glossary.db）、digest 命中零 LLM 复用、单词收尾契约
    （source 字面 form / B2 fail_streak / R3 digest pop）全部照旧。
    max_tokens 随批放大（N × 单词输出预估 + 余量，llm.max_tokens 为上限）。
    """

    term_merge_batch_size: int = Field(default=20, ge=0)


class RegionalConfig(BaseModel):
    """regional 參考層設定；預設關閉，不改變既有 pipeline 行為。

    ``stage_files`` 是 stage → vendor file_id 的 manifest；預設沿用
    ``regional.manifest.DEFAULT_STAGE_FILES``，避免第二份清單。
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    vendor_path: str = ""
    db_path: str = "state/regional_reference.db"
    max_rows_per_batch: int = Field(default=20, ge=0)
    target_langs: list[str] = Field(default_factory=lambda: ["zh_TW"])
    stage_files: dict[str, list[str]] = Field(
        default_factory=lambda: {
            stage: list(file_ids) for stage, file_ids in DEFAULT_STAGE_FILES.items()
        }
    )


# 情緒增益檔位（emotion_gain）合法值 SSOT（名稱單一來源）。
# 判準文案在 ``agents/prompts.py``（EMOTION_GAIN_* 常數 + emotion_gain_clause()）。
EMOTION_GAIN_PROFILES = ("faithful", "amplified", "loud")
EMOTION_GAIN_DEFAULT = "faithful"


def _parse_editor_notes(lang: dict[str, Any]) -> tuple[bool, dict[str, bool]]:
    """解析並校驗 `language.editor_notes` / `language.editor_presets`。

    preset 全集（persona/kind/渲染標籤）是 `agents/editor_notes.py` 的 code SSOT；
    config 只選 on/off。未註冊 preset key 或非布林值一律 ValueError fail-loud
    （防拼錯靜默失效），模式同 `emotion_gain` 檔位校驗。
    """
    master = lang.get("editor_notes", False)
    if not isinstance(master, bool):
        raise ValueError(f"language.editor_notes={master!r} 非法；可选值 yes / no")
    raw_presets = lang.get("editor_presets")
    if raw_presets is None:
        raw_presets = {}
    if not isinstance(raw_presets, dict):
        raise ValueError("language.editor_presets 必须为 preset key → yes/no 的映射")
    # 延遲 import：打破 config ↔ agents.editor_notes ↔ agents.prompts 的模組層循環。
    from .agents.editor_notes import EDITOR_NOTE_PRESETS

    presets: dict[str, bool] = {}
    valid_keys = " / ".join(sorted(EDITOR_NOTE_PRESETS))
    for key, value in raw_presets.items():
        name = str(key).strip()
        if name not in EDITOR_NOTE_PRESETS:
            raise ValueError(f"language.editor_presets.{name} 未注册；可选 preset {valid_keys}")
        if not isinstance(value, bool):
            raise ValueError(f"language.editor_presets.{name}={value!r} 非法；可选值 yes / no")
        presets[name] = value
    return master, presets


class Config(BaseModel):
    source_lang: str = "auto"  # auto | ja | en | …（auto 时由模型检测）
    target_lang: str = "zh"
    llm: LLMConfig = Field(default_factory=LLMConfig)
    segment: SegmentConfig = Field(default_factory=SegmentConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    nlp: NlpConfig = Field(default_factory=NlpConfig)
    canonical: CanonicalConfig = Field(default_factory=CanonicalConfig)
    bible: BibleConfig = Field(default_factory=BibleConfig)
    regional: RegionalConfig = Field(default_factory=RegionalConfig)
    honorific_strategy: str = "keep_style"
    # 情緒增益檔位：faithful（預設）| amplified | loud；非法值 fail-loud（from_dict 擋）。
    emotion_gain: str = EMOTION_GAIN_DEFAULT
    # 編者註記層總閘（預設關閉；關閉時 hook/指令 no-op、渲染全跳過）。
    editor_notes: bool = False
    # preset 分閘：preset key → 是否啟用；未列出即 off。鍵集 SSOT 在
    # `agents/editor_notes.py`（EDITOR_NOTE_PRESETS），from_dict 對未知 key fail-loud。
    editor_presets: dict[str, bool] = Field(default_factory=dict)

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
        tiers = {}
        for name, t in (llm_raw.get("tiers", {}) or {}).items():
            options = dict(t.get("options") or {})
            tier_sampling = options.pop("sampling", None)
            tier = dict(t)
            tier["options"] = options
            tier["sampling"] = tier_sampling
            tiers[name] = TierConfig.model_validate(tier)
        # chat_template 僅 openai-compatible 家族支援：vllm/ollama 繼承同一請求
        # 構造（openai_compatible.build_request_kwargs 透傳 chat_template_content）；
        # deepseek/openai/openrouter 的請求構造不透傳，配置了也是靜默無效。
        _CHAT_TEMPLATE_PROVIDERS = {"openai-compatible", "vllm", "ollama"}
        provider_norm = llm_raw.get("provider", "deepseek").replace("_", "-").lower()
        if llm_raw.get("chat_template") and provider_norm not in _CHAT_TEMPLATE_PROVIDERS:
            raise ValueError(
                f"provider={llm_raw.get('provider')} 不支持 chat_template，"
                "僅 openai-compatible / vllm / ollama 家族可透傳"
            )
        llm = LLMConfig(
            provider=llm_raw.get("provider", "deepseek"),
            base_url=llm_raw.get("base_url"),
            api_key_env=llm_raw.get("api_key_env"),
            reasoning_style=llm_raw.get("reasoning_style", "none"),
            timeout=llm_raw.get("timeout", 600),
            max_retries=llm_raw.get("max_retries", 4),
            max_tokens=llm_raw.get("max_tokens"),
            tiers=tiers,
            sampling=llm_raw.get("sampling"),
            chat_template=llm_raw.get("chat_template"),
            log_llm_io=llm_raw.get("log_llm_io", False),
            # 位元組級 replay 缓存開關：CLI 預設開，測試/配置可顯式關。
            replay_cache=bool(llm_raw.get("replay_cache", True)),
        )
        # 採樣擴展欄位（top_k/min_p/repetition_penalty）僅兼容家族可透傳；
        # 全域與逐檔 sampling 都要擋，避免對不支援的 provider 靜默傳無效參數。
        # strata 為 llama.cpp 系 OpenAI 兼容服務（/props 預設含 top_k），同屬兼容家族。
        _COMPATIBLE_PROVIDERS = {
            "openai-compatible",
            "vllm",
            "ollama",
            "openai",
            "openrouter",
            "strata",
        }
        _EXTENDED_KEYS = {"top_k", "min_p", "repetition_penalty"}
        if provider_norm not in _COMPATIBLE_PROVIDERS:
            samplings: list[tuple[str, SamplingConfig | None]] = [("llm.sampling", llm.sampling)]
            samplings += [
                (f"tiers.{name}.sampling", tier.sampling)
                for name, tier in tiers.items()
                if tier.sampling is not None
            ]
            for label, sampling in samplings:
                if sampling is None:
                    continue
                extended = set(sampling.model_dump(exclude_none=True).keys()) & _EXTENDED_KEYS
                if extended:
                    raise ValueError(
                        f"{label}: provider={llm.provider} 不支持擴展採樣欄位 {sorted(extended)}，"
                        "僅 openai-compatible / vllm / ollama / strata 家族可透傳"
                    )
        segment = SegmentConfig.model_validate(raw.get("segment", {}) or {})
        pipeline = PipelineConfig.model_validate(raw.get("pipeline", {}) or {})
        output = OutputConfig.model_validate(raw.get("output", {}) or {})
        punct = raw.get("punctuation", {}) or {}
        emotion_gain = str(lang.get("emotion_gain", EMOTION_GAIN_DEFAULT) or "").strip()
        if not emotion_gain:
            emotion_gain = EMOTION_GAIN_DEFAULT
        if emotion_gain not in EMOTION_GAIN_PROFILES:
            raise ValueError(
                f"language.emotion_gain={emotion_gain!r} 非法；"
                f"可选值 {' / '.join(EMOTION_GAIN_PROFILES)}"
            )
        editor_notes, editor_presets = _parse_editor_notes(lang)
        return cls(
            source_lang=lang.get("source", "auto"),
            target_lang=lang.get("target", "zh"),
            llm=llm,
            segment=segment,
            pipeline=pipeline,
            output=output,
            nlp=NlpConfig.model_validate(raw.get("nlp", {}) or {}),
            canonical=CanonicalConfig.model_validate(raw.get("canonical", {}) or {}),
            bible=BibleConfig.model_validate(raw.get("bible", {}) or {}),
            regional=RegionalConfig.model_validate(raw.get("regional", {}) or {}),
            honorific_strategy=raw.get("honorific", {}).get("strategy", "keep_style"),
            emotion_gain=emotion_gain,
            editor_notes=editor_notes,
            editor_presets=editor_presets,
            punctuation_normalize=bool(punct.get("normalize", True)),
            state_dir=raw.get("paths", {}).get("state_dir", "state"),
        )

    def enabled_editor_note_kinds(self) -> frozenset[str]:
        """回傳本輪啟用的編者註記 kind 集合。

        總閘 `editor_notes` 關閉 → 空集（產生端與渲染端全跳過）；否則取分閘設為
        ``True`` 的 preset 之 kind 聯集。全鏈唯一取用點（禁止各處自行拼集合）。
        """
        if not self.editor_notes:
            return frozenset()
        # 延遲 import（同 `_parse_editor_notes`）：避免模組層循環依賴。
        from .agents.editor_notes import EDITOR_NOTE_PRESETS

        return frozenset(
            EDITOR_NOTE_PRESETS[key].kind
            for key, enabled in self.editor_presets.items()
            if enabled and key in EDITOR_NOTE_PRESETS
        )

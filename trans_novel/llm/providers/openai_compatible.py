"""任意 OpenAI Chat Completions 兼容端点及其思考参数方言。"""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...config import LLMConfig, ReasoningStyle, SamplingConfig
from ..base import Messages
from ._openai_compatible import (
    OpenAICompatibleBaseClient,
    ResolvedTier,
    base_request_kwargs,
    deep_merge,
    resolve_provider_tiers,
)

logger = logging.getLogger(__name__)


class OpenAICompatibleTierOptions(BaseModel):
    """通用兼容端点选项；未知字段通过 request_overrides 透传。"""

    model_config = ConfigDict(extra="forbid")

    thinking: bool = False
    reasoning_effort: str = "high"
    json_response_fallback: Literal["none", "reasoning_content"] = "none"
    request_overrides: dict[str, Any] = Field(default_factory=dict)
    sampling: SamplingConfig | None = None


def _reasoning_body(
    options: OpenAICompatibleTierOptions,
    reasoning_style: ReasoningStyle,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """返回 SDK 参数和需要作为原始请求体透传的方言字段。"""
    kwargs: dict[str, Any] = {}
    extra_body: dict[str, Any] = {}
    if reasoning_style == "deepseek":
        extra_body["thinking"] = {"type": "enabled" if options.thinking else "disabled"}
        if options.thinking:
            kwargs["reasoning_effort"] = options.reasoning_effort
    elif reasoning_style == "openai":
        kwargs["reasoning_effort"] = options.reasoning_effort if options.thinking else "none"
    elif reasoning_style == "openrouter":
        extra_body["reasoning"] = (
            {"effort": options.reasoning_effort} if options.thinking else {"enabled": False}
        )
    elif reasoning_style == "qwen":
        ct: dict[str, Any] = {"enable_thinking": options.thinking}
        # 推理预算档位必须随 enable_thinking 一起下发给 vLLM 的 qwen3
        # chat_template_kwargs，否则 vLLM 用最高档（默认）狂烧 thinking
        # token 不吐答案（长文直接表现为 timeout/空响应）。
        if options.thinking and options.reasoning_effort:
            ct["reasoning_effort"] = options.reasoning_effort
        extra_body["chat_template_kwargs"] = ct
    return kwargs, extra_body


# 採樣標準欄位走請求頂層；其餘（top_k/min_p/repetition_penalty）走 extra_body。
_SAMPLING_TOP_LEVEL = {"temperature", "top_p", "presence_penalty", "frequency_penalty"}


def _merge_sampling(
    global_sampling: SamplingConfig | None,
    tier_sampling: SamplingConfig | None,
) -> dict[str, Any]:
    """合併採樣參數：tier options.sampling 逐鍵覆蓋 llm.sampling（全域）。"""
    merged: dict[str, Any] = {}
    if global_sampling is not None:
        merged.update(global_sampling.model_dump(exclude_none=True))
    if tier_sampling is not None:
        merged.update(tier_sampling.model_dump(exclude_none=True))
    return merged


def build_request_kwargs(
    tier_config: ResolvedTier[OpenAICompatibleTierOptions],
    messages: Messages,
    *,
    json_mode: bool = False,
    max_tokens: int | None = None,
    reasoning_style: ReasoningStyle = "none",
    tier_sampling: SamplingConfig | None = None,
    global_sampling: SamplingConfig | None = None,
    chat_template_content: str | None = None,
    schema: dict[str, Any] | None = None,
    supports_json_schema: bool = False,
    stage: str | None = None,
) -> dict[str, Any]:
    """按配置的思考方言组装通用兼容端点请求参数。"""
    if schema and not supports_json_schema:
        logger.warning(
            "当前 provider 不支持 json_schema，已降级为 json_object + prompt 提示（schema 仍注入系统消息）"
        )
    kwargs = base_request_kwargs(
        tier_config.model,
        messages,
        json_mode=json_mode,
        schema=schema,
        supports_json_schema=supports_json_schema,
        stage=stage,
    )
    reasoning_kwargs, extra_body = _reasoning_body(
        tier_config.options,
        reasoning_style,
    )
    kwargs.update(reasoning_kwargs)
    # 採樣參數透傳：tier options.sampling 逐鍵覆蓋 llm.sampling
    for key, value in _merge_sampling(global_sampling, tier_sampling).items():
        if key in _SAMPLING_TOP_LEVEL:
            kwargs[key] = value
        else:
            extra_body[key] = value
    if chat_template_content is not None:
        # 與 chat_template_kwargs（思考方言）並存於 extra_body，互不覆蓋
        extra_body["chat_template"] = chat_template_content
    if tier_config.options.request_overrides:
        extra_body = deep_merge(
            extra_body,
            tier_config.options.request_overrides,
        )
    if extra_body:
        kwargs["extra_body"] = extra_body
    if max_tokens is not None:
        kwargs["max_tokens"] = max(max_tokens, 4096) if tier_config.options.thinking else max_tokens
    return kwargs


class OpenAICompatibleClient(OpenAICompatibleBaseClient[OpenAICompatibleTierOptions]):
    supports_json_schema = False

    def __init__(
        self,
        cfg: LLMConfig,
        *,
        provider_name: str = "OpenAI-compatible",
        default_base_url: str | None = None,
        default_api_key_env: str | None = None,
        requires_api_key: bool = False,
    ) -> None:
        """初始化可自定义端点、密钥要求和思考参数方言的兼容客户端。"""
        tiers = resolve_provider_tiers(
            cfg.tiers,
            options_type=OpenAICompatibleTierOptions,
        )
        self.reasoning_style: ReasoningStyle = cfg.reasoning_style
        super().__init__(
            cfg,
            provider_name=provider_name,
            default_base_url=default_base_url,
            default_api_key_env=default_api_key_env,
            tiers=tiers,
            requires_api_key=requires_api_key,
        )

    def _json_response_fallback(
        self,
        tier_config: ResolvedTier[OpenAICompatibleTierOptions],
        message: Any,
    ) -> str | None:
        """仅按档位显式配置读取非标准 ``reasoning_content`` JSON。"""
        if tier_config.options.json_response_fallback != "reasoning_content":
            return None
        value = getattr(message, "reasoning_content", None)
        return value if isinstance(value, str) else None

    def _build_request_kwargs(
        self,
        tier_config: ResolvedTier[OpenAICompatibleTierOptions],
        messages: Messages,
        *,
        json_mode: bool,
        max_tokens: int | None,
        tier_name: str = "",
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """构造当前兼容端点档位的最终请求参数。"""
        tier_sampling = None
        if tier_name and tier_name in self.cfg.tiers:
            tier_sampling = self.cfg.tiers[tier_name].sampling
        effective_max_tokens = max_tokens if max_tokens is not None else self.cfg.max_tokens
        return build_request_kwargs(
            tier_config,
            messages,
            json_mode=json_mode,
            max_tokens=effective_max_tokens,
            reasoning_style=self.reasoning_style,
            tier_sampling=tier_sampling,
            global_sampling=self.cfg.sampling,
            chat_template_content=self.cfg.chat_template_content,
            schema=schema,
            supports_json_schema=self.supports_json_schema,
            stage=stage,
        )

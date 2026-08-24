"""OpenAI 兼容 provider 共用的传输、重试与档位解析。"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import threading
from abc import abstractmethod
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from ...config import LLMConfig, TierConfig
from ..base import LLMClient, Messages
from ..errors import EmptyContentError, OutputTruncationError
from ..retrying import RetryReporter, provider_retry
from ..tiers import resolve_tier
from ..usage import (
    UsageSample,
    make_usage_sample,
    read_usage_int,
    read_usage_value,
)

OptionsT = TypeVar("OptionsT", bound=BaseModel)
_JSON_MODE_INSTRUCTION = "Output must be valid json."
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedTier(Generic[OptionsT]):
    """provider 已补全并校验的运行时档位。"""

    model: str
    options: OptionsT


def resolve_provider_tiers(
    overrides: dict[str, TierConfig],
    *,
    options_type: type[OptionsT],
    defaults: dict[str, ResolvedTier[OptionsT]] | None = None,
) -> dict[str, ResolvedTier[OptionsT]]:
    """合并通用档位覆盖，并交给 provider 专属 options 模型校验。"""
    tiers = dict(defaults or {})
    for name, override in overrides.items():
        current = tiers.get(name)
        model = override.model or (current.model if current else None)
        if not model:
            raise ValueError(f"llm.tiers.{name}.model 不能为空")
        option_values = current.options.model_dump() if current else {}
        option_values.update(override.options)
        tiers[name] = ResolvedTier(
            model=model,
            options=options_type.model_validate(option_values),
        )
    if "strong" not in tiers:
        raise ValueError("配置缺少 llm.tiers.strong.model")
    return tiers


def base_request_kwargs(
    model: str,
    messages: Messages,
    *,
    json_mode: bool,
    schema: dict[str, Any] | None = None,
    supports_json_schema: bool = False,
    stage: str | None = None,
) -> dict[str, Any]:
    """构造 Chat Completions 基础参数，并为 JSON 模式补充明确指令。

    schema 分支：
    - 支持 json_schema 的 provider（supports_json_schema=True）→ 发
      response_format={"type":"json_schema",...} 做文法级约束；
    - 不支持但有 schema → 维持 json_object，并把 schema 摘要注入 prompt 指令
      （降级路径，记一次 warning）；
    - 无 schema → 与旧行为逐字节等价。
    """
    request_messages = messages
    if json_mode:
        # 支持 schema 的 provider：以 json_schema response_format 强制结构。
        if schema is not None and supports_json_schema:
            return {
                "model": model,
                "messages": request_messages,
                "stream": False,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": stage or "response",
                        "schema": schema,
                    },
                },
            }
        # 不支持 schema 或未取得 schema：维持 json_object，并在需要时把
        # schema 摘要注入 prompt 指令（降级路径）。
        instruction = _JSON_MODE_INSTRUCTION
        if schema is not None:
            schema_text = json.dumps(schema, ensure_ascii=False)
            instruction = (
                f"{_JSON_MODE_INSTRUCTION}\n\n"
                f"Output must be valid json conforming to this schema: {schema_text}"
            )
            _LOGGER.warning(
                "provider 不支持 json_schema 结构约束，已降级为 json_object + prompt 注入 schema"
            )
        request_messages = [dict(message) for message in messages]
        for message in request_messages:
            if message.get("role") == "system":
                message["content"] = f"{message.get('content', '')}\n\n{instruction}"
                break
        else:
            request_messages.insert(
                0,
                {"role": "system", "content": instruction},
            )
        # 有些中转/网关只校验 user 角色内容（例如转发到 Responses API 的
        # text.format 校验只看 input 里的用户内容），只在 system 里提到
        # "json" 未必够，所以也在最后一条 user 消息里补一份，双重保证。
        for message in reversed(request_messages):
            if message.get("role") == "user":
                content = str(message.get("content", ""))
                if "json" not in content.lower():
                    message["content"] = f"{content}\n\n{instruction}"
                break
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": request_messages,
        "stream": False,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    return kwargs


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并 provider 请求体；用户值优先。"""
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def normalize_openai_usage(usage: Any) -> UsageSample | None:
    """把 OpenAI 风格的嵌套缓存明细转换成统一用量。"""
    if usage is None:
        return None
    details = read_usage_value(usage, "prompt_tokens_details")
    cached_value = read_usage_value(details, "cached_tokens")
    if cached_value is None:
        cache_hit_tokens = 0
        cache_miss_tokens = 0
    else:
        cache_hit_tokens = read_usage_int(details, "cached_tokens")
        cache_miss_tokens = max(
            0,
            read_usage_int(usage, "prompt_tokens") - cache_hit_tokens,
        )
    return make_usage_sample(
        usage,
        cache_hit_tokens=cache_hit_tokens,
        cache_miss_tokens=cache_miss_tokens,
    )


class OpenAICompatibleBaseClient(LLMClient, Generic[OptionsT]):
    """所有 OpenAI Chat Completions 兼容 provider 的共用客户端。"""

    # 是否支持 response_format={"type":"json_schema"} 文法级结构约束。
    # 子类（vLLM / OpenAI 官方）覆写为 True；其余兼容端点默认降级。
    supports_json_schema: bool = False

    def __init__(
        self,
        cfg: LLMConfig,
        *,
        provider_name: str,
        default_base_url: str | None,
        default_api_key_env: str | None,
        tiers: dict[str, ResolvedTier[OptionsT]],
        requires_api_key: bool,
    ) -> None:
        """解析连接信息并保存已校验档位，SDK 客户端稍后按需创建。"""
        super().__init__()
        self.cfg = cfg
        self.provider_name = provider_name
        self.base_url = cfg.base_url or default_base_url
        self.api_key_env = cfg.api_key_env or default_api_key_env
        self.tiers = tiers
        self.requires_api_key = requires_api_key
        if not self.base_url:
            raise ValueError(f"{provider_name} provider 需要配置 llm.base_url")
        self._client: Any = None
        self._client_lock = threading.Lock()

    def _ensure_client(self) -> Any:
        """线程安全地惰性创建 OpenAI SDK 客户端并校验 API Key。"""
        with self._client_lock:
            if self._client is None:
                try:
                    from openai import OpenAI
                except ImportError as error:  # pragma: no cover
                    raise RuntimeError(
                        "需要 openai SDK：pip install openai"
                        "（或把 llm.provider 设为 fake 做离线测试）"
                    ) from error
                self.validate_credentials()
                api_key = os.environ.get(self.api_key_env) if self.api_key_env else None
                self._client = OpenAI(
                    api_key=api_key or "no-key",
                    base_url=self.base_url,
                    timeout=self.cfg.timeout,
                    # 重试由 Wenyi 统一分类、退避和记录，禁止 SDK 再叠一层。
                    max_retries=0,
                )
        return self._client

    def validate_credentials(self) -> None:
        """在发起任何模型流程前报告缺失的 API Key 环境变量。"""
        if not self.api_key_env:
            if self.requires_api_key:
                raise RuntimeError(f"{self.provider_name} provider 需要配置 llm.api_key_env")
            return
        api_key = os.environ.get(self.api_key_env, "").strip()
        if (self.requires_api_key or self.api_key_env) and not api_key:
            raise RuntimeError(f"未设置环境变量 {self.api_key_env}（{self.provider_name} API key）")

    def _normalize_usage(self, usage: Any) -> UsageSample | None:
        """标准 OpenAI 兼容响应默认使用嵌套缓存明细。"""
        return normalize_openai_usage(usage)

    @abstractmethod
    def _build_request_kwargs(
        self,
        tier_config: ResolvedTier[OptionsT],
        messages: Messages,
        *,
        json_mode: bool,
        max_tokens: int | None,
        tier_name: str = "",
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """把通用调用转换成 provider 的请求方言。"""
        raise NotImplementedError

    def complete(
        self,
        messages: Messages,
        *,
        tier: str = "strong",
        json_mode: bool = False,
        max_tokens: int | None = None,
        stage: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> str:
        """按指定档位调用兼容接口，自动重试并记录标准化用量。

        schema 给出时隐式开启 json_mode（见 base.py 契约）。
        """
        tier_config = resolve_tier(self.tiers, tier)
        # 显式传入优先；否则回落全局默认（None 保持服务端默认）。
        max_tokens = max_tokens or self.cfg.max_tokens
        json_mode = json_mode or schema is not None
        kwargs = self._build_request_kwargs(
            tier_config,
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
            tier_name=tier,
            stage=stage,
            schema=schema,
        )
        client = self._ensure_client()

        reporter = RetryReporter(
            provider=self.provider_name,
            tier=tier,
            stage=stage,
            max_attempts=max(1, self.cfg.max_retries + 1),
            emit=self._emit_event,
        )

        @provider_retry(self.cfg.max_retries, reporter)
        def _call() -> str:
            """执行一次实际请求；异常交由 tenacity 重试装饰器处理。"""
            response = client.chat.completions.create(**kwargs)
            sample = self._normalize_usage(getattr(response, "usage", None))
            self.usage.record(tier, sample, stage)
            choice = response.choices[0]
            finish_reason = getattr(choice, "finish_reason", None)
            message = getattr(choice, "message", None)
            content = (getattr(message, "content", None) or "").strip()
            # 把完整原始响应落到事件日志（events.jsonl），便于离线排查
            # 少项/截断问题。thinking 内容在 reasoning 字段，与 content 分开，
            # 这里一并记录，避免下游只拿到解析后的 items 而丢失原始证据。
            reasoning = (
                getattr(message, "reasoning", None)
                or getattr(message, "reasoning_content", None)
                or ""
            )
            event_data = {
                "stage": stage,
                "tier": tier,
                "model": tier_config.model,
                "finish_reason": finish_reason,
                "content_len": len(content),
                "reasoning_len": len(reasoning),
                "usage": dataclasses.asdict(sample) if sample else None,
            }
            if self.cfg.log_raw_llm_io:
                event_data["content"] = content
                event_data["reasoning"] = reasoning
            self._emit_event("llm_response", **event_data)
            # 输出被 max_tokens 截断时，在取 content / 解析 JSON 之前拦截，
            # 避免截断 JSON 被宽容"修复"成少项数组（配置问题，不重试）。
            if finish_reason == "length":
                completion_tokens = sample.completion_tokens if sample else 0
                self._emit_event(
                    "llm_truncated",
                    stage=stage,
                    tier=tier,
                    finish_reason="length",
                    completion_tokens=completion_tokens,
                )
                raise OutputTruncationError(
                    stage=stage,
                    tier=tier,
                    completion_tokens=completion_tokens,
                )
            # 空响应（thinking 模型烧尽预算）：finish_reason=stop 但正文为空、
            # 且确有 reasoning 产出——说明预算被推理耗尽而非正常空答，不能在下游
            # 被 json_repair 误修成空数组或误报 malformed_json，直接上抛。
            if finish_reason == "stop" and not content and len(reasoning) > 0:
                completion_tokens = sample.completion_tokens if sample else 0
                raise EmptyContentError(
                    stage=stage,
                    tier=tier,
                    reasoning_len=len(reasoning),
                    completion_tokens=completion_tokens,
                )
            return content

        return _call()

"""LLM 抽象层与 JSON 解析的测试（离线）。"""

from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from trans_novel.llm.json_parser import parse_json_loose, parse_json_result
from trans_novel.llm.providers.fake import FakeClient


class TestParseJsonLoose(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_json_loose('{"a":1}'), {"a": 1})

    def test_fenced(self):
        self.assertEqual(parse_json_loose("```json\n[1,2,3]\n```"), [1, 2, 3])

    def test_surrounded_by_prose(self):
        text = '思考结束。结果如下：["译文1","译文2"] 完毕。'
        self.assertEqual(parse_json_loose(text), ["译文1", "译文2"])

    def test_failure(self):
        with self.assertRaises(ValueError):
            parse_json_loose("没有任何 JSON 内容")


class TestResolveTier(unittest.TestCase):
    def test_fallback_chain(self):
        from trans_novel.config import TierConfig
        from trans_novel.llm.tiers import resolve_tier

        strong = TierConfig(model="pro")
        cheap = TierConfig(model="flash")
        fast = TierConfig(model="flash", options={"thinking": False})

        # 三档全有 → 各归各
        tiers = {"strong": strong, "cheap": cheap, "fast": fast}
        self.assertIs(resolve_tier(tiers, "fast"), fast)
        self.assertIs(resolve_tier(tiers, "cheap"), cheap)
        self.assertIs(resolve_tier(tiers, "strong"), strong)
        # 无 fast → 落 cheap（不升到更贵的 strong）
        tiers2 = {"strong": strong, "cheap": cheap}
        self.assertIs(resolve_tier(tiers2, "fast"), cheap)
        # 只有 strong → 都落 strong
        tiers3 = {"strong": strong}
        self.assertIs(resolve_tier(tiers3, "fast"), strong)
        self.assertIs(resolve_tier(tiers3, "cheap"), strong)
        # 未知档 → 落 strong
        self.assertIs(resolve_tier(tiers, "unknown"), strong)

    def test_next_tier_below(self):
        from trans_novel.llm.tiers import next_tier_below

        self.assertEqual(next_tier_below("strong"), "cheap")
        self.assertEqual(next_tier_below("cheap"), "fast")
        self.assertEqual(next_tier_below("fast"), "fast")  # 到底则停
        self.assertEqual(next_tier_below("unknown"), "cheap")  # 未知档视同 strong


class TestFakeClient(unittest.TestCase):
    def test_default(self):
        c = FakeClient()
        self.assertEqual(c.complete([{"role": "user", "content": "x"}]), "")
        self.assertEqual(c.complete_json([{"role": "user", "content": "x"}]), [])

    def test_handler(self):
        def handler(messages, tier, json_mode):
            return '["A","B"]' if json_mode else "hello"

        c = FakeClient(handler=handler)
        self.assertEqual(c.complete([{"role": "user", "content": "x"}]), "hello")
        self.assertEqual(c.complete_json([{"role": "user", "content": "x"}]), ["A", "B"])
        self.assertEqual(len(c.calls), 2)


class TestParseJsonLooseRepairs(unittest.TestCase):
    def test_parse_result_reports_whether_repair_was_used(self):
        self.assertFalse(parse_json_result('{"a": 1}').repaired)
        repaired = parse_json_result('{"a": 1')
        self.assertTrue(repaired.repaired)
        self.assertEqual(repaired.value, {"a": 1})

    def test_inner_ascii_quotes_repaired(self):
        # 真实案例：claude-opus-4.6 经 OpenRouter 输出的译文含未转义英文引号
        raw = '{"translations":["磨到那份锱铢必较里暗含的"小气"二字无声地烫上面颊。"]}'
        got = parse_json_loose(raw)
        self.assertEqual(
            got["translations"][0], '磨到那份锱铢必较里暗含的"小气"二字无声地烫上面颊。'
        )

    def test_trailing_extra_brace(self):
        # 真实案例：gemini-3.1-pro 输出末尾多一个 }
        self.assertEqual(parse_json_loose('{"a": 1}\n}'), {"a": 1})

    def test_unescaped_quotes_with_trailing_extra_brace_keeps_object(self):
        raw = '{"translations":["他说"好"。"]}\n}'
        self.assertEqual(
            parse_json_loose(raw),
            {"translations": ['他说"好"。']},
        )

    def test_valid_json_untouched(self):
        self.assertEqual(parse_json_loose('{"a": "b, c: d"}'), {"a": "b, c: d"})

    def test_escaped_quotes_still_work(self):
        self.assertEqual(parse_json_loose('{"a": "he said \\"hi\\""}'), {"a": 'he said "hi"'})


class TestProviderRequestKwargs(unittest.TestCase):
    messages = [{"role": "user", "content": "x"}]

    def test_json_mode_adds_lowercase_keyword_without_mutating_messages(self):
        from trans_novel.llm.providers._openai_compatible import (
            base_request_kwargs,
        )

        messages = [
            {"role": "system", "content": "仅输出指定对象。"},
            {"role": "user", "content": "x"},
        ]
        kwargs = base_request_kwargs("m", messages, json_mode=True)

        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        self.assertIn("json", kwargs["messages"][0]["content"])
        self.assertEqual(messages[0]["content"], "仅输出指定对象。")

    def test_json_mode_also_mentions_json_in_user_message(self):
        # 部分中转网关只校验 user/input 内容里是否含 "json"（比如转发到
        # Responses API 的 text.format 校验），所以 user 消息也要兜底补一份。
        from trans_novel.llm.providers._openai_compatible import (
            base_request_kwargs,
        )

        messages = [
            {"role": "system", "content": "仅输出指定对象。"},
            {"role": "user", "content": "翻译这句话。"},
        ]
        kwargs = base_request_kwargs("m", messages, json_mode=True)

        self.assertIn("json", kwargs["messages"][-1]["content"].lower())
        self.assertEqual(messages[-1]["content"], "翻译这句话。")

    def test_json_mode_skips_user_message_already_mentioning_json(self):
        from trans_novel.llm.providers._openai_compatible import (
            base_request_kwargs,
        )

        messages = [
            {"role": "system", "content": "仅输出指定对象。"},
            {"role": "user", "content": "请输出 JSON 数组。"},
        ]
        kwargs = base_request_kwargs("m", messages, json_mode=True)

        self.assertEqual(kwargs["messages"][-1]["content"], "请输出 JSON 数组。")

    def test_deepseek_dialect_and_recursive_extra_body(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.deepseek import (
            DeepSeekTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=DeepSeekTierOptions(
                extra_body={"thinking": {"budget": 8192}},
            ),
        )
        kwargs = build_request_kwargs(tier, self.messages)

        self.assertEqual(kwargs["reasoning_effort"], "high")
        self.assertEqual(
            kwargs["extra_body"],
            {"thinking": {"type": "enabled", "budget": 8192}},
        )

        disabled = ResolvedTier(
            model="m",
            options=DeepSeekTierOptions(thinking=False),
        )
        disabled_kwargs = build_request_kwargs(disabled, self.messages)
        self.assertNotIn("reasoning_effort", disabled_kwargs)
        self.assertEqual(
            disabled_kwargs["extra_body"],
            {"thinking": {"type": "disabled"}},
        )

    def test_openrouter_dialect_and_explicit_disable(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openrouter import (
            OpenRouterTierOptions,
            build_request_kwargs,
        )

        enabled = ResolvedTier(
            model="m",
            options=OpenRouterTierOptions(reasoning_effort="high"),
        )
        disabled = ResolvedTier(
            model="m",
            options=OpenRouterTierOptions(thinking=False),
        )

        self.assertEqual(
            build_request_kwargs(enabled, self.messages)["extra_body"],
            {"reasoning": {"effort": "high"}},
        )
        self.assertEqual(
            build_request_kwargs(disabled, self.messages)["extra_body"],
            {"reasoning": {"enabled": False}},
        )

    def test_openai_dialect(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai import (
            OpenAITierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=OpenAITierOptions(reasoning_effort="low"),
        )
        kwargs = build_request_kwargs(tier, self.messages)

        self.assertEqual(kwargs["reasoning_effort"], "low")
        self.assertNotIn("extra_body", kwargs)

        disabled = ResolvedTier(
            model="m",
            options=OpenAITierOptions(thinking=False),
        )
        disabled_kwargs = build_request_kwargs(disabled, self.messages)
        self.assertEqual(disabled_kwargs["reasoning_effort"], "none")

    def test_openai_uses_max_completion_tokens(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai import (
            OpenAITierOptions,
            build_request_kwargs,
        )

        enabled = ResolvedTier(model="m", options=OpenAITierOptions())
        disabled = ResolvedTier(
            model="m",
            options=OpenAITierOptions(thinking=False),
        )

        enabled_kwargs = build_request_kwargs(
            enabled,
            self.messages,
            max_tokens=100,
        )
        disabled_kwargs = build_request_kwargs(
            disabled,
            self.messages,
            max_tokens=100,
        )
        self.assertNotIn("max_tokens", enabled_kwargs)
        self.assertEqual(enabled_kwargs["max_completion_tokens"], 4096)
        self.assertNotIn("max_tokens", disabled_kwargs)
        self.assertEqual(disabled_kwargs["max_completion_tokens"], 100)

    def test_generic_compatible_endpoint_maps_reasoning_dialects(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=OpenAICompatibleTierOptions(
                thinking=True,
                reasoning_effort="medium",
                request_overrides={"thinking": {"budget": 8192}},
            ),
        )
        deepseek = build_request_kwargs(
            tier,
            self.messages,
            max_tokens=100,
            reasoning_style="deepseek",
        )
        openai = build_request_kwargs(
            tier,
            self.messages,
            reasoning_style="openai",
        )
        openrouter = build_request_kwargs(
            tier,
            self.messages,
            reasoning_style="openrouter",
        )
        qwen = build_request_kwargs(
            tier,
            self.messages,
            reasoning_style="qwen",
        )

        self.assertEqual(deepseek["reasoning_effort"], "medium")
        self.assertEqual(
            deepseek["extra_body"],
            {"thinking": {"type": "enabled", "budget": 8192}},
        )
        self.assertEqual(deepseek["max_tokens"], 4096)
        self.assertEqual(openai["reasoning_effort"], "medium")
        self.assertEqual(
            openai["extra_body"],
            {"thinking": {"budget": 8192}},
        )
        self.assertEqual(
            openrouter["extra_body"],
            {
                "reasoning": {"effort": "medium"},
                "thinking": {"budget": 8192},
            },
        )
        self.assertEqual(
            qwen["extra_body"]["chat_template_kwargs"],
            {"enable_thinking": True, "reasoning_effort": "medium"},
        )

    def test_generic_compatible_endpoint_explicitly_disables_reasoning(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=OpenAICompatibleTierOptions(thinking=False),
        )

        self.assertEqual(
            build_request_kwargs(
                tier,
                self.messages,
                reasoning_style="deepseek",
            )["extra_body"],
            {"thinking": {"type": "disabled"}},
        )
        self.assertEqual(
            build_request_kwargs(
                tier,
                self.messages,
                reasoning_style="openai",
            )["reasoning_effort"],
            "none",
        )
        self.assertEqual(
            build_request_kwargs(
                tier,
                self.messages,
                reasoning_style="openrouter",
            )["extra_body"],
            {"reasoning": {"enabled": False}},
        )
        self.assertEqual(
            build_request_kwargs(
                tier,
                self.messages,
                reasoning_style="qwen",
            )["extra_body"],
            {"chat_template_kwargs": {"enable_thinking": False}},
        )

    def test_generic_compatible_endpoint_can_only_use_raw_overrides(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=OpenAICompatibleTierOptions(
                thinking=True,
                request_overrides={"enable_thinking": True},
            ),
        )
        kwargs = build_request_kwargs(tier, self.messages, max_tokens=100)

        self.assertNotIn("reasoning_effort", kwargs)
        self.assertEqual(kwargs["extra_body"], {"enable_thinking": True})
        self.assertEqual(kwargs["max_tokens"], 4096)


class TestProviderFactory(unittest.TestCase):
    def _config(
        self,
        provider: str,
        *,
        base_url: str | None = None,
        reasoning_style: str | None = None,
    ):
        from trans_novel.config import Config

        llm = {
            "provider": provider,
            "tiers": {"strong": {"model": "m"}},
        }
        if base_url is not None:
            llm["base_url"] = base_url
        if reasoning_style is not None:
            llm["reasoning_style"] = reasoning_style
        return Config.from_dict({"llm": llm})

    def test_builds_each_provider_from_its_own_module(self):
        from trans_novel.llm.factory import build_client
        from trans_novel.llm.providers.ollama import OllamaClient
        from trans_novel.llm.providers.openai import OpenAIClient
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleClient,
        )
        from trans_novel.llm.providers.openrouter import OpenRouterClient
        from trans_novel.llm.providers.vllm import VLLMClient

        cases = (
            ("openai", OpenAIClient, None),
            ("openrouter", OpenRouterClient, None),
            ("openai-compatible", OpenAICompatibleClient, "https://example.test/v1"),
            ("ollama", OllamaClient, None),
            ("vllm", VLLMClient, None),
        )
        for provider, expected_type, base_url in cases:
            with self.subTest(provider=provider):
                self.assertIsInstance(
                    build_client(self._config(provider, base_url=base_url)),
                    expected_type,
                )

    def test_local_provider_defaults(self):
        from trans_novel.llm.factory import build_client
        from trans_novel.llm.providers.ollama import OllamaClient
        from trans_novel.llm.providers.vllm import VLLMClient

        ollama = build_client(self._config("ollama"))
        vllm = build_client(self._config("vllm"))
        assert isinstance(ollama, OllamaClient)
        assert isinstance(vllm, VLLMClient)

        self.assertEqual(ollama.base_url, "http://localhost:11434/v1")
        self.assertEqual(vllm.base_url, "http://localhost:8000/v1")
        self.assertFalse(ollama.requires_api_key)
        self.assertFalse(vllm.requires_api_key)

        with patch.dict(os.environ, {}, clear=True):
            ollama.validate_credentials()
            vllm.validate_credentials()

    def test_remote_provider_validates_api_key_before_request(self):
        from trans_novel.llm.factory import build_client

        client = build_client(self._config("deepseek"))
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DEEPSEEK_API_KEY"):
                client.validate_credentials()
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "secret"}, clear=True):
            client.validate_credentials()

    def test_generic_provider_requires_base_url(self):
        from trans_novel.llm.factory import build_client

        with self.assertRaisesRegex(ValueError, "base_url"):
            build_client(self._config("openai-compatible"))

    def test_compatible_clients_use_configured_reasoning_style(self):
        from trans_novel.llm.factory import build_client
        from trans_novel.llm.providers.ollama import OllamaClient
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleClient,
        )
        from trans_novel.llm.providers.vllm import VLLMClient

        compatible = build_client(
            self._config(
                "openai-compatible",
                base_url="https://example.test/v1",
                reasoning_style="deepseek",
            )
        )
        ollama = build_client(self._config("ollama", reasoning_style="openai"))
        vllm = build_client(self._config("vllm", reasoning_style="openrouter"))
        assert isinstance(compatible, OpenAICompatibleClient)
        assert isinstance(ollama, OllamaClient)
        assert isinstance(vllm, VLLMClient)

        self.assertEqual(compatible.reasoning_style, "deepseek")
        self.assertEqual(ollama.reasoning_style, "openai")
        self.assertEqual(vllm.reasoning_style, "openrouter")


class TestOutputTruncationDetection(unittest.TestCase):
    """截断检测：finish_reason=length → 抛 OutputTruncationError + 事件，不进 json 解析。"""

    def _client(self, cfg_max_tokens=None):
        from trans_novel.config import Config
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleClient,
        )

        llm = {
            "provider": "openai-compatible",
            "base_url": "https://example.test/v1",
            "tiers": {"strong": {"model": "m"}},
        }
        if cfg_max_tokens is not None:
            llm["max_tokens"] = cfg_max_tokens
        cfg = Config.from_dict({"llm": llm})
        return OpenAICompatibleClient(cfg.llm)

    def _fake_response(
        self,
        finish_reason="length",
        completion_tokens=8192,
        content='{"a": 1}',
        reasoning="",
    ):
        usage = SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=completion_tokens,
            total_tokens=100 + completion_tokens,
        )
        choice = SimpleNamespace(
            finish_reason=finish_reason,
            message=SimpleNamespace(content=content, reasoning=reasoning),
        )
        return SimpleNamespace(choices=[choice], usage=usage)

    def _fake_sdk(self, response):
        class _Completions:
            def create(self, **kwargs):
                return response

        return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    def test_truncated_raises_and_emits_event_and_skips_json_repair(self):
        from trans_novel.llm.errors import OutputTruncationError

        client = self._client()
        events = []
        client.set_event_sink(lambda event, **data: events.append((event, data)))
        fake_sdk = self._fake_sdk(self._fake_response())
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            with patch(
                "trans_novel.llm.base.parse_json_loose",
                side_effect=AssertionError("截断应在 json 解析前被拦截"),
            ):
                with self.assertRaises(OutputTruncationError) as ctx:
                    client.complete_json(
                        [{"role": "user", "content": "x"}],
                        tier="strong",
                        stage="Polisher",
                    )

        self.assertEqual(ctx.exception.reason, "output_truncated")
        self.assertEqual(ctx.exception.completion_tokens, 8192)
        self.assertIn("max_tokens", str(ctx.exception))
        self.assertIn("output_truncated", str(ctx.exception))
        self.assertTrue(
            any(event == "llm_truncated" for event, _ in events),
            "截断时应发出 llm_truncated 事件",
        )
        truncated = next(data for event, data in events if event == "llm_truncated")
        self.assertEqual(truncated["stage"], "Polisher")
        self.assertEqual(truncated["tier"], "strong")
        self.assertEqual(truncated["finish_reason"], "length")
        self.assertEqual(truncated["completion_tokens"], 8192)

    def test_truncation_is_not_retried(self):
        from trans_novel.llm.errors import OutputTruncationError

        client = self._client()
        fake_sdk = self._fake_sdk(self._fake_response())
        calls = {"n": 0}
        original_create = fake_sdk.chat.completions.create

        def counting_create(**kwargs):
            calls["n"] += 1
            return original_create(**kwargs)

        fake_sdk.chat.completions.create = counting_create
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            with self.assertRaises(OutputTruncationError):
                client.complete([{"role": "user", "content": "x"}])

        self.assertEqual(calls["n"], 1, "截断是配置问题，不应重试")

    def test_non_truncated_returns_content(self):
        client = self._client()
        fake_sdk = self._fake_sdk(self._fake_response(finish_reason="stop"))
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            result = client.complete([{"role": "user", "content": "x"}])
        self.assertEqual(result, '{"a": 1}')

    def test_max_tokens_falls_back_to_global_default(self):
        # Option A 总帐口径（2026-10-23）：ledger = cfg.llm.max_tokens = 单请求
        # input+output 总帐；未显式传参时生效输出 = ledger − est_input。
        # 本用例 messages=[{"role":"user","content":"x"}] → est=ceil(1/1.5)=1。
        client = self._client(cfg_max_tokens=100000)
        captured = {}
        response = self._fake_response(finish_reason="stop")
        fake_sdk = self._fake_sdk(response)
        original_create = fake_sdk.chat.completions.create

        def capturing_create(**kwargs):
            captured.update(kwargs)
            return original_create(**kwargs)

        fake_sdk.chat.completions.create = capturing_create
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            client.complete([{"role": "user", "content": "x"}])

        self.assertEqual(captured["max_tokens"], 100000 - 1)

    def test_explicit_max_tokens_takes_priority_over_global(self):
        client = self._client(cfg_max_tokens=100000)
        captured = {}
        response = self._fake_response(finish_reason="stop")
        fake_sdk = self._fake_sdk(response)
        original_create = fake_sdk.chat.completions.create

        def capturing_create(**kwargs):
            captured.update(kwargs)
            return original_create(**kwargs)

        fake_sdk.chat.completions.create = capturing_create
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            client.complete(
                [{"role": "user", "content": "x"}],
                max_tokens=100,
            )

        self.assertEqual(captured["max_tokens"], 100)


class TestEmptyContentDetection(unittest.TestCase):
    """空响应侦测：finish_reason=stop 且 content=\"\" 但 reasoning>0 → 抛 EmptyContentError。"""

    def _client(self, cfg_max_tokens=None):
        from trans_novel.config import Config
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleClient,
        )

        llm = {
            "provider": "openai-compatible",
            "base_url": "https://example.test/v1",
            "tiers": {"strong": {"model": "m"}},
        }
        if cfg_max_tokens is not None:
            llm["max_tokens"] = cfg_max_tokens
        cfg = Config.from_dict({"llm": llm})
        return OpenAICompatibleClient(cfg.llm)

    def _fake_response(self, finish_reason="stop", content="", reasoning=""):
        usage = SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=500,
            total_tokens=600,
        )
        choice = SimpleNamespace(
            finish_reason=finish_reason,
            message=SimpleNamespace(content=content, reasoning=reasoning),
        )
        return SimpleNamespace(choices=[choice], usage=usage)

    def _fake_sdk(self, response):
        class _Completions:
            def create(self, **kwargs):
                return response

        return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    def test_empty_content_with_reasoning_raises_and_not_retried(self):
        from trans_novel.llm.errors import EmptyContentError

        client = self._client()
        fake_sdk = self._fake_sdk(
            self._fake_response(finish_reason="stop", content="", reasoning="思考了很多")
        )
        calls = {"n": 0}
        original_create = fake_sdk.chat.completions.create

        def counting_create(**kwargs):
            calls["n"] += 1
            return original_create(**kwargs)

        fake_sdk.chat.completions.create = counting_create
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            with self.assertRaises(EmptyContentError) as ctx:
                client.complete([{"role": "user", "content": "x"}])

        self.assertEqual(ctx.exception.reason, "empty_content")
        self.assertEqual(ctx.exception.reasoning_len, len("思考了很多"))
        self.assertEqual(calls["n"], 1, "空响应不触发 tenacity 重试")

    def test_empty_content_without_reasoning_returns_empty(self):
        # content 空且 reasoning 也空 → 不拦，维持原行为（返回空串）。
        client = self._client()
        fake_sdk = self._fake_sdk(
            self._fake_response(finish_reason="stop", content="", reasoning="")
        )
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            result = client.complete([{"role": "user", "content": "x"}])
        self.assertEqual(result, "")

    def test_non_empty_content_with_reasoning_returns_content(self):
        # 正常路径：content 非空（即使有 reasoning）不受影响。
        client = self._client()
        fake_sdk = self._fake_sdk(
            self._fake_response(finish_reason="stop", content='{"a": 1}', reasoning="思考")
        )
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            result = client.complete([{"role": "user", "content": "x"}])
        self.assertEqual(result, '{"a": 1}')


class TestSamplingConfigPassthrough(unittest.TestCase):
    """採樣參數透傳：config 解析 + 請求 payload 路由 + 家族門禁。"""

    messages = [{"role": "user", "content": "x"}]

    # ── config 解析 ───────────────────────────────────────────────────────
    def test_valid_sampling_passes_for_compatible(self):
        from trans_novel.config import Config

        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai-compatible",
                    "base_url": "https://example.test/v1",
                    "sampling": {
                        "temperature": 1.0,
                        "top_p": 0.95,
                        "top_k": 20,
                        "min_p": 0.0,
                        "presence_penalty": 0.0,
                        "repetition_penalty": 1.0,
                    },
                    "tiers": {"strong": {"model": "m"}},
                }
            }
        )
        self.assertEqual(cfg.llm.sampling.temperature, 1.0)
        self.assertEqual(cfg.llm.sampling.top_k, 20)

    def test_out_of_range_temperature_raises(self):
        from trans_novel.config import Config

        with self.assertRaises(ValueError):
            Config.from_dict(
                {
                    "llm": {
                        "provider": "openai-compatible",
                        "base_url": "https://example.test/v1",
                        "sampling": {"temperature": 3.0},
                        "tiers": {"strong": {"model": "m"}},
                    }
                }
            )

    def test_non_finite_sampling_values_raise(self):
        from trans_novel.config import Config

        for value in (float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Config.from_dict(
                    {
                        "llm": {
                            "provider": "openai-compatible",
                            "base_url": "https://example.test/v1",
                            "sampling": {"repetition_penalty": value},
                            "tiers": {"strong": {"model": "m"}},
                        }
                    }
                )

    def test_unknown_sampling_key_raises(self):
        from trans_novel.config import Config

        with self.assertRaises(ValueError):
            Config.from_dict(
                {
                    "llm": {
                        "provider": "openai-compatible",
                        "base_url": "https://example.test/v1",
                        "sampling": {"nucleus": 0.5},
                        "tiers": {"strong": {"model": "m"}},
                    }
                }
            )

    def test_non_compatible_extended_key_raises(self):
        from trans_novel.config import Config

        with self.assertRaises(ValueError):
            Config.from_dict(
                {
                    "llm": {
                        "provider": "deepseek",
                        "sampling": {"top_k": 20},
                        "tiers": {"strong": {"model": "m"}},
                    }
                }
            )

    def test_underscore_compatible_provider_allows_extended_key(self):
        # factory 也接受 openai_compatible，家族门禁必须使用同一规范化语义。
        from trans_novel.config import Config

        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai_compatible",
                    "base_url": "https://example.test/v1",
                    "sampling": {"top_k": 20},
                    "tiers": {"strong": {"model": "m"}},
                }
            }
        )
        self.assertEqual(cfg.llm.sampling.top_k, 20)

    def test_non_compatible_chat_template_raises(self):
        # 用真实存在的模板文件，确保 ValueError 来自 provider 门禁而非文件缺失。
        import os
        import tempfile

        from trans_novel.config import Config

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jinja")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{{ messages }}")
            with self.assertRaisesRegex(ValueError, "不支持 chat_template"):
                Config.from_dict(
                    {
                        "llm": {
                            "provider": "openai",
                            "chat_template": p,
                            "tiers": {"strong": {"model": "m"}},
                        }
                    }
                )

    def test_non_compatible_tier_extended_sampling_raises(self):
        # 逐档 sampling 的扩展欄位同样只允许兼容家族（deepseek 擋下）。
        from trans_novel.config import Config

        with self.assertRaisesRegex(ValueError, "tiers.strong.sampling"):
            Config.from_dict(
                {
                    "llm": {
                        "provider": "deepseek",
                        "tiers": {
                            "strong": {
                                "model": "m",
                                "options": {"sampling": {"top_k": 20}},
                            }
                        },
                    }
                }
            )

    def test_chat_template_missing_file_raises(self):
        from trans_novel.config import Config

        with self.assertRaises(ValueError):
            Config.from_dict(
                {
                    "llm": {
                        "provider": "openai-compatible",
                        "base_url": "https://example.test/v1",
                        "chat_template": "/nonexistent/path.jinja",
                        "tiers": {"strong": {"model": "m"}},
                    }
                }
            )

    def test_chat_template_file_loaded(self):
        import os
        import tempfile

        from trans_novel.config import Config

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jinja")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{{ messages }}")
            cfg = Config.from_dict(
                {
                    "llm": {
                        "provider": "openai-compatible",
                        "base_url": "https://example.test/v1",
                        "chat_template": p,
                        "tiers": {"strong": {"model": "m"}},
                    }
                }
            )
            self.assertEqual(cfg.llm.chat_template_content, "{{ messages }}")

    def test_tier_options_sampling_extracted(self):
        from trans_novel.config import Config

        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai-compatible",
                    "base_url": "https://example.test/v1",
                    "tiers": {
                        "strong": {
                            "model": "m",
                            "options": {"sampling": {"temperature": 0.7, "top_k": 20}},
                        }
                    },
                }
            }
        )
        self.assertEqual(cfg.llm.tiers["strong"].sampling.temperature, 0.7)
        self.assertEqual(cfg.llm.tiers["strong"].sampling.top_k, 20)
        # sampling 已从 options 抽取，不污染 provider 专属 options
        self.assertNotIn("sampling", cfg.llm.tiers["strong"].options)

    # ── 請求 payload 路由 ─────────────────────────────────────────────────
    def _compatible_tier(self, **opts):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleTierOptions,
        )

        return ResolvedTier(
            model="m",
            options=OpenAICompatibleTierOptions(thinking=False, **opts),
        )

    def test_global_sampling_routes_top_level_and_extra_body(self):
        from trans_novel.config import SamplingConfig
        from trans_novel.llm.providers.openai_compatible import build_request_kwargs

        kwargs = build_request_kwargs(
            self._compatible_tier(),
            self.messages,
            global_sampling=SamplingConfig(
                temperature=1.0,
                top_p=0.95,
                top_k=20,
                min_p=0.0,
                presence_penalty=0.0,
                repetition_penalty=1.0,
            ),
        )
        self.assertEqual(kwargs["temperature"], 1.0)
        self.assertEqual(kwargs["top_p"], 0.95)
        self.assertEqual(kwargs["presence_penalty"], 0.0)
        self.assertEqual(kwargs["extra_body"]["top_k"], 20)
        self.assertEqual(kwargs["extra_body"]["min_p"], 0.0)
        self.assertEqual(kwargs["extra_body"]["repetition_penalty"], 1.0)

    def test_tier_sampling_overrides_global(self):
        from trans_novel.config import SamplingConfig
        from trans_novel.llm.providers.openai_compatible import build_request_kwargs

        kwargs = build_request_kwargs(
            self._compatible_tier(),
            self.messages,
            global_sampling=SamplingConfig(temperature=1.0, top_p=0.95),
            tier_sampling=SamplingConfig(temperature=0.7, top_k=10),
        )
        self.assertEqual(kwargs["temperature"], 0.7)  # 覆盖
        self.assertEqual(kwargs["top_p"], 0.95)  # 来自全域
        self.assertEqual(kwargs["extra_body"]["top_k"], 10)

    def test_no_sampling_fields_when_unconfigured(self):
        from trans_novel.llm.providers.openai_compatible import build_request_kwargs

        kwargs = build_request_kwargs(self._compatible_tier(), self.messages)
        for key in (
            "temperature",
            "top_p",
            "presence_penalty",
            "frequency_penalty",
            "top_k",
            "min_p",
            "repetition_penalty",
        ):
            self.assertNotIn(key, kwargs)
            self.assertNotIn(key, kwargs.get("extra_body", {}))

    def test_chat_template_content_routes_to_extra_body(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(
            model="m",
            options=OpenAICompatibleTierOptions(thinking=True, reasoning_effort="high"),
        )
        kwargs = build_request_kwargs(
            tier,
            self.messages,
            chat_template_content="{{ messages }}",
            reasoning_style="qwen",
        )
        self.assertEqual(kwargs["extra_body"]["chat_template"], "{{ messages }}")
        # 與 chat_template_kwargs（思考方言）並存
        self.assertIn("chat_template_kwargs", kwargs["extra_body"])

    def test_client_passes_tier_sampling_from_config(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from trans_novel.config import Config
        from trans_novel.llm.providers.openai_compatible import (
            OpenAICompatibleClient,
        )

        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai-compatible",
                    "base_url": "https://example.test/v1",
                    "sampling": {"temperature": 1.0, "top_p": 0.95},
                    "tiers": {
                        "strong": {
                            "model": "m",
                            "options": {"sampling": {"temperature": 0.7, "top_k": 20}},
                        }
                    },
                }
            }
        )
        client = OpenAICompatibleClient(cfg.llm)
        captured = {}

        class _Completions:
            def create(self, **kwargs):
                captured.update(kwargs)
                usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
                choice = SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content="ok", reasoning=""),
                )
                return SimpleNamespace(choices=[choice], usage=usage)

        fake_sdk = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
        with patch.object(client, "_ensure_client", return_value=fake_sdk):
            client.complete([{"role": "user", "content": "x"}], tier="strong")

        self.assertEqual(captured["temperature"], 0.7)  # tier 覆盖
        self.assertEqual(captured["top_p"], 0.95)  # 来自全域
        self.assertEqual(captured["extra_body"]["top_k"], 20)


class TestStructuredOutputSchema(unittest.TestCase):
    """JSON Schema 结构化输出：provider 能力分级与透传。"""

    messages = [{"role": "user", "content": "x"}]
    schema = {
        "type": "object",
        "properties": {"result": {"type": "string"}},
        "required": ["result"],
    }

    def test_vllm_supports_schema_uses_json_schema_response_format(self):
        from trans_novel.config import LLMConfig, TierConfig
        from trans_novel.llm.providers.vllm import VLLMClient

        client = VLLMClient(
            LLMConfig(
                provider="vllm",
                tiers={"strong": TierConfig(model="m")},
            )
        )
        kwargs = client._build_request_kwargs(
            client.tiers["strong"],
            self.messages,
            json_mode=True,
            max_tokens=None,
            schema=self.schema,
            stage="Translator",
        )
        self.assertEqual(
            kwargs["response_format"],
            {
                "type": "json_schema",
                "json_schema": {"name": "Translator", "schema": self.schema},
            },
        )
        # json_schema 分支不发 json_object，也不改 messages。
        self.assertNotIn("json", kwargs["messages"][0]["content"].lower())

    def test_openai_supports_schema_uses_json_schema_response_format(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.openai import (
            OpenAITierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(model="m", options=OpenAITierOptions())
        kwargs = build_request_kwargs(
            tier, self.messages, json_mode=True, schema=self.schema, stage="Reviewer"
        )
        self.assertEqual(
            kwargs["response_format"],
            {
                "type": "json_schema",
                "json_schema": {"name": "Reviewer", "schema": self.schema},
            },
        )

    def test_deepseek_unsupported_schema_downgrades_to_json_object_with_prompt(self):
        from trans_novel.llm.providers._openai_compatible import ResolvedTier
        from trans_novel.llm.providers.deepseek import (
            DeepSeekTierOptions,
            build_request_kwargs,
        )

        tier = ResolvedTier(model="m", options=DeepSeekTierOptions(thinking=False))
        with self.assertLogs(
            "trans_novel.llm.providers._openai_compatible", level="WARNING"
        ) as logs:
            kwargs = build_request_kwargs(tier, self.messages, json_mode=True, schema=self.schema)
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        # schema 摘要被注入到 system/user 指令中。
        blob = json.dumps(self.schema, ensure_ascii=False)
        self.assertIn(blob, kwargs["messages"][0]["content"])
        self.assertIn("schema", kwargs["messages"][0]["content"])
        self.assertIn("已降级", logs.output[0])

    def test_no_schema_request_body_identical_regardless_of_support(self):
        from trans_novel.llm.providers._openai_compatible import base_request_kwargs

        without = base_request_kwargs("m", self.messages, json_mode=True)
        with_support = base_request_kwargs(
            "m",
            self.messages,
            json_mode=True,
            supports_json_schema=True,
        )
        self.assertEqual(without, with_support)
        self.assertEqual(
            without,
            {
                "model": "m",
                "messages": [
                    {"role": "system", "content": "Output must be valid json."},
                    {"role": "user", "content": "x\n\nOutput must be valid json."},
                ],
                "stream": False,
                "response_format": {"type": "json_object"},
            },
        )

    def test_fake_client_records_schema(self):
        client = FakeClient()
        client.complete(self.messages, tier="strong", json_mode=True, schema=self.schema)
        self.assertEqual(client.calls[0]["schema"], self.schema)
        self.assertTrue(client.calls[0]["json_mode"])

    def test_fake_client_schema_implicitly_enables_json_mode(self):
        client = FakeClient(handler=lambda _messages, _tier, json_mode: "[]" if json_mode else "")

        self.assertEqual(client.complete_json(self.messages, schema=self.schema), [])
        self.assertTrue(client.calls[0]["json_mode"])


class TestAgentAskJsonSchemaPassthrough(unittest.TestCase):
    """Agent._ask_json 将 schema 透传给 complete_json。"""

    def test_ask_json_passes_schema_to_client(self):
        from trans_novel.agents.base import Agent
        from trans_novel.config import Config
        from trans_novel.llm.providers.fake import FakeClient

        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "m"}}},
                "source_lang": "ja",
                "target_lang": "zh",
            }
        )
        fake = FakeClient()
        agent = Agent(fake, cfg)
        schema = {"type": "object", "properties": {"a": {"type": "string"}}}
        agent._ask_json("sys", "usr", tier="strong", schema=schema)
        self.assertEqual(fake.calls[0]["schema"], schema)


if __name__ == "__main__":
    unittest.main()

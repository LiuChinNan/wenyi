"""strata provider 建構與金鑰契約測試（離線）。"""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from trans_novel.config import Config


def _config(provider: str = "strata", **llm_extra):
    llm = {"provider": provider, "tiers": {"strong": {"model": "m"}}}
    llm.update(llm_extra)
    return Config.from_dict({"llm": llm})


class TestStrataClientContract(unittest.TestCase):
    def test_builds_strata_client(self):
        from trans_novel.llm.factory import build_client
        from trans_novel.llm.providers.strata import StrataClient

        self.assertIsInstance(build_client(_config("strata")), StrataClient)

    def test_defaults(self):
        from trans_novel.llm.factory import build_client

        client = build_client(_config("strata"))
        self.assertEqual(client.base_url, "http://localhost:18001/v1")
        self.assertEqual(client.api_key_env, "STRATA_API_KEY")
        self.assertTrue(client.requires_api_key)
        self.assertTrue(client.supports_json_schema)

    def test_api_key_env_override(self):
        from trans_novel.llm.factory import build_client

        client = build_client(_config("strata", api_key_env="OTHER_KEY"))
        self.assertEqual(client.api_key_env, "OTHER_KEY")

    def test_validate_credentials_fails_loud_without_key(self):
        from trans_novel.llm.factory import build_client

        client = build_client(_config("strata"))
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "STRATA_API_KEY"):
                client.validate_credentials()

    def test_validate_credentials_passes_with_key(self):
        from trans_novel.llm.factory import build_client

        client = build_client(_config("strata"))
        with patch.dict(os.environ, {"STRATA_API_KEY": "secret"}, clear=True):
            client.validate_credentials()

    def test_base_url_override(self):
        from trans_novel.llm.factory import build_client

        client = build_client(_config("strata", base_url="http://example.test/v1"))
        self.assertEqual(client.base_url, "http://example.test/v1")

    def test_unknown_provider_message_mentions_strata(self):
        from trans_novel.llm.factory import build_client

        with self.assertRaisesRegex(ValueError, "strata"):
            build_client(_config("nope-not-a-provider"))

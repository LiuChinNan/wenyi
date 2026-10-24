"""通过 Strata（llama.cpp 系）服务的 OpenAI 兼容接口调用本地模型。

與 vLLM 的差異僅三項，故沿用兼容基底、不複製請求組裝邏輯：
1. 預設端點 ``http://localhost:18001/v1``；
2. 必須提供 API key（``STRATA_API_KEY``），無 key 即 fail-loud；
3. 支援 ``response_format.json_schema``（實測 strict 生效）。

注意 reasoning：本 provider 需搭 ``reasoning_style: openai``（頂層
``reasoning_effort``）。實測 Strata 會忽略
``chat_template_kwargs.reasoning_effort`` 巢狀欄位，僅接受頂層欄位，
故 ``qwen`` 風格在此等同二元開關（thinking on/off），無分級。
"""

from ...config import LLMConfig
from .openai_compatible import OpenAICompatibleClient

DEFAULT_BASE_URL = "http://localhost:18001/v1"
DEFAULT_API_KEY_ENV = "STRATA_API_KEY"


class StrataClient(OpenAICompatibleClient):
    # Strata 為 llama.cpp 系，支援 json_schema 文法約束輸出。
    supports_json_schema = True

    def __init__(self, cfg: LLMConfig):
        """以 Strata 預設端點初始化必須帶金鑰的兼容客戶端。"""
        super().__init__(
            cfg,
            provider_name="Strata",
            default_base_url=DEFAULT_BASE_URL,
            default_api_key_env=DEFAULT_API_KEY_ENV,
            requires_api_key=True,
        )

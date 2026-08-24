"""LLM 传输层的协议错误与用户可见异常。"""
from __future__ import annotations

__all__ = ["EmptyContentError", "OutputTruncationError"]


class OutputTruncationError(ValueError):
    """模型输出被 max_tokens 截断（finish_reason=length）。

    继承 ``ValueError`` 以被 CLI 边界捕获并显示中文消息；``reason``
    为稳定 snake_case 错误码，供内部裁决逻辑使用。
    """

    def __init__(
        self,
        *,
        stage: str | None,
        tier: str,
        completion_tokens: int,
    ) -> None:
        super().__init__(
            f"模型输出被 max_tokens 截断（finish_reason=length，"
            f"completion_tokens={completion_tokens}）。"
            "请增大 llm.max_tokens 或减小批次大小。"
            "错误码：output_truncated"
        )
        self.reason = "output_truncated"
        self.stage = stage
        self.tier = tier
        self.completion_tokens = completion_tokens


class EmptyContentError(ValueError):
    """thinking 模型烧尽输出预算、正文为空（finish_reason=stop 但 content=\"\"）。

    继承 ``ValueError`` 以被 CLI 边界捕获并显示中文消息；``reason``
    为稳定 snake_case 错误码，供内部裁决逻辑使用。
    """

    def __init__(
        self,
        *,
        stage: str | None,
        tier: str,
        reasoning_len: int,
        completion_tokens: int,
    ) -> None:
        super().__init__(
            f"模型输出正文为空（finish_reason=stop 但 content=\"\"，"
            f"reasoning_len={reasoning_len}，completion_tokens={completion_tokens}）。"
            "thinking 模型可能把输出预算全部烧在推理上而未吐答案。"
            "请减小批次大小或降低 reasoning_effort / 关闭 thinking。"
            "错误码：empty_content"
        )
        self.reason = "empty_content"
        self.stage = stage
        self.tier = tier
        self.reasoning_len = reasoning_len
        self.completion_tokens = completion_tokens

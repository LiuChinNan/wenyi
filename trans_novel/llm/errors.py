"""LLM 传输层的协议错误与用户可见异常。"""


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

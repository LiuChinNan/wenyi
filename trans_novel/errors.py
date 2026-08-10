"""共享错误收敛工具。

把异常收敛成可持久化的稳定字段，避免原始异常文本（可能含路径、密钥、
请求/响应体）泄漏进 result / events / trace。
"""

from __future__ import annotations


def error_record(error: BaseException) -> dict[str, str]:
    """把异常收敛成 ``{code, error_type}``，供落盘用。

    ``code`` 优先取协议错误码（如 ``ReviewOutputError.reason``），否则退化为
    异常类名；``error_type`` 为异常类名。两者皆稳定、不含原始 message。
    """
    code = getattr(error, "reason", None)
    if not code:
        code = type(error).__name__
    return {"code": str(code), "error_type": type(error).__name__}

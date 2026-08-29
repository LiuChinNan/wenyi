"""共享错误收敛工具。

把异常收敛成可持久化的稳定字段，避免原始异常文本（可能含路径、密钥、
请求/响应体）泄漏进 result / events / trace。
"""

from __future__ import annotations

import re

_REASON_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def error_record(error: BaseException) -> dict[str, str]:
    """把异常收敛成 ``{code, error_type}``，供落盘用。

    ``code`` 优先取协议错误码（如 ``ReviewOutputError.reason``），且仅当其匹配
    ``^[a-z][a-z0-9_]*$`` 时采用；否则退化为异常类名。``error_type`` 为异常类名。
    两者皆稳定、不含原始 message。
    """
    code = getattr(error, "reason", None)
    if code and isinstance(code, str) and _REASON_PATTERN.match(code):
        pass
    else:
        code = type(error).__name__
    return {"code": str(code), "error_type": type(error).__name__}

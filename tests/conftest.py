"""Pytest 配置：``--with-llm`` 开关，默认跳过真实 LLM / 重模型测试。

真实模型测试（如 ``test_nlp_real.py`` 的真实 HanLP）标注 ``@pytest.mark.llm``；
默认运行不执行，需 ``pytest --with-llm`` 才跑。避免每次测试都调用真实 LLM / 重模型。

等价选择：``pytest -m llm`` 也可单独跑这批测试。
"""
from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--with-llm",
        action="store_true",
        default=False,
        help="运行标注为 llm 的真实模型 / 真实 LLM 测试（默认跳过）",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "llm: 需要真实 LLM / 重模型（如 HanLP）的测试，默认跳过，需 --with-llm",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if config.getoption("--with-llm"):
        return
    skip_llm = pytest.mark.skip(
        reason="需要 --with-llm 才运行真实 LLM / 重模型测试"
    )
    for item in items:
        if "llm" in item.keywords:
            item.add_marker(skip_llm)

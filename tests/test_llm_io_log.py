"""全量 LLM I/O 审计日志测试。"""

from __future__ import annotations

import json
import multiprocessing
import os
import tempfile

from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.runstore import RunStore


def _make_store(tmpdir: str) -> RunStore:
    """创建临时 RunStore 实例。"""
    return RunStore(os.path.join(tmpdir, "state"), create=True)


def test_flag_on_writes_both_files() -> None:
    """flag 开：Agent 调用后两文件各 >=1 行，内容可 json.loads。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: '{"ok": true}')
        # 模拟 runtime.bind_llm_events 的绑定逻辑
        client.set_io_sink(store.log_llm_io)

        result = client.complete_json(
            [{"role": "user", "content": "hello"}],
            tier="cheap",
            stage="test_stage",
        )
        assert result == {"ok": True}

        # 验证两文件存在且各 >=1 行
        prompts_path = store.llm_prompts_path
        responses_path = store.llm_responses_path
        assert os.path.exists(prompts_path), "llm_prompts.jsonl 应存在"
        assert os.path.exists(responses_path), "llm_responses.jsonl 应存在"

        with open(prompts_path, encoding="utf-8") as f:
            prompt_lines = [json.loads(line) for line in f if line.strip()]
        assert len(prompt_lines) >= 1
        # 验证 request 行含完整 messages
        req = prompt_lines[0]
        assert "messages" in req
        assert req["tier"] == "cheap"
        assert req["stage"] == "test_stage"
        assert req["json_mode"] is True
        assert req["max_tokens"] is None

        with open(responses_path, encoding="utf-8") as f:
            resp_lines = [json.loads(line) for line in f if line.strip()]
        assert len(resp_lines) >= 1
        # 验证 response 行含完整 content
        resp = resp_lines[0]
        assert "content" in resp
        assert resp["tier"] == "cheap"
        assert resp["stage"] == "test_stage"


def test_flag_off_no_files() -> None:
    """flag 关（默认）：不绑 sink → 两文件不存在。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: "[]")
        # 不绑 io_sink（模拟 log_llm_io=False 时不绑）
        client.complete([{"role": "user", "content": "hi"}], tier="strong")

        assert not os.path.exists(store.llm_prompts_path)
        assert not os.path.exists(store.llm_responses_path)


def test_unbound_sink_no_error() -> None:
    """sink 未绑定时 complete 正常返回不报错。"""
    client = FakeClient(handler=lambda m, t, j: "[]")
    # 未绑 io_sink（_io_sink 为 None）
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result == "[]"
    # 无异常即通过


def test_multiple_calls_append() -> None:
    """多次调用追加式写入，每调用产生一行。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: '{"n": 1}')
        client.set_io_sink(store.log_llm_io)

        client.complete_json([{"role": "user", "content": "a"}], tier="strong")
        client.complete_json([{"role": "user", "content": "b"}], tier="strong")
        client.complete_json([{"role": "user", "content": "c"}], tier="strong")

        with open(store.llm_prompts_path, encoding="utf-8") as f:
            prompt_lines = [line for line in f if line.strip()]
        assert len(prompt_lines) == 3

        with open(store.llm_responses_path, encoding="utf-8") as f:
            resp_lines = [line for line in f if line.strip()]
        assert len(resp_lines) == 3


def test_sink_failure_does_not_break_call() -> None:
    """sink 写入失败时 complete 仍正常返回（吞异常）。"""
    client = FakeClient(handler=lambda m, t, j: "ok")

    def broken_sink(direction: str, record: dict) -> None:
        raise OSError("disk full")

    client.set_io_sink(broken_sink)
    result = client.complete([{"role": "user", "content": "x"}])
    assert result == "ok"


def test_full_text_no_truncation() -> None:
    """PRD 硬约束：request 行含完整 messages、response 行含完整 content，不截断。"""
    long_text = "全" * 100_000  # 10 万字符，远超常见截断阈值
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: long_text)
        client.set_io_sink(store.log_llm_io)

        messages = [
            {"role": "system", "content": long_text},
            {"role": "user", "content": long_text},
        ]
        client.complete(messages, tier="strong", stage="truncate_probe")

        with open(store.llm_prompts_path, encoding="utf-8") as f:
            req = json.loads(next(line for line in f if line.strip()))
        assert req["messages"] == messages, "request 行 messages 必须全文落盘"

        with open(store.llm_responses_path, encoding="utf-8") as f:
            resp = json.loads(next(line for line in f if line.strip()))
        assert resp["content"] == long_text, "response 行 content 必须全文落盘"


# ── P3 跨进程 JSONL 锁 validate-first ─────────────────────────────────────

def _worker_append(path: str, prefix: str, count: int) -> None:
    """子进程工作函数：向指定 JSONL 文件追加 count 行。"""
    with open(path, "a", encoding="utf-8") as f:
        for i in range(count):
            row = {"ts": "2026-09-01T00:00:00", "proc": prefix, "i": i}
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def test_two_process_append_integrity() -> None:
    """P3 validate-first：两进程并发 append 同一 JSONL 文件，验证无撕裂/交错行。

    结论：管线的 `.run.lock` 已跨进程序列化 state 目录访问，
    实际运行中两进程不会同时写同一文件。本测试在 OS 层面验证
    POSIX 下小行 append 的原子性（单行 < PIPE_BUF 时 OS 保证原子写）。
    若测试证明会损坏 → 复用 `event_lock()`（.events.lock），不发明新锁。
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        prompts_path = store.llm_prompts_path
        responses_path = store.llm_responses_path
        # 确保文件存在
        store.ensure_dirs()
        open(prompts_path, "a", encoding="utf-8").close()
        open(responses_path, "a", encoding="utf-8").close()

        # 起 2 个子进程，各写 50 行到同一文件
        ctx = multiprocessing.get_context("fork")
        procs = [
            ctx.Process(target=_worker_append, args=(prompts_path, "A", 50)),
            ctx.Process(target=_worker_append, args=(prompts_path, "B", 50)),
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=30)
        for p in procs:
            assert p.exitcode == 0, f"子进程 {p.pid} 异常退出 code={p.exitcode}"

        # 读回验证：每行都是合法 JSON（无撕裂/交错）
        with open(prompts_path, encoding="utf-8") as f:
            lines = [line for line in f if line.strip()]
        assert len(lines) == 100, f"期望 100 行，实际 {len(lines)}"
        for i, line in enumerate(lines):
            try:
                row = json.loads(line)
                assert "proc" in row and "i" in row, f"第 {i} 行缺字段: {line[:80]}"
            except json.JSONDecodeError as e:
                raise AssertionError(f"第 {i} 行 JSON 损坏（撕裂/交错）: {line[:80]}") from e

        # 结论：POSIX 下小行 append 原子性由 OS 保证；管线 .run.lock 已跨进程序列化，
        # 实际运行中不会两进程同时写。无需额外加 event_lock()。

"""全量 LLM I/O 审计日志测试（单文件 llm_request_logs.jsonl）。"""

from __future__ import annotations

import json
import multiprocessing
import os
import tempfile
import threading

from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.runstore import RunStore


def _make_store(tmpdir: str) -> RunStore:
    """创建临时 RunStore 实例。"""
    return RunStore(os.path.join(tmpdir, "state"), create=True)


def test_flag_on_writes_single_file() -> None:
    """flag 开：单文件 llm_request_logs.jsonl 存在，旧双文件不存在。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: '{"ok": true}')
        client.set_io_sink(store.log_llm_io)

        result = client.complete_json(
            [{"role": "user", "content": "hello"}],
            tier="cheap",
            stage="test_stage",
        )
        assert result == {"ok": True}

        # 单文件存在
        logs_path = store.llm_request_logs_path
        assert os.path.exists(logs_path), "llm_request_logs.jsonl 应存在"
        # 旧双文件不存在
        assert not os.path.exists(os.path.join(store.run_dir, "llm_prompts.jsonl"))
        assert not os.path.exists(os.path.join(store.run_dir, "llm_responses.jsonl"))

        with open(logs_path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        # 一次调用 = 两行（request + response）
        assert len(lines) == 2
        req, resp = lines
        # request 行
        assert "messages" in req
        assert req["tier"] == "cheap"
        assert req["stage"] == "test_stage"
        assert req["json_mode"] is True
        assert req["max_tokens"] is None
        # response 行
        assert "content" in resp
        assert resp["tier"] == "cheap"
        assert resp["stage"] == "test_stage"
        # 同对 stage 一致
        assert req["stage"] == resp["stage"]


def test_flag_off_no_files() -> None:
    """flag 关（默认）：不绑 sink → 单文件不存在。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: "[]")
        client.complete([{"role": "user", "content": "hi"}], tier="strong")

        assert not os.path.exists(store.llm_request_logs_path)


def test_unbound_sink_no_error() -> None:
    """sink 未绑定时 complete 正常返回不报错。"""
    client = FakeClient(handler=lambda m, t, j: "[]")
    result = client.complete([{"role": "user", "content": "hi"}])
    assert result == "[]"


def test_multiple_calls_append() -> None:
    """多次调用追加式写入，每调用产生两行（request + response）。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: '{"n": 1}')
        client.set_io_sink(store.log_llm_io)

        client.complete_json([{"role": "user", "content": "a"}], tier="strong")
        client.complete_json([{"role": "user", "content": "b"}], tier="strong")
        client.complete_json([{"role": "user", "content": "c"}], tier="strong")

        with open(store.llm_request_logs_path, encoding="utf-8") as f:
            lines = [line for line in f if line.strip()]
        # 3 次调用 × 2 行 = 6 行
        assert len(lines) == 6
        # 行 2k 是 request、行 2k+1 是 response
        for i in range(0, len(lines), 2):
            req = json.loads(lines[i])
            resp = json.loads(lines[i + 1])
            assert "messages" in req, f"第 {i} 行应为 request"
            assert "content" in resp, f"第 {i + 1} 行应为 response"
            assert req.get("stage") == resp.get("stage")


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
    long_text = "全" * 100_000
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: long_text)
        client.set_io_sink(store.log_llm_io)

        messages = [
            {"role": "system", "content": long_text},
            {"role": "user", "content": long_text},
        ]
        client.complete(messages, tier="strong", stage="truncate_probe")

        with open(store.llm_request_logs_path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        req, resp = lines
        assert req["messages"] == messages, "request 行 messages 必须全文落盘"
        assert resp["content"] == long_text, "response 行 content 必须全文落盘"


def test_error_pair_written() -> None:
    """调用抛错：仍写两行（request + error 行），保持两行一对。"""

    class RaisingClient(FakeClient):
        def _complete(self, messages, *, tier="strong", json_mode=False,
                       max_tokens=None, stage=None, schema=None) -> str:
            raise RuntimeError("simulated LLM failure")

    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = RaisingClient()
        client.set_io_sink(store.log_llm_io)

        try:
            client.complete([{"role": "user", "content": "x"}])
        except RuntimeError:
            pass

        with open(store.llm_request_logs_path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        assert len(lines) == 2
        req, err = lines
        assert "messages" in req
        assert err["content"] == ""
        assert "error" in err
        assert "simulated LLM failure" in err["error"]


def test_concurrent_pairing() -> None:
    """SRT ThreadPoolExecutor 并发：多线程序列化写单文件，逐对相邻。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        client = FakeClient(handler=lambda m, t, j: '{"ok": true}')
        client.set_io_sink(store.log_llm_io)

        def _call() -> None:
            client.complete_json(
                [{"role": "user", "content": "concurrent"}],
                tier="strong",
                stage="concurrent_probe",
            )

        threads = [threading.Thread(target=_call) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        with open(store.llm_request_logs_path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        # 20 次调用 × 2 行 = 40 行
        assert len(lines) == 40
        # 逐对相邻：偶数行是 request，奇数行是 response
        for i in range(0, len(lines), 2):
            req = lines[i]
            resp = lines[i + 1]
            assert "messages" in req, f"行 {i} 应为 request"
            assert "content" in resp, f"行 {i + 1} 应为 response"
            assert req.get("stage") == resp.get("stage")


# ── P3 跨进程 JSONL 锁 validate-first ─────────────────────────────────────

def _worker_append(path: str, prefix: str, count: int) -> None:
    """子进程工作函数：向指定 JSONL 文件追加 count 行。"""
    with open(path, "a", encoding="utf-8") as f:
        for i in range(count):
            row = {"ts": "2026-09-01T00:00:00", "proc": prefix, "i": i}
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def test_two_process_append_integrity() -> None:
    """P3 validate-first：两进程并发 append 同一 JSONL 文件，验证无撕裂/交错行。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        logs_path = store.llm_request_logs_path
        store.ensure_dirs()
        open(logs_path, "a", encoding="utf-8").close()

        ctx = multiprocessing.get_context("fork")
        procs = [
            ctx.Process(target=_worker_append, args=(logs_path, "A", 50)),
            ctx.Process(target=_worker_append, args=(logs_path, "B", 50)),
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=30)
        for p in procs:
            assert p.exitcode == 0, f"子进程 {p.pid} 异常退出 code={p.exitcode}"

        with open(logs_path, encoding="utf-8") as f:
            lines = [line for line in f if line.strip()]
        assert len(lines) == 100, f"期望 100 行，实际 {len(lines)}"
        for i, line in enumerate(lines):
            try:
                row = json.loads(line)
                assert "proc" in row and "i" in row, f"第 {i} 行缺字段: {line[:80]}"
            except json.JSONDecodeError as e:
                raise AssertionError(f"第 {i} 行 JSON 损坏（撕裂/交错）: {line[:80]}") from e


# ── R5：refine I/O 審計（CLI＋web refine 經 set_io_sink 接現有鏈）─────────────

def _refine_handler(m, t, j) -> str:
    """FakeClient handler：回傳合法 refine JSON（source 與輸入一致、target 非空）。"""
    return (
        '{"source": "大海渡", "target": "大海渡", "reading": "", '
        '"aliases": [], "note": "", "rationale": ""}'
    )


def test_refine_research_io_sink_flag_on() -> None:
    """R5 flag 開：refine research 一次呼叫 → llm_request_logs.jsonl 留 request+response 相鄰成對。"""
    from trans_novel.config import Config
    from trans_novel.glossary.refiner import Refiner

    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        config = Config()
        config.llm.log_llm_io = True
        client = FakeClient(handler=_refine_handler)
        refiner = Refiner(client, config, run_dir=store.run_dir)
        # R5：flag 開時綁定 io-sink（鏡像 pipeline/runtime.py:151-152）
        client.set_io_sink(store.log_llm_io)
        suggestion = refiner.research("大海渡", "source: 大海渡\ntarget: 大海渡")
        assert suggestion is not None
        logs_path = store.llm_request_logs_path
        assert os.path.exists(logs_path), "flag 開時 llm_request_logs.jsonl 應存在"
        with open(logs_path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        # 一次 refine research = 兩行（request + response 相鄰成對）
        assert len(lines) == 2
        req, resp = lines
        assert "messages" in req
        assert "content" in resp
        assert req["stage"] == resp["stage"]


def test_refine_research_io_sink_flag_off() -> None:
    """R5 flag 關（默認）：不綁 sink → llm_request_logs.jsonl 不產生。"""
    from trans_novel.config import Config
    from trans_novel.glossary.refiner import Refiner

    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        config = Config()  # log_llm_io 默認 False
        client = FakeClient(handler=_refine_handler)
        refiner = Refiner(client, config, run_dir=store.run_dir)
        # flag 關 → 不綁定 sink（鏡像 pipeline/runtime.py:151 的 if 分支）
        suggestion = refiner.research("大海渡", "source: 大海渡\ntarget: 大海渡")
        assert suggestion is not None
        assert not os.path.exists(store.llm_request_logs_path), "flag 關時 llm_request_logs.jsonl 不應存在"

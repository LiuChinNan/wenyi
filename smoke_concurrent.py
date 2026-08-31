"""LiteLLM 雙後端並發=2 smoke test。

發 2 個並發請求（vllm-ubuntu + LM Studio-MacM4），觀察分發與延遲。
跑法：API_KEY=sk-local-litellm uv run python smoke_concurrent.py
"""
import threading
import time

from trans_novel.config import Config
from trans_novel.llm.factory import build_client


def main() -> None:
    cfg = Config.load("config.yaml")
    client = build_client(cfg)

    results: dict[int, str] = {}
    errors: dict[int, str] = {}
    latencies: dict[int, float] = {}

    def call(i: int) -> None:
        t0 = time.time()
        try:
            out = client.complete(
                [{"role": "user", "content": "用一句繁體中文自我介紹。"}],
                tier="fast",
                stage="smoke",
            )
            latencies[i] = round(time.time() - t0, 2)
            results[i] = out[:80]
        except Exception as e:  # noqa: BLE001 - smoke test 需捕獲所有異常
            latencies[i] = round(time.time() - t0, 2)
            errors[i] = f"{type(e).__name__}: {str(e)[:120]}"

    threads = [threading.Thread(target=call, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print("=== 並發=2 smoke test 結果 ===")
    for i in range(2):
        if i in results:
            print(f"  請求{i}: OK  延遲={latencies.get(i)}s  內容={results[i]!r}")
        if i in errors:
            print(f"  請求{i}: ERR 延遲={latencies.get(i)}s  {errors[i]}")
    print("=== usage ===")
    print(client.usage_summary())


if __name__ == "__main__":
    main()

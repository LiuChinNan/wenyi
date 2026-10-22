"""LLM 請求位元組級 memoize（2026-10-22 vote-replay-memoize，PRD B 案）。

同一 payload（stage|tier|json_mode|max_tokens|messages 完整序列）二次呼叫
直接回放快取回應（零網路）。快取持久化為 ``state/<book>/llm_replay_cache.json``
（原子寫、載入一次、請求達 flush 週期落盤）。memoize 是重放非丟棄——
不設輸出長度上限（llm-output-preservation.md：除 glossary SSOT 鍵外的
LLM 輸出保護原則照適用）。

失效策略：不做 TTL / 大小上限淘汰——單書快取隨 state 目錄 lifecycle，
重跑同一書即命中的目標情境。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any

# 與 base.Messages 同構別名（本地別名避免 base ↔ replay_cache 循環 import）。
Messages = list[dict[str, str]]


def build_replay_key(
    stage: str | None,
    tier: str,
    json_mode: bool,
    max_tokens: int | None,
    messages: Messages,
) -> str:
    """構建位元組級 memoize key：sha256(stage|tier|json_mode|max_tokens|messages)。

    messages 以 canonical JSON（sort_keys + 緊湊分隔符）序列化，保證同一邏輯
    請求總產生同一 key；任一入參變化（換 provider / tier / 改 prompt / 改
    max_tokens）→ key 變 → 重放失效。
    """
    payload = "|".join(
        [
            str(stage or ""),
            tier,
            "1" if json_mode else "0",
            str(max_tokens),
            json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _write_json_atomic(path: str, data: Any) -> None:
    """經同目錄臨時檔原子寫入（與 runstore.write_json_atomic 同構；
    llm 包不反向依賴 pipeline 層，故本地同構實作）。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_replay_cache(path: str) -> dict:
    """載入 replay 快取；檔案不存在 / 損壞時回空 dict（不中斷管線）。"""
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_replay_cache(path: str, cache: dict) -> None:
    """原子持久化 replay 快取（write_json_atomic 語意）。"""
    _write_json_atomic(path, cache)


class LLMReplayCache:
    """LLM 請求 payload 位元組級 memoize 快取（B 案保險層）。

    - 快取值 = 完整回應文本（位元組級重放，不截斷）。
    - 持久化：``state/<book>/llm_replay_cache.json``（載入一次、請求達
      ``flush_every`` 次 put 後落盤；崩潰損失 = 重放一次的成本，可接受）。
    - 線程安全：LLM 呼叫在 worker 線程（wave 並行）會並發進 ``complete``。
    """

    def __init__(self, cache_path: str, *, flush_every: int = 16, enabled: bool = True):
        """綁定快取檔路徑；``enabled=False`` 時 get/put 直接透傳（測試預設關）。"""
        self._path = cache_path
        self._enabled = enabled
        self._cache: dict[str, str] = {}
        self._lock = threading.Lock()
        self._loaded = False
        self._dirty_puts = 0
        self._flush_every = flush_every

    @property
    def enabled(self) -> bool:
        """快取開關（測試可傳 ``enabled=False`` 關閉）。"""
        return self._enabled

    def _ensure_loaded(self) -> None:
        with self._lock:
            if not self._loaded:
                self._cache = load_replay_cache(self._path)
                self._loaded = True

    def get(self, key: str) -> str | None:
        """取快取回應；未命中回 None（呼叫方走 provider）。"""
        if not self._enabled:
            return None
        self._ensure_loaded()
        with self._lock:
            return self._cache.get(key)

    def put(self, key: str, value: str) -> None:
        """寫入快取；達 ``flush_every`` 次新 key 寫入後自動落盤。"""
        if not self._enabled:
            return
        self._ensure_loaded()
        with self._lock:
            if key not in self._cache:
                self._cache[key] = value
                self._dirty_puts += 1
            if self._dirty_puts >= self._flush_every:
                self._flush_locked()

    def flush(self) -> None:
        """立即落盤（run 收尾或顯式刷寫）。"""
        if not self._enabled:
            return
        self._ensure_loaded()
        with self._lock:
            self._flush_locked()

    def _flush_locked(self) -> None:
        """持有鎖時執行落盤（呼叫方須已持有 ``_lock``）。"""
        if self._dirty_puts == 0:
            return
        save_replay_cache(self._path, self._cache)
        self._dirty_puts = 0

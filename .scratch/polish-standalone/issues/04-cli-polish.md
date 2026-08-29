# 04 — CLI polish 命令

**What to build:** `polish <input> --chapter N [--mode polish|expand|drill]` 命令，鏡像 review 骨架（`_require_input_file → _load_config → _runstore_for → store.exists()`）。`--chapter` 必填、`--mode` 預設 polish。摘要：mode、段數、before/after digest、run 路徑。

**Blocked by:** 03

**Status:** ready-for-agent

- [ ] CLI 測試：三 mode 跑通、摘要輸出、未翻譯章報錯
- [ ] `uv run trans_novel --help` 含 polish
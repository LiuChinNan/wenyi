# 執行計畫

## 順序清單

1. [ ] `trans_novel/llm/base.py`：`complete`/`complete_json` 加 `schema` kwarg（含 docstring 更新）
2. [ ] `trans_novel/llm/providers/_openai_compatible.py`：
   - `supports_json_schema: bool = False` 類屬性
   - `base_request_kwargs(..., schema=None)` 三分支（json_schema / json_object+prompt 注入 / 原樣）
   - `complete` 透傳 schema
3. [ ] `trans_novel/llm/providers/vllm.py`、`openai.py`：`supports_json_schema = True`
4. [ ] `trans_novel/llm/providers/gemini.py`：`complete` 加 schema → `response_schema`
5. [ ] `trans_novel/llm/providers/deepseek.py`、`ollama.py`、`openrouter.py`、`openai_compatible.py`、其餘繼承者：確認簽名兼容（多數只透過共用 helper，不需改）
6. [ ] `trans_novel/llm/providers/fake.py`：接受並記錄 schema
7. [ ] `trans_novel/agents/base.py`：`_ask_json` 加 `schema` 透傳
8. [ ] 測試（`tests/`，遵循既有 provider 測試樣式）：
   - vllm/openai + schema → `json_schema` response_format 斷言
   - deepseek + schema → `json_object` + prompt 含 schema 字串
   - 無 schema → 請求體與主幹行為回歸斷言
   - gemini mock：`response_schema` 映射
   - fake：schema 可被斷言讀取
   - `_ask_json(schema=...)` 透傳
9. [ ] 全量驗證（見下）

## 驗證命令

```bash
uv run ruff check .
uv run pytest tests/ -k llm -x -q
uv run pytest tests/ -x -q          # 最終全量
```

預期：全綠；新增測試 ≥6 條通過。

## 審查閘門

- 實作完成後 dispatch `trellis-check`（full-scope：llm + agents 兩層 spec index Quality Check）。
- 確認「無 schema 時請求體等價」回歸測試存在且通過——這是不破壞現有行為的核心保證。

## 回滾點

- 步驟 1-7 任一步失敗：`git checkout -- trans_novel/llm trans_novel/agents`（保存現狀後），回到步驟 1 重做。
- 測試階段失敗不回滾代碼，先修測試或修實作。

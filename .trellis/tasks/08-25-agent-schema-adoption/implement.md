# 執行計畫

## 順序清單

1. [ ] 新增 `trans_novel/llm/schemas.py`：
   - `string_array_schema(field, n)`、`polisher_schema(n)`（含中文 docstring）
   - `render_prompt(schema) -> str`：產出 `Output must be valid json conforming to this schema: <json>`
2. [ ] `trans_novel/llm/base.py` + `trans_novel/llm/providers/_openai_compatible.py`：
   - 將 schema 文字注入從「僅降級分支」改為**恆注入**（支援分支也附 `render_prompt(schema)` 到 JSON 指令後）；降級分支 warning 保留
3. [ ] `trans_novel/agents/polisher.py:387`：`_rewrite_once` 的 `complete(json_mode=True)` 加 `schema=polisher_schema(n)`
4. [ ] `assemble/translator.py:66`：批次翻譯呼叫加 `schema=string_array_schema("translations", n)`
5. [ ] `pipeline/orchestrator.py:2803`：標題翻譯 `complete_json` 加 `schema=string_array_schema("titles", n)`
6. [ ] `agents/reviewer.py:184`：BackTranslator 加 `schema=string_array_schema("backtranslations", n)`
7. [ ] 移除四處 prompt 手寫 JSON 範例（`prompts.py` 的 translator/polisher/backtranslations 段落 + `orchestrator.py` 標題翻譯內聯 prompt），形狀改由 schema 注入承擔
8. [ ] 測試：
   - fake client 捕獲請求體 ×4 呼叫點（response_format + pinned minItems/maxItems 斷言）
   - 斷言四處 prompt 訊息含 `render_prompt(schema)` 文字、且不再含舊手寫範例字串
   - 確認既有 polisher 恢復矩陣 / translator 重試鏈測試原樣通過
9. [ ] 全量驗證

## 驗證命令

```bash
uv run ruff check trans_novel/llm/schemas.py trans_novel/llm/base.py trans_novel/llm/providers/_openai_compatible.py trans_novel/agents/polisher.py assemble/translator.py pipeline/orchestrator.py agents/reviewer.py tests/
uv run pytest tests/ -k "polish or transl or review or orchestr or llm" -x -q
uv run pytest tests/ -x -q          # 最終全量
```

預期：全綠；新增 ≥4 條 schema 斷言測試通過。

## 審查閘門

- 完成後 dispatch `trellis-check` full-scope（llm + agents + assemble + pipeline 相關 spec Quality Check）。
- 核心保證：既有本地驗證測試零改動零跳過。

## 回滾點

- 任一步失敗：revert 該檔案改動重做；schemas.py 為新檔可直接刪。

Ask @oracle to use 第一性原則、對抗性審查，以及 `geju`, `goudi`, `implement`, `code-review` skill and `.opencode/skills/*` proper skills and global proper skills to do code review and architure review over  local modifies ( Ask @oracle to read `git diff` itself) based on our coding style and focus to current task:
0. do read `./AGENTS.md` and follow ALL RULES
1. My target tech stacks, Do follow their Best Practices.
```markdown
## 語言與工具鏈

- **Python >=3.10**，`requires-python` 由 pyproject.toml 宣告
- **uv** 依賴/虛擬環境管理（`uv sync`、`uv run trans-novel ...`），**hatchling** 建置（版本取自 VCS）
- **ruff** lint（E/W/F/I，line-length 100；E501 豁免中文 prompt 字面量）+ **pytest** + **pre-commit**
- 文件與 docstring 全中文，程式識別符保留英文（`.trellis/spec/backend/index.md` 規範）

## 分層架構（feature-first，agent 模式）

```
cli.py ──> config.py ──> pipeline/orchestrator.py
              │
              ├─ ingest/     格式解析（epub/fb2/txt/html/pdf→MinerU）
              ├─ llm/       LLMClient 抽象（provider 分層 + tenacity 重試）
              ├─ agents/    LLM 業務代理（translator/reviewer/polisher/...）
              ├─ glossary/  術語庫（sqlite3，僅此用 DB）
              ├─ assemble/  回填原格式 + 匯出（epub/txt/html/md/pdf，mono/bilingual）
              └─ postprocess/ 中文全角標點規範化
```

## 關鍵契約（勿違背）

- **持久化**：正文/狀態全 **JSON**（`state/<book>/`，`write_json_atomic` 原子寫，`.run.lock` 跨進程鎖）；**sqlite3 僅用於術語庫**（`glossary.db`）。`manifest.json` 為斷點續跑 SSOT。
- **資料模型**：`Document → Chapter → Segment`，pydantic v2 + `to_dict/from_dict`；Segment 含 `index/source/kind/anchor/resource_href`。
- **LLM 契約**：`LLMClient.complete(messages, tier, json_mode, max_tokens, stage)`；tier 三檔 strong/cheap/fast；多 provider（deepseek/openai/openrouter/gemini/ollama/vllm/openai-compatible/fake）。
- **重試**：僅 408/409/429/5xx + 網路/超時可重試（`Retry-After` 優先）；URL/TLS/協定錯立即失敗；`x-should-retry` 可覆蓋。
- **Agent 契約**：`Agent._ask_json/_ask_text` 失敗回退預設值，不讓單一 LLM 失敗中斷管線。
- **對齊保證**：polish 等長契約、批內翻譯對齊——結構性錯誤 abort 而非靜默寫入未潤色文字。
```
2. Make max effofts to make highend architecture clean, make max efforts
     to refactor architecture to clean. You are AI model, not human, you will
     take most hard work and dirty work to make architecture clean FIRST.
   Then think big and refactor all classes and best public API change and NO 
   new small classes ; 
   But No thin wrapper < 5 lines.
3. Do follow naming rules of `The Art of Readable code` and  using TERMs under 
   CEFR B2 under to nameing files/folders or code of variables/functions/classes 
   or writing comments / specs.  All special domain terms and well-known abbr 
   are exception.
4. Follow early check early exit to deduce indent and Following
   single-source-of-truth pattern to all.
5. No create new fallback, stickly to one spec / one format ; do REFACTOR
   to make code clean;
6. Your review is too low end ; the refactor is right direction but too low end;
  But AS a AI Coding Model, you should easy find the abstract meanings between frameworks.
  And 這是 ai model 拉的屎，亂編 field name.
  想一個 high level abstract framework
Think review/ refactor more high end ; like  workflow , like extract new public comman functions if partial likely is allowed
7. Act as senior architure enginer to review and reject found items if 
  cost/design not balance or too edge but focus on architure clean and high 
  level abstract clean
8. Act as cyber security enginer to review data flow is safe
9. 我不准你寫 basic CRUD raw sql 。你一切 db 操作都需要用 `php.utils_db` 完成
   validation basic CRUD RAW SQL queries，你必須在  `php.utils_db` 中新增對應的 unit
   test 與對應已有的 framework 來生成。不准自己生成。

The Claude code commented above

# 技術設計：Agent 接入固定長度 Schema

## 邊界與資料流

```
trans_novel/llm/schemas.py（新，純函數）
  ├─ string_array_schema(field: str, n: int) -> dict      # {"translations":[...]} / titles / backtranslations
  └─ polisher_schema(n: int) -> dict                      # {"polished":[{"i":int,"text":str}]}
        │
        ├─ agents/polisher.py:387     complete(json_mode=True, schema=polisher_schema(n))
        ├─ assemble/translator.py:66  schema=string_array_schema("translations", n)
        ├─ pipeline/orchestrator.py:2803  complete_json(schema=string_array_schema("titles", n))
        └─ agents/reviewer.py:184     schema=string_array_schema("backtranslations", n)
```

## Schema 形狀（極簡白名單）

```python
def string_array_schema(field: str, n: int) -> dict:
    return {
        "type": "object",
        "properties": {
            field: {
                "type": "array",
                "items": {"type": "string"},
                "minItems": n,
                "maxItems": n,
            }
        },
        "required": [field],
    }

def polisher_schema(n: int) -> dict:
    item = {
        "type": "object",
        "properties": {"i": {"type": "integer"}, "text": {"type": "string"}},
        "required": ["i", "text"],
    }
    return {
        "type": "object",
        "properties": {"polished": {"type": "array", "items": item,
                                    "minItems": n, "maxItems": n}},
        "required": ["polished"],
    }
```

- 只用 type/properties/required/items/minItems/maxItems——全部在 xgrammar 支援清單（`json_schema_converter.cc` 實證），零雷區關鍵字。
- **不加 `additionalProperties:false`**：非必要收緊；OpenAI 非 strict 下無文法效果、徒增降級路徑 prompt 噪音。
- polisher 的 `i` 恰為 {0..n-1} 無法用 JSON Schema 表達（值域枚舉需 enum×n，膨脹且 xgrammar 對大 enum 不友好）——索引正確性仍由本地驗證把關（R3），schema 只釘死陣列長度。

## 單一來源機制（R4/R5）

目標：加欄位只改 `schemas.py` 一個 dict，prompt 文字自動同步。

1. `trans_novel/llm/schemas.py` 新增 `render_prompt(schema: dict) -> str`：
   產出 `Output must be valid json conforming to this schema: <結構 + 各欄位 description>`。
   `description` 為 JSON Schema 標準註解關鍵字（xgrammar/vLLM/Gemini 編譯文法時**忽略**，不會 400，也不影響生成）；
   由 `render_prompt` 主動抽取並附到 prompt 文字，使「欄位語意」也走單一來源。
2. `complete(schema=...)` 路徑（base.py 抽象 + `_openai_compatible.base_request_kwargs`）：
   **無論 provider 是否支援 json_schema，都將 `render_prompt(schema)` 附到 JSON 指令後**（現行只在不支援降級分支注入；改為恆注入）。
   - 支援分支：仍發 `response_format=json_schema`（文法強制）+ prompt 也含結構文字（雙保險）。
   - 降級分支：維持 `json_object` + `render_prompt(schema)` + warning（與現行一致，只是文字來源統一為 `render_prompt`）。
3. 四個呼叫點的 prompt（prompts.py / orchestrator 內聯）**移除手寫 JSON 範例**（如 `{"polished":[{"i":0,"text":"..."}]}`、`{"translations":[...]}`），形狀完全由 schema 注入承擔。

> 陣列長度 `n` 為執行期值，仍由呼叫點以 `schema=..._schema(n=len(batch))` 帶入——這是單一行為、非兩處同步負擔。

## 各呼叫點改動

| 呼叫點 | 改動 | 注意 |
|---|---|---|
| `polisher.py:_rewrite_once` | `complete(..., json_mode=True, schema=polisher_schema(n))`；**移除 prompt 手寫範例** | n=當批段數；糾偏重投輪次沿用同一 schema |
| `assemble/translator.py:_call_batch` | `_ask_json`/`complete_json` 加 `schema=string_array_schema("translations", n)`；**移除 prompt 手寫範例** | n=len(batch) |
| `orchestrator.py` 標題翻譯 | `complete_json(..., schema=string_array_schema("titles", n))`；**移除 prompt 手寫範例** | n=len(標題批次) |
| `reviewer.py BackTranslator.backtranslate` | `_ask_json(..., schema=string_array_schema("backtranslations", n))`；**移除 prompt 手寫範例** | n=len(sources)；default=[] 回退語義不變 |

## 取捨

| 決策 | 理由 | 放棄的替代 |
|---|---|---|
| schema 為 SSOT，prompt 由 `render_prompt` 派生 | 加欄位只改一處，零漂移 | prompt 與 schema 各自維護（靠 review 防漂移） |
| `complete` 恆注入 schema 文字 | 支援 provider 也看到結構，雙保險；降級路徑文字來源統一 | 僅降級注入（現狀） |
| 只釘陣列長度，不約束索引值域 | enum×n 膨脹 + 本地驗證已完備 | `"enum":[0..n-1]` |
| 不加 additionalProperties:false | 非 strict 下無效 + 降級噪音 | 白名單對齊（留給 analyzer 後續任務） |
| schemas.py 純函數集中定義 | 四處共用 + 易測試；不引入類層級 | 每 agent 內聯字面量 |
| 本期只做 4 個固定長度點 | 同質高、收益直接（等長失敗類）；其餘形狀異質需逐個評估 | 一次接入全部 20 點 |

## 兼容性與回滾

- 降級 provider（deepseek 等）：schema 變成 prompt 注入的緊湊 JSON——與既有 prompt 形狀描述一致，無行為風險。
- Gemini：response_schema 接受同形 dict（minItems/maxItems 文檔列為支援；強制執行未確認 → 本地驗證兜底）。
- 回滾 = revert 呼叫點四處 + 刪 schemas.py；無持久化影響。

## 完整範例（polisher，最貼近 32-vs-30 痛點）

以 `agents/polisher.py:_rewrite_once`（現狀 `complete(json_mode=True)`，n=當批段數）為例，展示 before/after。

### Before（現狀：prompt 手寫範例 + 無 schema）

`prompts.py:338`（system 末句）：
```
仅输出 JSON：{"polished":[{"i":0,"text":"第0段"},{"i":1,"text":"第1段"},...]}，其中 i 为 0 至段数-1 的整数、text 为非空白字符串；索引必须恰为 0..n-1 一一对应，禁止增加、减少、合併或重排任何一段。
```
`prompts.py:353`（user 末句）：
```
输出 JSON：{"polished":[{"i":0,"text":"…"},…]}，索引必须恰为 0..$n-1 一一对应（共 $n 段），禁止增加、减少、合併或重排任何一段。
```
呼叫點 `polisher.py:387`：`complete(..., json_mode=True)` —— 只靠 `response_format={"type":"json_object"}`，**無長度約束**；32 段偶發回 30 項 → `polished_mismatch` → 整批糾偏重投。

### Schema 定義（`trans_novel/llm/schemas.py`）

```python
def polisher_schema(n: int) -> dict:
    item = {
        "type": "object",
        "description": "单段润色结果",
        "properties": {
            "i": {"type": "integer",
                  "description": "0-based 段索引，必须恰为 0..n-1，禁止跳号/重复"},
            "text": {"type": "string",
                     "description": "非空白润色译文，须与输入段一一对应"},
        },
        "required": ["i", "text"],
    }
    return {
        "type": "object",
        "properties": {
            "polished": {"type": "array", "items": item,
                         "minItems": n, "maxItems": n,
                         "description": f"长度必须恰为 {n}，禁止增加/减少/合併/重排"},
        },
        "required": ["polished"],
    }

def render_prompt(schema: dict) -> str:
    # 結構（compact）+ 各欄位 description 一併吐出，作為單一來源
    compact = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    return f"Output must be valid json conforming to this schema: {compact}"
```

對 n=3 產出（結構緊湊，description 隨 schema 一併序列化，因 `json.dumps` 含 `description` 鍵）：
```json
{"type":"object","properties":{"polished":{"type":"array","items":{"type":"object","description":"单段润色结果","properties":{"i":{"type":"integer","description":"0-based 段索引，必须恰为 0..n-1，禁止跳号/重复"},"text":{"type":"string","description":"非空白润色译文，须与输入段一一对应"}},"required":["i","text"]},"minItems":3,"maxItems":3,"description":"长度必须恰为 3，禁止增加/减少/合併/重排"}},"required":["polished"]}
```

> 註：`description` 在 prompt 文字中出現即可引導模型語意；xgrammar 編譯時忽略它（不影響文法、不 400）。結構約束（array 長度、型別）仍由文法強制。

### After（單一來源：prompt 刪手寫範例，形狀由 schema 注入）

`prompts.py:338` 末句改為（不再寫死 JSON 範例，結構語意改由下方注入文字承擔）：
```
仅输出 JSON，索引必须恰为 0..n-1 一一对应，禁止增加、减少、合併或重排任何一段。
```
`prompts.py:353` 末句同理移除 `{"polished":[...]}` 字面。

呼叫點 `polisher.py:387`：
```python
text = self.client.complete(
    [{"role":"system","content":system},{"role":"user","content":user}],
    tier="strong", json_mode=True, stage=type(self).__name__,
    schema=polisher_schema(n),
)
```

`complete(schema=...)` 恆注入：在 system / 末條 user 訊息附加 `render_prompt(polisher_schema(3))` 文字。發往 vllm/openai 的請求體：
```json
{
  "model": "...", "messages": [...],
  "response_format": {
    "type": "json_schema",
    "json_schema": {"name": "Polisher", "schema": {"type":"object","properties":{"polished":{"type":"array","items":{"type":"object","properties":{"i":{"type":"integer"},"text":{"type":"string"}},"required":["i","text"]},"minItems":3,"maxItems":3}},"required":["polished"]}}
  }
}
```
xgrammar 編譯 `minItems==maxItems==3` 為 `Repeat(2,2)` → **文法級強制恰好 3 項**；32 段呼叫即強制 32 項，結構性消除 mismatch 類。

### 不變項（關鍵）

- 索引值域 `{0..n-1}` 仍由 `polisher.py:405+` 的本地驗證把關（schema 無法表達枚舉值域，也不該用 `enum`），本次不改。
- `n` 由呼叫點 `polisher_schema(n)` 帶入（執行期值，單一行為）。
- 加欄位（如未來 polished 項多一個 `note`）：只改 `polisher_schema` 一處 → 請求體 json_schema 與 prompt 注入文字**同時**更新；`prompts.py` 不需再動。
- **JSON 鍵/結構非凍結**：schema 是活來源，`description` 與欄位可隨業務演進增減；本地驗證（polisher 索引契約）仍為最終防線，與 schema 互補而非綁死。



- pinned 長度下模型若「寫不完」可能填充垃圾以滿足文法 → 本地驗證（空白/重複/型別）照樣攔截，最壞情況回到現狀失敗路徑，不會靜默放行。[INFERRED]

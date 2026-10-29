# PRD: 章節 state key 正規化（canonical 對齊＋路人級排除）

## Why（實測，`state/全裸…` 32 章）

新 `meta["source_state"]` 契約本身合規（0 條超 400、全 dict、未述 34/76），但 **key 品質失控**：

- **別名未歸一（12 種寫法）**：女主角 `菜実／菜實／豐葦菜實／豊葦菜実／菜実ちゃん`；
  男主角 `駿馬／秋津駿馬／駿馬くん`。
- **描述型 key**（未識別角色）：`主角／日本人女性／無名女遊客／金髮女子／茶髪／黒縁眼鏡`。
- **一次性路人入 state**：`大嬸／清掃員大叔／清掃員大嬸／攤販大叔／擦鞋小孩／宅配員／
  女高中生群`（bible 收它們是為了譯名裁決，不等於 state 要記）。

下游代價：editor-notes 逐角色注入、任何以角色為鍵的消費端都拿到分裂的名字。

## What

寫入 `meta["source_state"]` **之前**做 deterministic 正規化（零 LLM、零新依賴）：

1. **別名 → canonical**：以 `analysis["characters"]` 的 `source→target` 建索引，
   正規化比對（`analyzer._norm_name` 簡繁/大小寫不敏感）＋包含關係
   （`菜実` ⊂ `豐葦菜実`、`駿馬` ⊂ `秋津駿馬`）→ 收斂到 canonical target。
2. **只收主要角色**：該 canonical 角色在 `meta["chapter_analysis"]` 中出現 **≥3 章**
   才保留（一次性登場者自動排除）。
3. **描述型 key 丟棄**：正規化後對不上任何 canonical 的 key（`主角`/`金髮女子`/
   `黒縁眼鏡`…）直接丟。
4. **可觀測**：每次寫入發 `source_state_keys_normalized` 事件
   （`kept`/`renamed`/`dropped_bystander`/`dropped_unknown` 計數）。
5. **安全回退**：`analysis` 缺失或 canonical 索引為空時**原樣保留**（不得因缺資料清空）。

## 不做

- 不改 `state` 的生成契約（prompt 側已定案：per-character 400、路人不用、未述規則）。
- 不改 `source_digest`、不改 editor-notes prompt、不動 `analysis.characters` 本身
  （那是任務 B `10-29-character-ssot-audit` 的範圍）。
- 不回填既有 state（只管新產出，對齊既有「只管新產出」慣例）。

## Acceptance（可觀測）

1. 確定性單測：別名收斂（菜實/豐葦菜實/菜実ちゃん→菜実；駿馬/駿馬くん→秋津駿馬）、
   ≥3 章規則（大嬸 1 章→丟；瞳美 2 章→丟；主角 31 章→留）、描述型 key 丟、analysis 缺失→原樣保留、
   空 state→不動、事件計數正確。
2. 全量 `uv run pytest -q` 綠＋`ruff` 綠。
3. 實書重跑一章（ch12 或任一含 state 的章）後：`source_state` keys 全部命中
   `analysis.characters` 的 canonical target，且無一次性角色；事件有對應計數。
4. spec 同步：`prompts-conventions.md` §28 digest 條補「state key 正規化」；`index.md` 掛行。

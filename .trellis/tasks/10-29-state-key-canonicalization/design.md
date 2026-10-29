# Design: state key 正規化

## 邊界

新增 `trans_novel/agents/character_norm.py`（純函式、零 IO、零 LLM）；寫入點兩處呼叫：
`pipeline/understanding.py`（主路徑＋digest-only 路徑）與 `pipeline/preparation.py`
（legacy digest-only 路徑）。不改 `analysis`、不改 prompt。

## 契約

```python
def build_canonical_index(analysis: dict) -> dict[str, str]:
    """alias → canonical target。來源：analysis["characters"] 的 source/target。"""

def canonicalize(name: str, index: dict[str, str]) -> str | None:
    """正規化比對（_norm_name）→ 完全相等 → 包含關係（短者 ⊂ 長者）→ None。"""

def chapter_presence(chapters: Iterable[dict]) -> Counter[str]:
    """canonical target → 出現章數（讀 meta["chapter_analysis"]["characters"]）。"""

def normalize_state_keys(
    state: dict[str, str],
    index: dict[str, str],
    presence: Counter[str],
    *,
    min_chapters: int = 3,  # 實測：主角 31/20 章，其餘角色 ≤2 章
) -> tuple[dict[str, str], dict[str, int]]:
    """回傳 (正規化後 state, 統計)。統計鍵：kept/renamed/dropped_bystander/dropped_unknown。"""
```

規則（依序）：
1. `index` 為空 → 原樣回傳、統計全 0（安全回退）。
2. 每個 key：`canonicalize` 命中 → 目標名；未命中 → `dropped_unknown`。
3. 命中後：`presence[canonical] < min_chapters`(3) → `dropped_bystander`。
4. 同名 key 衝突（兩個別名收斂到同一 canonical）→ 合併，較長者優先（資訊量大），
   統計記 `renamed`。

## 取捨

| 取捨 | 選擇 | 理由 |
|---|---|---|
| 用 `analysis` 還是逐章 evidence 當 canonical SSOT | `analysis` | 逐章 evidence 本身有 `我`/`豐葦菜実` 污染（任務 B 修）；用污染源做正規化會把錯釘死 |
| 路人判定用名單還是章數 | 章數 ≥3 | 名單會腐化；實測主角 31/20 章、其餘角色 ≤2 章，門檻 3 切得乾淨 |
| 丟掉還是保留未識別 key | 丟 | 契約「路人不用」；保留會讓描述型 key 長期污染下游 |
| 是否回填既有 state | 否 | 對齊「只管新產出」慣例；回填需重跑 digest，成本高且無收益 |

## 回滾

單一新模組＋兩個呼叫點；回滾＝revert。無持久化 schema 變更（只改寫入值）。

## 風險

- `analysis` 的 canonical 若本身錯（`ひとりの女性→菜実`）→ 正規化會把泛稱併進女主角。
  護欄：任務 B 修 SSOT；本任務只在 `canonicalize` 對「描述型 key」回 None，
  且統計事件可看出異常併入量。
- 章數門檻 2 可能誤刪「只出場一章但重要」的角色（如最終章才登場的關鍵人物）。
  護欄：事件記 `dropped_bystander` 名單，人工可查；必要時調門檻。

# Design: fix-nlp partial token 錨定（oracle 審查後修訂 v2）

> v1 經 oracle 審查（ses_ff5f2e072ffewfSrPGkAyLCyA7）→ 需修改。核心：partial metadata 同時服務「字串渲染」與「HanLP token-level dict_tags」語意不相容，v2 拆分兩通道。

## 問題邊界

エピローグ標題段 HanLP tok 錯切（缺 `】` token、`ルート` 切碎）→ `join(tok) != source` → `segment_surface_spans` 保真守則擋下 → fix-nlp 錨定失敗、apply-nlp 渲染不出來。

**不改**：sidecar 寫入路徑（寫入者僅 HanLP runner）、corrections 通道（`_build_entry`/`_from_matches`）、HanLP runner、dict_tags 注入機制本身。

**只改**：surface 定位/渲染的**消費端**——`refine.segment_surface_spans`、`refine.collect_surface_variants`、`refine.locate_surface_occurrence`、`ledger._validate_manual_ner_item`（surface_offset 欄位）、`cli._fix_nlp_ner`（寫入端）、`cli._apply_nlp_impl`（渲染端）。

## 資料流（v2 修正）

```
fix-nlp --to surface --tag label
  → segment_surface_spans(tok, source, surface)   # 放寬保真 + 座標保守契約
  → collect_surface_variants(chapters, sidecars, surface)  # 型態 key = (tokens, surface_offset)
  → manual dict entry {tokens, tags, surface, label, occurrences, surface_offset?}
      ├─ apply-nlp（render-only 通道）：依 source + occurrence 渲染精確 surface
      └─ prepare-nlp --apply（HanLP 通道）：僅完整 token 實體（無 surface_offset）參與
```

## 核心設計

### 1. partial 表示：單一 `surface_offset`（oracle P1）

**取代 v1 的 `{begin, end}`**——end 可由 `surface_offset + len(surface)` 推導，少一個欄位、無雙重座標語意。

- span 層：`{"offset", "start_tok", "end_tok", "window", "surface_offset"}`
  - `surface_offset` = surface 在 `"".join(window)` 內的起始字元偏移（0 = 從窗口首 token 開頭）
  - 對 join==source 既有案例：surface_offset = surface 在窗口 join 的位置（型態 1 `羽根/田` → 0；型態 3 `……羽根田` → 2）
- manual dict entry：新增可選 `surface_offset`（int ≥ 0）
  - **無 surface_offset = 既有行為**（向後相容，既有 57+7 條目不變）
  - 有 surface_offset = render-only entry

### 2. 保真守則放寬 + 座標保守契約（oracle P1）

`segment_surface_spans` 現有：`if not surface or "".join(tok) != source: return []`

v2 改為：
```python
if not surface:
    return []
# 對每個 source.find(surface) 出現：
#   1. 用 join 的 token offsets 映射 surface 的 char 位置 → start_tok/end_tok（minimal covering）
#   2. 座標保守契約：source[:surface_end] == joined[:surface_end] 才接受
#      （surface 前方 source/join 必須逐字元相等；缺的是 surface 後方的 `】` 才可接受）
#   3. 契約不成立 → 跳過該出現（不靜默錯標）
```

**座標保守契約理由**（oracle 最小構造 `source="XfooY"` / `tok=["foo","Y"]`）：source 中 surface 在 offset 1、join 中在 offset 0，混用會錯位。契約要求「surface 結尾前 source/join 相等」——覆蓋本案例（缺的是 surface 後方 `】`），前方缺字/插字/替換則安全跳過。不引入全域 sequence alignment（YAGNI，無此類真實語料）。

### 3. 型態分組 key：`(tokens, surface_offset)`（oracle P1）

`collect_surface_variants` key 改為 `(tuple(window), surface_offset)`——同 token 序列但不同 surface_offset → 不同型態。

**entry identity 統一**：collect 分組、CLI dedupe/conflict（`cli.py:1255-1285` 的 `by_key`）、manual entry 必須共用同一 key。CLI 寫入端 `by_key = {(tuple(item["tokens"]), item.get("surface_offset", 0)): item}`——避免 partial 型態在 collect 分開、寫檔又被合併的失真。

### 4. 驗證器（ledger._validate_manual_ner_item）

`surface_offset` 可選；存在時：
- 須為 int（**Python bool 拒絕**，沿用 occurrence 驗證排除 bool 的慣例）
- `0 <= surface_offset`
- `"".join(tokens)[surface_offset : surface_offset + len(surface)] == surface`（**唯一規則**，取代 v1 的 `begin + end <= len` 數學條件——v1 反例 `tokens=["abcd"], surface="bc", {begin:3,end:1}` 可通過錯誤條件但切片倒置）
- 與 `surface`/`label`/`occurrences` 同組完整性檢查沿用（A2 fields 全有或全無）

### 5. locate_surface_occurrence（渲染端，oracle P2）

簽名加 `surface_offset: int | None = None`：

**完整 token entry（無 surface_offset）**：維持既有行為——tokens-form guard + join 保真 + `source[abs_off:...] == surface` 最終驗證。

**partial/render-only entry（有 surface_offset）**：**不依賴 sidecar tokenization**（oracle P2：retokenization 後窗口不匹配即跳過，即使 HanLP NER 已正確）：
1. 直接對 `source` 找第 `occurrence` 次 surface 出現（`source.find` 序）
2. `abs_off` = 該次出現位置
3. 驗證 `source[abs_off:abs_off+len(surface)] == surface`（最終防線，保留）

### 6. bmeso_tags_for_surface

width 依窗口 token 數（partial 不影響 BMESO 結構）——**不改**。

### 7. dict_tags 通道（oracle P0）

**partial entry（有 surface_offset）不進入 HanLP dict_tags**：
- `ledger.resolve_ner_dict_state` / `ner_dict_tags_for_hanlp` 過濾掉帶 surface_offset 的條目（render-only）
- 理由：dict_tags key 是完整 token 序列，注入後 HanLP 標的是整段錯切 token（如 `　与野莉々子ルー`），非精確 surface `与野莉々子`——語意損失
- `prepare-nlp --apply` 的 affected 判定（grep surface over orig text）不受影響（surface 仍 grep 命中）

## 風險與防護（oracle 審查後）

| 級別 | 風險 | 防護 |
|---|---|---|
| P0 | partial 實體被 HanLP 標成完整錯切 token | partial entry 過濾，不進 dict_tags |
| P1 | collect 分型後 CLI 再按 tokens 合併 | entry identity 統一 `(tokens, surface_offset)` |
| P1 | join/source mismatch 前置時最後驗證只跳過 | 座標保守契約（surface 前方相等才接受） |
| P1 | begin/end schema 接受無效範圍 | 單一 surface_offset + slice 驗證 |
| P2 | retokenization 後 apply-nlp 不渲染 | partial entry 渲染端直接對 source 找 occurrence |
| P3 | 型態爆炸 | `(tokens, surface_offset)` 已是最小必要粒度；無真實語料證據不加維度 |

## 測試策略（oracle 建議）

1. **精確 fixture**：エピローグ標題 tok/source；斷言 window、surface_offset=1、渲染只包 `与野莉々子`
2. **前方 mismatch fixture**：`source="XfooY"` / `tok=["foo","Y"]` → 安全回 []，不產生可渲染 entry
3. **同窗口雙 occurrence**：單 token 含兩次 surface；驗證 variants、entry identity、occurrence 各自保留 offset
4. **schema**：缺 offset、bool offset、負值、越界、slice 不等於 surface 均拒絕；舊 JSON 無 offset 正常載入
5. **CLI 端到端**：fix-nlp → apply-nlp，驗證 source 不變、source_annotated 精確
6. **partial 不進 dict_tags**：測試 partial entry 被 resolve_ner_dict_state 過濾
7. 既有 `test_nlp_surface.py:116-120` mismatch-empty 測試改為「可對齊 mismatch 成功、不可對齊 mismatch 安全跳過」兩類

## 驗收映射

| AC | 驗證 |
|---|---|
| segment_surface_spans エピローグ標題回傳 span | 單元測試（新 fixture） |
| fix-nlp 錨定成功 | `uv run trans-novel fix-nlp ... --idx 1/7/2 --to 与野莉々子 --tag PERSON:FEMALE` |
| 柊木静音 同理 | 同上 `--idx 1/6/2 --to 柊木静音` |
| apply-nlp 渲染 | `uv run trans-novel apply-nlp <book>` + 檢查 source_annotated |
| 既有測試不回歸 | `uv run pytest tests/test_nlp_surface.py tests/test_nlp_ner_dict_tags.py tests/test_cli.py tests/test_corrections.py tests/test_nlp.py -q` |

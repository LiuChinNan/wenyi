# Design: LLM 中文產出字形純化

## 1. 實測依據（本任務的決策基礎）

語料掃描（`state/全裸が合法…` 全 21 章）：註記 92/177＝51%、章梗概 7/32＝21%、
書級 analysis 1/1、定稿譯文 11/3036＝0.4% 含簡體字形。

zhconv（**已是既有依賴**，`pyproject.toml: zhconv>=1.4`；`analyzer._norm_name` 已在用）
實測（`uv run python`，zh-tw）：

| 輸入 | 輸出 | 判讀 |
|---|---|---|
| `そのままのあたしでいる`／`魔法遣い`／`射精〘で〙る` | 不變 | 假名內容安全 |
| `発射`／`経験`／`実験`／`範囲`／`機能` | 不變 | 日文 shinjitai **不在** s2t 表 → 安全 |
| `会うために会った` | `會うために會った` | **危險**：`会`（日文）→`會` |
| `売却`／`台風`／`番号`／`小麦` | `売卻`／`臺風`／`番號`／`小麥` | **危險**：日文漢字被當簡體轉 |
| `她已經在节奏中段` | `…節奏中段` | 目標效果 ✓ |
| `心里`→`心裡`、`干部`→`幹部`、`彻底`→`徹底`、`里`→`裡` | 片語字典正確處理歧義字 ✓ |

→ 結論：zhconv 可用，**但必須保護日文片段**；歧義字交給 zhconv（比人工白名單準）。

## 2. 模組邊界

新增 `trans_novel/postprocess/glyph.py`（純函式、零 LLM、確定性、冪等）：

```python
def purify_zh_glyphs(text: str, *, target: str) -> str: ...
```

- **語言閘**：`langprofile.is_tw_target(target)` 為假 → 原字串直回（zh_CN/英文目標不受影響）。
- **日文保護區**：以「含假名的 CJK 連續段」為保護單元（假名 `\u3041-\u309F\u30A1-\u30FF`
  ＋相鄰漢字/々/ー 向前向後擴充）。保護區**逐字不動**。
  實測依據：只保護假名句會漏掉 `会うために会った` 的兩個 `会`；擴充成連續段後整段安全。
- **其餘片段**：`zhconv.convert(chunk, "zh-tw")`。
- **冪等**：保護區判定不依賴字形（假名不會被轉），非保護區已是繁體 → 二次呼叫逐字相同
  （對齊 §25 補引號的冪等契約先例）。
- **不丟資料**：1:1 字形映射，長度不變、不截斷（守 llm-output-preservation）。

## 3. 掛點（寫回點明確呼叫，不在 RunStore 收口）

`RunStore` 不持 config/target_lang（實測），且持久層改寫語義內容違反既有分層
（標點規範化同樣在 pipeline 層）→ 每個寫回點明確呼叫，便於審查與後續撤除。

| # | 位置 | 欄位 | 備註 |
|---|---|---|---|
| 1 | `pipeline/translation.py:833` | `segment.target` | 標點規範化**之後**（順序固定） |
| 2 | `pipeline/translation.py:985` | `s.target`（review 修復套用） | 同上 |
| 3 | `pipeline/translation.py:1560` | `segment.target` | |
| 4 | `pipeline/polish.py:129` | `segment.target` | |
| 5 | `pipeline/review_apply.py:1284` | `segments[pos].target` | `row["suggested"]` |
| 6 | `agents/editor_notes.py` `generate_batch` | `EditorNote.text` | **只轉 text**；`quote` 是源文逐字（三閘靠它命中），不動 |
| 7 | `agents/analyzer.py` | `digest`（兩處取出點）、`analysis` 字串值 | analysis 跳過源語鍵 `source`/`reading`；含假名值由保護區處理 |

## 4. 相容性與風險

- **既有資料不動**（主上定案「只管新產出」）：掛點只影響新寫入；既有污染等全書重跑。
- **byte-identical 測試**：fake provider 輸出若含簡體，狀態檔會出現字形差異 →
  屬**預期行為變更**，須與機械變更拆開說明；實跑書的 11/3036 譯文段 likewise。
- **誤轉殘餘風險**：非保護區內、無假名相鄰的日文漢詞（例：引文「会社」無假名）
  仍可能被轉。緩解：保護區覆蓋實測全部污染案例；驗收以全書掃描為準，
  殘留列入報告（不假装 0）。
- **不做**：不做第二次 LLM 呼叫、不做一次性資料修復、不改 prompt 語言契約文案。

## 5. 驗證策略

- 單測（純函式）：污染轉對、假名/日文連續段保護（`会うために会った`、`そのままの…`）、
  歧義字（`心里→心裡`、`里→裡`）、冪等、非繁體目標 no-op、純日文/英文/數字 no-op。
- 掛點單測：註記 text 純化而 quote 逐字不變；digest 純化；target 寫回純化。
- 實書：ch12 `--clear --yes` 重跑 → 該章註記污染 0（本任務掃描標準）。
- 全量 pytest＋ruff；渲染端零改動（既有註記渲染測試全綠）。

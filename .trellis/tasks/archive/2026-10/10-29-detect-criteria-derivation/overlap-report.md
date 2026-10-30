# coach × director 重疊量測報告

- 任務：`10-29-detect-criteria-derivation`（R3／R4）
- 日期：2026-10-30
- 方法：讀 `state/*/chapters/ch*.json` 既有註記，**零 LLM**；同段雙發率＝同一 segment 同時有
  `r18_coach` 與 `r18_director_supplement` 的比例；內容重疊＝兩條 `text` 去空白後的
  4-gram Jaccard（同段內所有 coach×director 配對）。

## 樣本

| 指標 | 數值 |
|---|---|
| 有註記的 segment 總數 | 152 |
| 含 `r18_coach` | 107 |
| 含 `r18_director_supplement` | 13 |
| **兩者同段（雙發）** | **10** |

- **同段雙發率**：director 段中有 **10/13 = 76.9%** 與 coach 同段；
  coach 段中只有 10/107 = 9.3% 有 director。→ director 幾乎只在 coach 也成立的段出現。
- kind 分布：`r18_literary` 80、`r18_coach` 107、`r18_supplement` 27、
  `r18_director_supplement` 13、`lang_teaching` 9。

## 內容重疊（4-gram Jaccard）

| 指標 | 數值 |
|---|---|
| 配對數 | 10 |
| 中位數 | **0.0038** |
| 最小 / 平均 / 最大 | 0.000 / 0.005 / 0.013 |

→ 即使同段雙發，兩條註記的文字幾乎不重複（最高 1.3%）。

## 判讀

1. **正交判準有效**：同段雙發卻幾乎零文字重疊，說明 coach（第二人稱指令）與
   director（第三人稱機制拆解）確實是兩個不同鏡頭，不是同一段話寫兩遍。
2. **director 召回偏低**：13/152 = 8.6%。低召回本身不等於無價值（它的證據門檻本來就
   要求「手法×身體強度階梯對位」），但需注意「是否只是 coach 的子集」。
   從內容重疊 0.4% 看，至少不是文字層的重複。

## 建議：**keep（不合併）**

- 不合併：合併會把「給男讀者的下一步指令」與「第三人稱機制拆解」壓成一個口吻，
  失去正交設計的兩眼視角；量測也顯示沒有重複成本。
- 若日後仍要動 director，建議走 **prove** 而非 merge：抽樣 10 段人工判定
  「director 是否提供 coach 沒有的資訊」，有增量才保留、無增量再談降級。
- 本次不動任何 preset 職責（R4：合併屬產品決策，量測報告由主上裁）。

## 重現指令

```bash
uv run python - <<'PY'
import json, glob, collections, re, statistics, os
rows=[]
for b in (d for d in glob.glob("state/*") if os.path.isdir(d)):
    for fp in glob.glob(b+"/chapters/ch*.json"):
        d=json.load(open(fp))
        for s in d.get("segments") or []:
            byk={}
            for n in (s.get("meta") or {}).get("editor_notes") or []:
                byk.setdefault(n.get("kind"), []).append(n.get("text") or "")
            if byk: rows.append(byk)
coach=[r for r in rows if "r18_coach" in r]
both=[r for r in coach if "r18_director_supplement" in r]
grams=lambda t:{t[i:i+4] for i in range(max(0,len(re.sub(r"\s+","",t))-3))}
js=[len(grams(c)&grams(d))/len(grams(c)|grams(d))
    for r in both for c in r["r18_coach"] for d in r["r18_director_supplement"]]
print(len(rows), len(coach), len(both), statistics.median(js))
PY
```

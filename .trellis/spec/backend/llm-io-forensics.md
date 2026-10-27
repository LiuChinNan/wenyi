# LLM I/O 法證：逐階段定位「誰改掉了輸出」

> 2026-10-28（`10-28-seg55-quote-loss-rootcause`）：把「某階段把 LLM 產出改壞了」從猜測變成
> 可重現實證。方法免 LLM、免重跑，只用書目錄裡已有的 `merged/llm_pairs_*.jsonl`。
> 全部數字皆為實測輸出（命令見 §4），非推演。

## 1. 證據源與欄位契約

`state/<book>/merged/llm_pairs_*.jsonl`（`llm_request_logs.jsonl` 同形狀）每行一筆呼叫：

```json
{"request": {"json_mode": true, "max_tokens": null, "messages": [
   {"role": "system", "content": "..."},
   {"role": "user",   "content": "【待译日文段落】（共 55 段，编号 0 至 54）\n[0] ...\n[1] ..."}],
  "stage": "Translator", "tier": "strong", "ts": "2026-09-02T06:04:07+08:00"},
 "response": {"translations": ["…", "…"]}}
```

- **`request.stage` 就是階段標籤**（譯/潤/抽/析直接分流），別再靠 prompt 文案猜階段。
- 實測本書 stage 分布（`Counter` 真實輸出）：`GlossaryExtractor` 314、`Translator` 155、
  `Analyzer` 94、`Synopsizer` 16、`AnnotationAligner` 15、`title_translate` 1、**`Polisher` 0**。
- 該書 `chapters/*.json` 的 `polished=True` 段數也是 **0** → 两条獨立證據互相印證
  「潤色遍從未參與」。**只看其中一条會誤判**（旗標可能滯後、日誌可能滾動）。

## 2. 批次對位法（還原逐段原始回應）

translate 的請求是**整批**、回應是 `translations` 陣列，落盤是**逐段**。對位方式：

```python
srcs = re.findall(r"\[(\d+)\] ([^\n]+)", user)      # 請求裡的編號源文
trs = json.loads(response)["translations"]           # 回應譯文
assert len(srcs) == len(trs)                         # 等長才准對位
for (_, source), target in zip(srcs, trs):
    raw_map.setdefault(source, target)               # 源文字面作鍵
```

- 實測：本書 155 批**全部等長**，成功對位 6335 條 `source → 原始譯文`。
- **等長閘不可省**：不等長代表 prompt 排版或回應結構漂移，硬對位會產生錯位證據
  （本次第一版因 `request` 是 dict 而非 messages list，對位 0 批 → 全數誤判為「無回應可對位」）。
- 對位鍵用**源文全文字面**，不用 index：段可能被後續重譯，index 相同不代表同一輪。

## 3. 判讀順序與兩個陷阱

判「某段引號/標點在哪个階段丟失」固定按此順序：

1. `raw_map[source]` 有沒有該字形 → 沒有 = **翻譯端不合規**（下游無罪）。
2. raw 有、`chapters/*.json` 的 `target` 沒有 → 才是下游（postprocess / polish / review-apply）。

### 陷阱 A：判「有無引號」必須測全集合

```python
_QUOTE_GLYPHS = "「」『』“”‘’\"'"     # 與 postprocess/punct.py 同源
```

只測左引號（`「`／`“`）會把 `」`-only、`‘’`、`『』` 誤分類成「零引號」。
實測代價：同一腳本第一輪 A 桶（raw 有引號）= **7 段**，改用全集合後 = **17 段**，
其中 13 段實為舊 postprocess 的 `『』→‘’`／`」→”` 字形轉換，根本不是丟失。

### 陷阱 B：日誌可能比落盤 target 舊

段被重譯過時，`llm_pairs` 裡那條是**較舊一輪**的輸出。判據：raw 與 target **句子不同**
（措辭/句讀明顯異）→ 屬另一輪輸出，**不可當同一鏈證據**。
實測：4 段「raw 有引號、target 沒有」經逐段比對皆為不同句 → 歸因後續重譯覆蓋，
缺當時重譯日誌，標 `[INFERRED]` 不下定論。

## 4. 實測基準（可重現命令）

對象：`state/…_All`（正式語料）與 `state/…_All.good_v13`（含 `merged/`）。

```bash
# 語料層統計：源文含「 / 譯文含「 / 譯文含“ / 譯文零引號
python3 - <<'PY'
import json, glob
tot = corner = curly = none = 0
for p in sorted(glob.glob("chapters/*.json")):
    for s in json.loads(open(p, encoding="utf-8").read()).get("segments") or []:
        src, tgt = s.get("source") or "", s.get("target") or ""
        if "「" in src and tgt.strip():
            tot += 1
            corner += "「" in tgt; curly += "“" in tgt
            none += not any(c in tgt for c in "「」『』“”‘’\"'")
print(tot, corner, curly, none)
PY
```

實測輸出：`3015 0 2761 254`（源文含「 3015 段；譯文含「 **0**；含 “ 2761；零引號 **254**；
章內「 與 “ 混用 0 章）。`polished=True` 段數 0。

對位差分（§2 + §3）：漏失 312 段 → **295 段（94.5%）Translator 原始回應即無引號**、
17 段 raw 有引號（13 為字形轉換、4 見陷阱 B）。

## 5. 這套方法推翻的結論（防止重複踩）

| 曾被當前提的說法 | 實測結果 |
|---|---|
| 「seg55 起一大片對話段掉引號，之前都有」 | 全書譯文 **0** 段含 「，無 seg55 邊界；「seg55 還有引號」只存在於 `*.v6_bad` 舊快照 |
| 「seg55 是对话段」 | 其源文 `スーツもネクタイも…` 為敘述，本就不該有引號 |
| 「polisher / review-fix 洗掉了引號」 | `Polisher` 呼叫 0 次、無 `reviews/`、`applies/` 目錄 → 該路徑未參與 |
| 「語料不足以定位階段」 | **可定位**：`merged/llm_pairs` 等長對位即足 |

## 6. Common Mistakes

- **Don't**：用 `polished` 旗標或「某目錄不存在」單一證據斷定階段無罪 → 交叉驗證 stage 計數。
- **Don't**：以 `chapters/*.json` 現況推測 prompt 現況 → 規則改過（如 10-27 「」正典化）後，
  舊語料是舊規則的產物，比對前先确认語料快照對應的規則版本。
- **Don't**：把法證腳本寫成會寫 `state/` 的工具 → 本節所有腳本唯讀；改寫語料是另案、需批准。
- **Do**：ad-hoc 載入 `Config` 時用 `Config.load("config.yaml")` + `model_copy`，
  勿用 `Config()` 預設值（見 `orchestrator-architecture.md` §3 踩坑）。

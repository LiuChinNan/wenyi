# Research: quote-span + 有序 2-item conjunction（inline）

- **Query**: 使用者五點（quote-span per-segment、per-book Apriori-like、有序 list vs set、輕小說 hint 傳統、next-segment 開頭亦可能有 hint）。本輪 inline 實證，不派子代理。
- **Scope**: mixed；只讀 state confirmed `source` + 現行 matcher/API 作對照；不讀 `target`、`source_annotated`、analysis profile、gender、LLM、HanLP 作 cue/binding。`analysis.json` 僅供現行 API chapter roster（validation universe），探針內 cue feature/binding 只用 confirmed span。
- **Date**: 2026-09-25
- **Status**: RESEARCH ONLY；無 production/tests/spec/state/event 修改；新檔名避開 tre-1 可能寫入目標。

> 使用者原話（verbatim，含拼寫）：
> 1. detect dialog characters between 『』 or 「」 only per segements
> 2. Find a generic algorithm to build per-book classifier from manaully reviewed segement, like Apriori
> 3. Apriori is set-based; but Japanese language detect should be list, ie, a-b-c, a-c-b, b-c-a, c-b-a maybe different? I don't know, I don't known japanese.
>    You know, you desgign.
> 4. There are some hit leave for Japanese people to guess who is speaker already, it's Japanese light noval trandition.  This is the target of Apriori.
> 5. The next segement's begining sanatnce may has hit also

## Findings

### 1. Quote-span 授權邊界（per-segment）

- [COMPUTED·HIGH] 同一快照 whole confirmed `791`；`is_direct_quote` 整段直引 `771`；本探針 quote-span（NFKC 後至少一個「」/『』span，且沿用 nested『』不授權）`771`。三數一致不是證明新邏輯正確，只是說明現行整段授權集在本快照恰等於 span 非空集。
- [KNOWN·HIGH] 非授權 `20` 例含三形：純『』段（如 `ch2:22/24/27` 総理大臣演說、`ch2:65` 車掌さん `『秦嘉山〜、秦嘉山〜』`）、混合敘述（如 `ch2:135` 柊木「あたしのことも…」外有敘述、`ch11:21` 梅屋敷 `俺が…ノックすると、中から「はぁい」と…`）、外層「」內嵌『』轉述（如 `ch2:141`、`ch2:145`、`ch4:350`）。`is_direct_quote`（`voice_classifier.py:142-154`）把後者整段排除；本探針保留此外層排除，內層『げっ』不歸屬外層標籤說話人。
- [INFERRED·MED] 多組「」「」同段在本快照授權樣本中未見獨立成例；span 化後以 `(span_index, offset)` 保留多組順序，設計上同一標籤下多組視為同一說話人的連續發話 habit，不拆成多票。
- 對抗：quote-span 化本身不創造新 cue；它只把敘述噪聲擋掉、把位置語義（opening/inner/ending）綁到 span 上。A 的覆蓋增益仍需新抽取或可見性修復，不是 span 化自動給的。

### 2. 有序 2-item（list）vs 無序 set

- [COMPUTED·HIGH] 探針 `span_hits` 回傳 `(cue, span_index, offset)`；`ordered_pairs` 按位置排序後取有序對，`(a,b)` 與 `(b,a)` 為不同 key（fixture 以 `self_アタシ`/`end_だぜX` 正反構造斷言通過）。
- [COMPUTED·HIGH] 同一 quote-span、同句共現、span 不重疊（本輪候選無重疊設計；沿用前輪 longer/shorter 去重原則）下，全域先驗唯一再 experimental `min-2`：mined `18`、valid `10`、colliding `0`。`0` 碰撞是本輪窄候選集（15 positive + 2 control）的結果，不是「有序 conjunction 無碰撞」的一般結論。
- [COMPUTED·HIGH] 有效有序對例（各附 distinct confirmed span anchors）：
  - `opening_ん → end_だろう` → 羽根田あやめ，`ch2:202/ch2:208`（opening 與 quote-end 獨立位置）。
  - `opening_はあ → final_っ` → 波多江秀一，5 anchors（`ch2:268,275,311; ch3:367,540`）；`final_っ` 單例強碰撞，有序後才值得研究。
  - `opening_えへへ → self_あたし` → 柊木静音，`ch3:225/ch6:260`。
  - `self_あたし → end_だよ` → 柊木静音，4 anchors；`self_アタシ → end_だろ` → 与野莉々子，5 anchors；`self_俺 → end_だろ/かな` → 波多江秀一，各 2 anchors。
- [INFERRED·MED] 日語設計立場：opening（話輪起始反應）+ ending（句末語氣）在 span 兩端天然有序；`あたし…だよ` 與 `だよ…あたし` 在本探針計為不同 key，但後者在本快照授權集無觀測，不賦予語義優劣。順序敏感先作為 key 區分 + 位置角色（opening/inner/ending）實現，不先驗斷言哪種語序對應哪種人物。
- 對抗：有序 key 使規則表變大（18 mined）；若無 `min-2` + 全域唯一 + strict overlay，會退化為稀有共現蒐藏。本輪 strict overlay 只晉升 `15`、abstain `0`，數字是 suggestion-state 遷移，不是正確率。

### 3. 輕小說 hint 傳統的範圍界定

- [INFERRED·MED] 目標鎖定為「同一 quote-span 內、可供母語讀者推斷的 surface habit」：開頭反應（ん…/えへへ/はあ）、精確自稱字形（あたし/アタシ/俺）、句末語氣組合（だろう/だよ/よね/だな/かな/だろ/ねえ）、句末 cut-off（っ/ッ）。address（くん等）仍視 hearer-oriented，不轉 speaker。
- 非目標：作者意圖考據、角色性別刻板綁定、跨書遷移、文學評價。`control_hira/kata_yoon`（きゃ/キャ）為 deliberate control，不進 matcher；fixture 斷言 `きゃく`/`キャベツ` 精確歸屬通過。

### 4. Next-segment 開頭（第 5 點）

- [KNOWN·HIGH] next-segment 列 PROVE-FIRST 擴張，不進首個 proof。理由：後段開頭可能是敘述者聲音、他者反應或場景承接，與本段 quote-span 授權不同源；在未量測前不預設其指向本段說話人。非對話後段裸名量測見文末追補。
- 後續探針形狀（未執行）：窗口僅同一章 `segment.index+1` 開頭（去引號後前 N 字或首個 span 起始），標記 `next_seg` 位置；僅當本段無 decisive 衝突且有序 pair 唯一時作 supporting，不覆寫 decisive；衝突一律 abstain；另報誤傷（把他者反應算成本段說話人）的量級。閾值全為 experimental，不作批准契約。

### 5. 端到端數字（同一快照，不稱準確率）

- baseline（現行 API，21 章）：`suggested=402 / ambiguous=384 / weak=29 / none=1429`（2,244 candidates）。
- 本探針 strict overlay（有序 valid pair + 與既有 decisive 一致才晉升，只動非 suggested）：`promoted=15 / abstained=0`。
- [COMPUTED·HIGH] promoted 例前 8 全為波多江秀一（如 `ch4:327` `「はあ、はあ、はあ、ああ……っ」` prior none；`ch11:307` `「俺も、梅屋敷の体、触りたいよ。……いいかな」` prior ambiguous）。單一 speaker 集中是警訊：可能反映 `opening_はあ/final_っ/self_俺` 在本快照的分布偏態或候選集偏小，不作「波多江覆蓋已解決」結論；需在 design 設 per-speaker 增益/誤傷對帳，禁止用總數掩蓋。
- 前輪 `japanese-orthographic-cues.md` 的 broad CUT 與 `75/36` pair 數字維持 LEGACY；本輪不刪除，只標定有效範圍。

## Keep / Cut / Prove-first

| 項目 | 裁定 |
|---|---|
| 本段同一 quote-span、NFKC space、保留平/片/大小假名原字形 | KEEP |
| 有序 2-item（opening/inner/ending 位置角色 + 方向 key），全域先驗唯一再實驗性 min-2，chapter roster 只作輸出過濾 | PROVE-FIRST（首個 proof 形狀） |
| 小 `っ/ッ`、小母音、ordinary yoon、延長/波線作獨立 identity | CUT（沿用前輪；僅作 control/conditional component） |
| Apriori 全集/高階 itemset、頻繁 n-gram 堆疊、統計 confidence 排序 | CUT / DEFER |
| next-segment 開頭 hint | PROVE-FIRST（第二擴張；先定義窗口與 abstain，不進首 proof） |
| 自動寫入、`analysis.json`/target/HanLP/gender 綁定、跨書遷移、長 benchmark | CUT（使用者否決延續） |

**可觀測 success**：同一指紋下 `none/ambiguous/weak → suggested` 有錨點增益，且 per-speaker 誤傷（既有 suggested 丟失/ speaker 翻轉）不與增益同量級；每條新增建議列出兩個同 span 有序 anchors。**stop**：若只剩 single-anchor、出現全域碰撞、或增益集中於單一多數 speaker 而他者全無，停該家族，不擴為 n-gram/統計模型。

## Reproducibility

```bash
uv run python .trellis/tasks/09-25-apriori-coverage/research/probe_quote_span_ordered_inline.py
uv run ruff check .trellis/tasks/09-25-apriori-coverage/research/probe_quote_span_ordered_inline.py
```

最後 stdout：`FIXTURES=PASS WHOLE=791 DIRECT=771 SPAN=771`；`BASELINE={'suggested': 402, 'ambiguous': 384, 'weak': 29, 'none': 1429}`；`PAIRS_MINED=18 VALID_MIN2=10 COLLIDING=0`；`PROMOTED=15 ABSTAINED=0`；`ELAPSED_S=5.953 STATE_UNTOUCHED=True`；ruff `All checks passed!`。

- 耗時含 21 次現行 API baseline + mining + overlay；fingerprint 在計時前、JSON 在計時後；不是單 GET runtime 承諾。
- 無未確認候選 gold；一切 `→suggested` 皆 evidence-state 遷移，不稱 accuracy/confidence。
- tre-1 與本探針檔名不同；本檔僅寫 `quote-span-ordered-inline-output.json`。

### 追補：非對話 next-segment 開頭（2026-09-25 使用者第五點第二次細化）

> 5. The next segement's begining sanatnce may has hit also if it's not dialoug without 『』 or 「」.

- [COMPUTED·HIGH] 同快照 1842 非 suggested 基線：後段非對話 `825`、後段為對話 `1017`；非對話後段前 30 字（NFKC）含章 roster 名僅 `4`：`ch4:178→179`、`ch4:181→182`、`ch4:195→196`（皆 `外国人トリオ`，prior none）、`ch12:81→82`（`司書さん`，prior ambiguous）。4 例所指皆為旁觀第三者，非本段說話人。
- [INFERRED·MED] 裸名匹配作為跨段 hint：增益≈0、誤傷方向明確（旁觀者）。有價值的後續形狀是「人名 + 發話動詞」框架（如 `ch2:135` `しばらくして柊木さんは、「あたしのことも…」と…言った`），需另起有界探針（僅同章 `+1` 非對話段開頭、標 `next_seg`、衝突 abstain），不進首 proof。
- 測量命令：見本輪 bash（`RunStore` + `_roster_for_chapter` + `build_speaker_suggestions` 基線，前 30 字 roster 名匹配）；只讀，無 state 寫入。

### Related Specs

- `.trellis/spec/backend/speech-web.md` — read-only suggestion / chapter roster contract。
- `.trellis/spec/guides/high-entropy-review-guide.md:29-37` — 原話、否決軌跡與實錘保留。

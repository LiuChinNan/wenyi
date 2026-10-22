# 實證：GlossaryExtractor aliases 污染（2026-10-22T19:00 run，新 log 樣本）

## 契約現況（代碼座標）

- `agents/prompts.py:1006` `GLOSSARY_EXTRACTOR_SYSTEM`：`aliases 用于记录同一 source 的其它原文写法/拼写/简称，不用于替代 source→target 的独立映射`——**契約已存在但僅一句軟話**。
- `agents/prompts.py:1040` JSON schema 行 aliases 說明同上（授權語義一致）。
- target 側有硬規＋dirty 拒收反例（:1026-1028）；**aliases 側沒有對等的硬規/反例/輸出前自檢**——契約不對稱，正是違規面。
- 共享邊界政策 `prompts.py:112`「aliases 是原文 surface evidence，不是固定中文譯文」注入 `$glossary_target_boundary_policy`，但 extractor 仍違——單句原則無執法細節。
- 落庫側 `glossary/extractor.py:217-230` 僅 type 校驗（list[str]），無語義閘。

## 違規樣本（19:00:23 extractor 回應，13 條全樣）

|污染類|樣本|違反點|
|---|---|---|
|A. target 詞族入 aliases|`樱乳 aliases=[美乳,酥胸]`；`隐私处 aliases=[私处]`；`樱乳 note...與「美乳」「酥胸」等乳房稱謂家族保持一致`|譯文詞不是原文寫法；R1 批級 alias-grep 會拿譯文詞去掃簡體源文 → 跨段誤配注入|
|B. 另一條 term 的 source 入 aliases|`琴箱 aliases=[小提琴,童小熙,小熙]`；`樱乳/韶颜稚齿/风风火火 aliases=[童小熙,小熙]`；`白裙女神 aliases=[童小熙,小熙,白裙,女神]`|canonical 交叉引用≠別名；把人物 term 灌進每條描述詞 → 「小熙」等高頻短詞的 matching 由該 aliases 放大|
|C. 病因推理|note 裡「全書須與既有對照表『女神』（梓柔）區分」等家系統一訴求全被塞進 aliases/note|aliases 被當成 consistency 訴求解決器——那是 merge/glossary-review 的職責，不屬 extractor|

量化（本樣本）：13 條提案中 **10 條帶至少一個污染 alias**；僅 `坡度池[水上乐园]`、`玩乐池子[池子]`、`荷叶底(泳裤…)` 屬可疑合法（水上乐园/池子可為原文寫法）。

## 對 R1（batch-grep-prefix）的影響

R1 用 alias grep 簡中源文本 → 污染 aliases（譯文詞如酥胸/美乳、高頻人物詞如小熙）大幅放大誤配面：同 batch 出現「酥胸」字樣源文即把「樱乳」拉進 prefix，錨錯語義。這是 R1 交付後第一個實測到的下游放大器。

## 主上定案

- 要修：extractor prompt 約束 aliases 僅收原文（簡體）surface 變體（本任務）。
- 不做：舊庫 aliases 清洗遷移（user 2026-10-22 拒）。

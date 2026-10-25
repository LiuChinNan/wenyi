# Skill 與現有語言指南：逐 pair 對照與裁決（2026-10-24）

狀態：planning research；不改產品程式。目的：回答「vendor skill 要 merge 還是 replace 進 prompt」。

## 0. 先定義兩個不同層

| 層 | 現況位置 | 性質 | 大小 | 誰有權威 |
|---|---|---|---|---|
| 語言指南（guide） | `agents/langprofile.py:42-68` `translate_guidance` / `term_guidance`；`prompts.py` 的 `PUNCT_RULE`、`PRAGMATIC_FAITHFULNESS`、`HONORIFIC_PROSODY_POLICY`、`$target_rules` | 任務內短指令、可直接執行 | 數百至數千字 | 本專案 |
| 規範參考庫（reference） | vendor 9 份文件 | 語言事實、案例、查證資源 | 99,394 chars（全 9 份） | vendor（唯讀） |

`translate_guidance` 只有 `ja` / `en` / 其他（`langprofile.py:44-59`）；`zh` 沒有專屬指南，只有通用一句「忠實傳達原意，符合中文小說表達習慣」。`term_guidance` 同理（`:62-68`）。

## 1. 現有 guide 的實際內容

### ja -> zh_TW（`langprofile.py:44-51`）
- 敬稱：`honorific_rule` 依 config（keep_style/normalize/drop）。
- 第一人稱、角色語域、代詞。
- 擬聲擬態詞自然化。
- 日文漢字詞不等於中文詞，沿用 glossary。
另加：`HONORIFIC_PROSODY_POLICY`（`prompts.py:64+`）、`PRAGMATIC_FAITHFULNESS`（`:40-60`）、`$target_rules`（`glossary/store.py:128-138` 的 ja 規則，經 `prompts.py:1400-1421` 生成）。**注意：`prompts.py:118-120` 的註解與 `prompts-conventions.md:18-20` 說 `ja_pragmatic` 是死碼，但現行 `render()` 在 `prompts.py:1434` 對 `src=="ja"` 注入 `JA_PRAGMATIC`；實際 code 是活的，spec 註解過時。** 動 vendor 日文內容前必須先承認這個漂移，不可用舊註解推論。

### en -> zh_TW（`langprofile.py:52-58`）
- 英文無敬稱體系，Mr./Ms./Sir 按中文習慣。
- 代詞他/她/它依上下文。
- 時態、關係子句、長句重組；被動轉主動，避免翻譯腔。
- 專有名詞音譯/意譯，沿用 glossary。
`$target_rules` 對 `en->zh_TW` 無資料，`_target_rules_text` 落到「本語言對暫無額外禁用規則」fallback（`prompts.py:1410-1411`）。

### zh -> zh_TW（`langprofile.py:59`）
- 只有一句通用 fallback。沒有繁簡轉換、兩岸用語、台灣標點或專名政策。
- `$target_rules` 同樣落到 fallback。
- 這是三個 pair 裡唯一的**真正空白**，不是「已有指南要不要合併」的問題。

## 2. Vendor skill 對應內容

| vendor 文件 | 行數 | 與語言指南的關係 |
|---|---:|---|
| `references/english.md` | 372 | 英文源語言特性、EN→ZH 挑戰、正式度、標點、慣用語、區域變體。**不是** zh_TW 輸出指南。 |
| `references/japanese.md` | 515 | 敬語五級、性別語、標點、慣用語、JA→ZH 挑戰。與本地 ja guide 重疊，但本地有 role/pragmatics 契約。 |
| `references/chinese-traditional.md` | 535 | 繁中結構、台港差異、ZH→EN/JA、正式度、標點、成語、繁簡差異。**不是**簡體→台灣繁體的轉換指南；標點章節與本地 `PUNCT_RULE` 衝突（`:317` 用半形逗號、`:389` 允許半形問號）。 |
| `references/vocabulary.md` | 96 | 台灣 vs 中國用語速查表；應進 regional DB，不是 guide。 |
| `references/linguipedia-cross-strait.md` | 104 | 47 筆兩岸對照；DB 種子。 |
| `translation-challenges.md` | 603 | 成語、文化、雙關、正式度、歧義案例；與本地 `PRAGMATIC_FAITHFULNESS` §7-8 的「保留不確定性」衝突（vendor 建議取最常見解釋，`:520-525`）。 |
| `references/terminology-workflow.md` | 185 | 查詞/建檔/人工覆核操作，不是語言指南。 |
| `tools-resources.md` | 537 | 辭典/語料庫資源清單，不是語言指南。 |
| `SKILL.md` | 170 | 入口、台灣用語優先、四步流程；`SKILL.md:99` 與本地「忠實原文」規則需要裁決。 |

## 3. 為什麼不能把 vendor 全文 merge 進 `$lang_guidance`

1. **權威衝突**：vendor 標點/歧義規則與本地 `PUNCT_RULE`、`PRAGMATIC_FAITHFULNESS` 相反；放進同一 system 會自相矛盾。
2. **體積**：全 9 份 99,394 chars；guide 層應該只有幾百至數千字。全量屬於 stage reference，不是 guide。
3. **任務契約缺失**：vendor 不知道等長 JSON、glossary 錨點、角色語用鎖、R-18 文體、prefix cache；replace 會丟掉這些。
4. **泛用知識重複**：LLM 已知一般英文/日文語法；本地 guide 的價值是專案特有規則，不是語言教科書。
5. **維護邊界**：vendor 更新不應直接改寫本地 prompt 契約；本地契約也不應被 vendor 版本綁定。

## 4. 裁決：merge 還是 replace

> **2026-10-25 override（pivot 假設）**：`ja→zh_TW` 以 `ja→zh→zh_TW` 為工作假設，`ja`／`en` guide 已加入「中文中介→台灣用語」pivot 規則；這不是 vendor 全文 merge，而是高熵規則 merge。`zh->zh_TW` 仍 replace 通用 fallback。共同 target 契約 `TARGET_ZH_TW_RULE` 只對 zh_TW target 注入。

- `ja -> zh_TW`：**保留本地 guide**；vendor `japanese.md` 只作 stage reference。若日後有實測失誤（例如敬語階層、性別語），再抽取具體條目進本地 guide；不整份 merge。
- `en -> zh_TW`：**保留本地 guide**；vendor `english.md` 只作 stage reference。理由同上；沒有觀察到 en→zh_TW 的具體失誤前，不把英語語法教科書塞進 system。
- `zh -> zh_TW`：**replace** 掉通用 fallback，新增本地 zh→zh_TW guide（繁簡轉換、台灣用語、專名不漂移、標點依本地、歧義依上下文）。vendor 文件是素材，不是直接貼上。
- 全體：**reference 層 merge（stage-scoped），guide 層只 replace 空白。**

## 5. 建議的本地 zh guide（草案）

1. 來源為簡體中文：先還原語義，再輸出台灣繁體；不得只做字形轉換。
2. 中國大陸用語改成台灣慣用語；不確定時保留原意，不硬套詞表。
3. 人名、地名、專有名詞與 glossary 既有譯名不得漂移。
4. 標點、引號、格式依本任務既有全形規範，不以來源標點為準。
5. 兩岸同詞不同義依上下文判斷，不套第一義（例：行程）。
6. 不為「更台灣」而增譯、改寫或加入原文沒有的語氣。

## 6. 尚未解決的架構缺口（不在本次直接修）

- `$target_rules` 只對 `ja` 有資料；`en/zh` 落到「無額外規則」fallback，但實際上 target 仍是 zh_TW（不得含假名、簡體、大陸用語）。這是 target invariant 以 pair 為鍵的設計問題，應另案評估改成 target-keyed。
- `GlossaryStore(store.glossary_path)` 在 `translation.py:251` 使用預設 `ja->zh-TW`，不隨 source 改變；非 ja 來源的 target 驗證仍套 ja 規則，與 `$target_rules` 的 pair 口徑不一致。
- `ja_pragmatic` 的 code／spec 漂移：spec 稱死位，`prompts.py:1434` 實際注入 `JA_PRAGMATIC`；任何日文 guide 改動前先修正文件或確認哪邊是權威。

## 7. 本次落地（2026-10-24）

- `langprofile.translate_guidance("zh")` 已新增 6 條短而硬 guide；`ja`／`en` 維持 byte 不變。
- 測試：`tests/test_newfeatures.py::TestLanguageProfile` 3 passed；`ruff` 通過。
- 未改 prompt 模板；`$lang_guidance` 仍只存在 translator／review_fixer，reviewer/polisher 的覆蓋缺口留待 regional rows 或另案。
- 未注入 vendor 全文；`references/*.md` 仍只作 stage reference。

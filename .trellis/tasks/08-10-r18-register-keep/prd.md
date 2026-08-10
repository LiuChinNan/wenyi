# R-18 語域守恆修復（肉文直白度保護）

## Goal

讓 R-18 肉文翻譯/潤色的直白語域可被機制保護：身體部位、性器官、性行為用詞不得被 model 軟化為委婉/文藝化措辭（肉棒→勃挺/堅挺的長度、乳峰→乳房、肉具被省略），且不因保護而退回舊的「加筆擴寫」模式。

## Background（證據摘要）

- **ch2.json 現況**（那些年）：147/230 段無 target；有 target 的 83 段中位長度比 1.39x、最高 2.8x。
- **時間線實驗**（關鍵）：prompts.py 於 01:06:06 修改（恢復純潤飾 reference prompt）；01:25:46 的 translate batch 用新 prompt 跑出**更軟化**結果（肉棒→勃挺、肉具→「堅挺的長度」、肉棒整段消失）；01:06 前的 batch（舊 prompt 含 R-18 豐富度清單）反而輸出「挺立的性器」「龜頭」「陰唇」較直白。
- **結論**：純潤飾 reference prompt（不增删信息）無語域守恆條款 → model 自由軟化；舊 prompt 的 R-18 清單能保直白但造成 1.4–2.8x 加筆擴寫。兩者都錯。
- **已驗證的正確機制**（全裸書）：glossary.db 有 402 條含 R-18 解剖術語（クリトリス→阴蒂、チ×ポ→阴茎、おっぱい→双乳、乳首→乳头）；review 管線 65 條 issue 中 56 條 terminology，把 model 軟化的「那话儿/下面/乳房」拉回「阴茎/双乳」→ 生成層軟化沒關係，glossary + review 會糾正。
- **那些年缺什麼**：glossary.db 僅 36 條非人物術語，無任何 R-18 身體詞（只有 馬眼→尿道口、遗精→夢遺）；無 reviews/ 目錄（review 從未跑過）。
- **extractor 陷阱**：GLOSSARY_EXTRACTOR 以「本批實際譯文」快照為 target（orchestrator.py:1473-1481、extractor.py:201-245）→ 直接跑 extractor 會把已軟化的「勃挺」凍成術語，越凍越糟。
- **pipeline 結構**：無 prepare→translate 之間的 hook 點；ALL_STEPS = translate/review/qa/report/assemble 固定（orchestrator.py:2872），config 只有 pipeline.* 布林開關。

## Requirements

1. R-18 術語必須進 glossary.db（作為固定譯法 SSOT），讓 translate/polish/review 三層共同遵循。
2. review 管線必須對 R-18 術語生效：model 軟化（那话儿/下面/乳房）→ review 依 glossary 拉回固定譯法。
3. POLISHER_SYSTEM（純潤飾）補語域守恆：不因「不增删信息」而放任語域軟化；也不退回「加筆擴寫」。
4. 保護機制不硬編碼書種：以風格指南 + 原文語域為錨（條件式），非全域「直白貼肉」。

## 技術決策（brainstorm 已收斂）

- **D1（方法，2026-08-10 修訂）= `prepare --nlp` 開關**：不再新增獨立 `prepare-glossary` 命令。`prepare` 加 `--nlp` flag，解析後用 HanLP 本地跑 tok+pos+ner，輸出 `state/{title}/nlp/ch{N}.nlp.json`（與 chapters/ 並存，Q3=A）。translate 期間既有 `GLOSSARY_EXTRACTOR` prompt 附加 `$nlp_annotations` 段（聚合清單），讓 extractor 看到源文名詞/實體，不受譯文軟化影響（Q2=A：`--nlp` 不直接寫 glossary.db，target 仍由譯文決定，不動 extractor 快照語義）。
- **D2（HanLP spike 兩輪實測，2026-08-10）**：
  - 第一輪：TF backend 模型（MSRA_NER_ALBERT_BASE_ZH、CTB9_POS_ALBERT_BASE）本機（macOS arm64, py3.12）**不可用**——TF 2.15 無 mac arm64 wheel；TF 2.21 keras 3 移除 `AbstractRNNCell`；`hanlp[full]` 依賴衝突。
  - 第二輪（doc-zh 提示後）：多任務模型 `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`（114MB）**純 torch ✅ 本機可跑**，tok+pos+ner 一包。實測抽 `小熙/PERSON`、`onethree/WWW`、`今天/DATE`。
  - **關鍵限制（兩輪皆驗證）**：NER 只抽 PER/LOC/ORG/DATE 等命名實體，**抽不到 R-18 身體詞**（「屁股」樣本 NER 結果為空）→ R-18 詞必須靠 seed + POS 名詞過濾。
  - native API 官方要求 Python 3.6–3.10（本機 3.12 仍可跑 torch 模型，但屬非官方支援範圍）。
  - 附帶發現：HanLP 支援 trie 自定義詞典（強制/合併/校正 3 規則），可鎖 seed 詞進分詞。
- **D2b（模型三方案 spike，2026-08-10）**：
  - **transformers 版本坑**：base env 原 transformers 5.12.0 **移除 `encode_plus`**，zh 元件組（FINE_ELECTRA_SMALL_ZH/CTB9_POS/MSRA_NER）與 zh MTL 皆 AttributeError；**downgrade 至 4.54.1 後全部恢復**。ja MTL（NPCMJ）在 5.12.0 下反而正常（不同 tokenizer 路徑）。
  - **ja 模型**：唯一官方 ja MTL = `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`（398MB，tok+pos+ner+dep+con+srl 一包，CC BY-NC-SA 非商用）。**無 ja 獨立元件模型**（tok/pos/ner 表皆無 ja 專用）。
  - **ja spike 實測**（全裸書 ch2 seg 10/41/52/59）：POS 名詞過濾**完美**（おっぱい/N、クリトリス/N、チ×ポ/NPR、外陰部/N、膣内/N 全命中）；NER 對身體詞**誤標**（チ×ポ→PERSON、クリトリス未進 NER）→ ja NER 不可當 R-18 源，僅人名可用（ＯＬ→PERSON ✅）。
  - **zh spike 實測**（那些年 ch2 seg 16/18/19/22）：zh MTL 命中肉棒/NN、肉具/NN；NER 人名可用。
  - **XLMR 多語 spike**（`UD_ONTONOTES_TOK_POS_LEM_FEA_NER_SRL_DEP_SDP_CON_XLMR_BASE`，1.1GB，load 166s）：一包覆蓋 ja+zh，**消除語言切換邏輯**；POS 兩語皆可用（ja 偶漏如 seg10 おっぱい、zh 偶誤切如「肉棒在」）；zh NER ✅（苏/PERSON）、ja NER ❌ 全空（zero-shot 官方明示僅 EN/ZH/AR 覆蓋）。
  - **效能**：模型 load 4–166s（快取後）、每段解析 0.0–0.1s、MPS GPU ✅（torch 2.6.0）。
  - **決策（2026-08-10 拍板）**：**B 方案——雙語各一模型**。zh → `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`（114MB）；ja → `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`（398MB）。依 source_lang 切換，不採 XLMR 多語（load 166s 過慢 + ja NER 全空）。R-18 核心抽取與模型無關（seed+regex，D4）；HanLP 只服務人名/實體增強 + POS 名詞輔助過濾。
- **D3（授權）**：HanLP Code = Apache-2.0（商用 OK）；**中文模型 = 僅供研究與教學使用**（doc-zh 明示）→ 商用排除 HanLP；jieba = MIT 無風險。
- **D4（抽取策略）**：
  - 人名/實體（可選增強）：HanLP MTL（本機跑，限非商用）或 jieba+既有 LLM extractor。
  - **R-18 身體詞（核心）**：seed 詞表 + regex 比對 + 詞頻門檻，與分詞模型無關。zh 源文直接比對；ja 源文含變體正規化（片假/平假/チ×ポ 遮蔽）。
- **D5（glossary-refine 命令，2026-08-10 定案）= 既有 LLM client 深度研究**：新增 `glossary refine` 子命令——指定既有 term（--source），用現有 LLM client（DeepSeek/Gemini，零新依賴）多輪推理（source 語言語義 → 候選譯法 → note/aliases 建議）回寫 glossary.db。**不接 web search API**（repo 零外部研究能力，A 方案先落地；web 驗證留後續增強）。

## Acceptance Criteria

- [ ] 那些年 glossary.db 含 R-18 身體詞條目（至少：肉棒、乳峰、龜頭、陰唇、臀溝 等，source→target 固定）。
- [ ] 對 ch2 跑 review 後，源文含 R-18 身體詞的 segment，譯文軟化（勃挺/乳房/堅挺的長度 等）被 review 糾正回固定譯法。
- [ ] 重新跑 translate+polish 後，新增 target 的 R-18 詞語域與源文一致（肉度 ≥ 源文，無文藝化稀釋）。
- [ ] POLISHER_SYSTEM 語域守恆條款存在且不帶「合理變長/加筆添增」授權。
- [ ] 非 R-18 書（若驗證）不因條件式規則被誤傷（含蓄文風保持含蓄）。

## Out of Scope

- 既有壓平/軟化 glossary 凍結條目的清理（視驗證結果列 follow-up）。
- HanLP 模型訓練/微調（只用預訓練）。
- 不重寫 extractor 的快照行為。
- 不遷移既有 state。

## Open Questions

- [x] R-18 術語進 glossary 的方式 → **D4 定案**：seed 詞表 + regex 比對 + 詞頻門檻，模型無關；`prepare --nlp` 的 POS 名詞過濾輔助（非核心）。
- [ ] review 是否需要針對「語域軟化」新增專用檢查類型，或沿用 terminology 檢查即可？（設計先沿用既有 terminology 檢查，驗證後視結果）
- [x] 驗證範圍 → **implement.md Phase 6 / 驗收表**：先 ch2 端到端，再決定是否全書。

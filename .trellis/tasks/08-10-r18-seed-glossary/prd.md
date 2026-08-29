# R-18 seed+regex 詞表抽取（固定 source→target SSOT）

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （HANDOFF_0810_1928.md、HANDOFF_0811_0133.md、test_nlp_real.py 基線）為準；待本
> task 進入實作時依契約補齊決策軌跡。

> 自 `08-10-r18-register-keep` 拆分（主上 2026-08-10 指示：seed+regex 詞表為另一任務，不入 r18-register-keep 範圍）。父任務：`08-10-honorific-keepstyle-fix`。

## Goal

讓 R-18 肉文的**直白語域詞彙**以**確定性機制**進入 glossary.db 作為固定 source→target SSOT：身體部位、性器官、性行為用詞不得被 model 軟化為委婉/文藝化措辭（肉棒→勃挺/堅挺的長度、乳峰→乳房、肉具被省略），且不依賴 LLM 抽取（模型無關、可驗證、可重現）。

## Background（證據摘要，克隆自 r18-register-keep）

- **已驗證的正確機制**（全裸書）：glossary.db 有 402 條含 R-18 解剖術語（クリトリス→阴蒂、チ×ポ→阴茎、おっぱい→双乳、乳首→乳头）；review 管線 65 條 issue 中 56 條 terminology，把 model 軟化的「那话儿/下面/乳房」拉回「阴茎/双乳」→ glossary + review 會糾正。
- **那些年缺什麼**：glossary.db 僅 36 條非人物術語，無任何 R-18 身體詞（只有 馬眼→尿道口、遗精→夢遺）；無 reviews/ 目錄（review 從未跑過）。
- **extractor 陷阱**：GLOSSARY_EXTRACTOR 以「本批實際譯文」快照為 target（orchestrator.py:1473-1481、extractor.py:201-245）→ 直接跑 extractor 會把已軟化的「勃挺」凍成術語，越凍越糟。**seed+regex 是反制：source 錨定，不從譯文學 target。**
- **HanLP 限制（spike 實測）**：NER 只抽 PER/LOC/ORG/DATE，**抽不到 R-18 身體詞**（「屁股」樣本 NER 空）；ja NER 對身體詞誤標（チ×ポ→PERSON）。→ R-18 詞必須靠 seed + POS 名詞過濾，與分詞模型無關（prd D4）。
- **ja 變體**：源文含片假/平假/遮蔽符號（チ×ポ、チンポ、ちんぽ）→ 需變體正規化後比對。
- **Glossary 儲存 identity 陷阱（oracle）**：SQLite raw source 為 PK（store.py:61-73），matcher 用 NFKC/casefold（store.py:95-132）→ 全形/遮蔽符號可並存兩 term。**seed 必須用 canonical source，變體只放 aliases。**

## Requirements

1. 內建 R-18 seed 詞表（source 語言分 zh/ja，各含 canonical source → 固定 target 映射），可被`prepare --nlp`（或獨立命令）套用。
2. 用 **regex 比對 + 詞頻門檻** 掃描源文，找出 seed 詞出現位置與次數，不依賴 LLM。
3. 命中且達到門檻的 seed 詞 → **寫入 glossary.db**（固定 source→target），供 translate/polish/review 三層共同遵循。
4. ja 源文需變體正規化（片假/平假/チ×ポ 遮蔽符號）後比對；canonical source 存 DB，變體放 aliases。
5. 不從譯文學 target（不重複 extractor 陷阱）；target 只來自 seed 詞表人工確認值。
6. 不硬編碼書種：seed 詞表以「源語言 + R-18 語域」為條件，非全域直白。
7. **NLP 依賴鎖定（A+C 決策，主上 2026-08-10）**：`hanlp>=2.1,<3` + `transformers<5` + `torch` 為 `prepare --nlp` 的**必裝依賴**，寫入 pyproject（optional extra `nlp`），版本鎖定防 transformers 5.x 移除 `encode_plus` 的相容性破壞（實測：transformers 5.14.1 下 zh 模型 AttributeError；4.57.6 正常）。
8. **真實端到端驗證必收（C 決策）**：本任務任何 NLP 相關驗收，必須以**真實模型 + 真實小說源文**跑通為準，不得以 mock/空 artifact 充數。既有 `tests/test_nlp_real.py`（6 測試）即為此 gate 的執行標準。

## 技術決策（克隆自 r18-register-keep D4）

- **D4（抽取策略）**：
  - R-18 身體詞（核心）：**seed 詞表 + regex 比對 + 詞頻門檻**，與分詞模型無關。zh 源文直接比對；ja 源文含變體正規化（片假/平假/チ×ポ 遮蔽）。
  - 人名/實體（可選增強）：HanLP MTL（本機跑，限非商用）或 jieba+既有 LLM extractor——**不屬本任務核心**，由 r18-register-keep 的 `prepare --nlp` 覆蓋。
- **依存關係**：本任務依賴 r18-register-keep 已實作的 `RunStore.load_nlp_chapter` / nlp JSON 結構（若需與 POS 過濾互動）；但 seed+regex 核心**不依賴 HanLP**（模型無關）。

## Acceptance Criteria

- [ ] 那些年（zh）跑 seed+regex 後，glossary.db 含 R-18 身體詞條目（至少：肉棒、乳峰、龜頭、陰唇、臀溝 等，source→target 固定）。
- [ ] 全裸書（ja）跑 seed+regex 後，glossary.db 含（至少：クリトリス→阴蒂、チ×ポ→阴茎、おっぱい→双乳、乳首→乳头）且變體（チンポ/ちんぽ）命中同一 canonical term。
- [ ] 對 ch2 跑 review 後，源文含 R-18 身體詞的 segment，譯文軟化（勃挺/乳房/堅挺的長度 等）被 review 糾正回固定譯法。
- [ ] 詞頻門檻有效：僅出現 1 次的邊緣詞不誤入 glossary（可驗證、可重現）。
- [ ] 非 R-18 書（若驗證）不因條件式規則被誤傷（含蓄文風保持含蓄）。
- [ ] **NLP 依賴鎖定**：`uv sync --extra nlp` 可安裝 hanlp+torch+transformers<5；`uv run pytest tests/test_nlp_real.py` 6 測試全綠（真實模型+真實小說源文：zh 肉棒/阴道/龟头、ja クリトリス/膣道 命中）。
- [ ] **斷詞不穩定風險已暴露**：真實模型對同一 R-18 詞在句中可能拆散（肉棒→肉+棒、クリトリス→ク/リト/リ/ス）→ 聚合漏詞。seed+regex 的 source 錨定機制不依賴分詞完整性，且此風險記錄於測試 docstring，未來回歸可察覺。

## Out of Scope

- HanLP 模型訓練/微調、人名/實體 NER 增強（r18-register-keep 的 `prepare --nlp` 覆蓋）。
- `glossary refine` LLM 深度研究（r18-register-keep Phase 5 已交付）。
- 既有壓平/軟化 glossary 凍結條目的清理（視驗證結果列 follow-up）。
- 不遷移既有 state。

## 高熵上下文（chat history 提取，2026-08-10）

> 來源：本任務規劃期對話（oracle 二輪審查 + 主上 NLP 決策討論）。這些是 seed+regex 任務存在的「為什麼」證據，非重複父任務內容。

- **seed+regex 是本任務存在的理由（oracle 二輪 verdict）**：NLP 不得直接寫 glossary——模型猜測不能升格為 SSOT，候選必須人工確認才可入庫。seed+regex 正是「人工確認固定 target → 確定性寫入 DB」的路徑；`prepare --nlp` 只產名詞證據，不能自行建立 glossary SSOT（check 已確認此風險）。
- **三層抽象**：發現（NLP+regex）/ 確認（seed 固定值/人工）/ 套用（translate/polish/review 共用 glossary）。本任務 = 發現+確認層。
- **品質軸分解（主上 50→80 假設的依據）**：翻譯品質四軸——意義忠實度(~35%)、通順度(~30%)、**術語一致性(~25%)**、格式(~10%)。本地小模型長文必漂術語；seed 補上術語一致性這一維，是品質提升的實證基礎。
- **NLP 升格 gate（oracle）**：seed+alias+regex 的 source occurrence recall <98% 才值得 NLP 候選發現；NLP 候選 precision ≥90% 才保留；**候選必須人工審核才可入庫**。→ 本任務先做 seed+regex，NLP 只當未知詞捕手，不反過來當 R-18 正確性依賴。
- **ja POS 實測（spike）**：POS 名詞過濾完美（おっぱい/N、クリトリス/N、チ×ポ/NPR 全命中）→ 可作為 seed 掃描的**可選輔助過濾**（非核心，模型無關承諾不破）。
- **spike artifact 陷阱**：`spike_ja_ch2.json` 六個 segment 的 tok/pos 全空，卻被 prd 宣稱 ja POS 命中 → 驗收證據必須**可重現**（本任務驗收同規則：不拿空 artifact 當證據）。

## Notes

- 本任務為 r18-register-keep 的後續/並行拆分；實作順序建議在 r18-register-keep 驗收後，或與其並行（無寫入衝突：本任務只寫 glossary.db seed 詞條）。
# PRD：GlossaryExtractor aliases 收斂（prompt 硬規化，feature 前哨無守閘）

## Goal（第一性原則 + geju）

問題一句話：extractor aliases 侷限真空——aliases 的**唯一格式正確預測**（predicate）是「這串字是否曾以這個詞形出現在**原文**裡」，因為它的消費者只有 alias-grep（R1 批級注入，拿 alias 掃簡中源文）、匯出表、merge 工具；離開這個 predicate 的 alias 是純噪聲，且在 R1 路徑下是主動害群之馬。

**Thesis（geju，假說非真理）**：污染不是模型能力問題，是 prompt 執法不對稱——target 有「硬規＋dirty 反例＋拒收例」，aliases 只有一句軟契約。把 aliases 升級為同構硬規＋反例＋輸出前自檢，污染即收。**不需要**守閘（YAGNI）、**不做**舊庫遷移（主上定案）。信心：中高——依據是 target 最近同構修法（09-30-glossary-contextual-phrasing 系列）後此類違規不再現於 target 欄位。

**The trap（對抗性審查）**：想加「alias 不是 batch 源文子串就剔除」的確定性守閘——這是為未重現的未來失敗預付複雜度，違反空想錯誤不參與決策；先 prompt，重現才上閘。

## Evidence

見 `research/alias-pollution-evidence.md`（19:00 樣本：13 條 10 條污染；污染類 A 譯文詞族 / B 跨 canonical 交叉引用 / C 家系訴求塞 aliases）。

## Requirements（輸出物＝prompt 條款文本，本 PRD 內直接定稿）

### R1（唯一定需求）`GLOSSARY_EXTRACTOR_SYSTEM` aliases 硬規化

在 `agents/prompts.py` `GLOSSARY_EXTRACTOR_SYSTEM`（:1006 一帶）注入以下條款（逐字使用，renamed 函數英文模板）——與 target 硬規同構，插入位置接現有「aliases 用于记录…」句後：

```text
   4. aliases 硬規（同 target 硬規同構，違者該 alias 拒收）：
   aliases 只可填：同一指涉被迫在【本章原文】中以別的**字面詞形**出現過的寫法——全名、簡稱、變體字形（異體/帶敬稱混合形）。
   屬 dirty（整條 alias 拒收，絕不猜測）：
   a. 任何 target 語言的譯文詞（如 譯文出現「酥胸」，把樱乳的 aliases 填成 [美乳,酥胸]）——譯文詞族不是原文寫法；
   b. 別條術語的 source 或 canonical 原文名（如 琴箱 aliases=[小提琴,童小熙,小熙]）——交叉引用不是別名，屬關聯資訊進 note；
   c. 語義說明、家族統一建議（「全書須與『美乳』家族一致」）——側職責是 merge/綜合，不屬 aliases；
   d. 括號註、斜杠拼接資料。
   aliases 允許為空：不確定該詞形是否在原文出現過 → 留空，寧缺毋濫。
   輸出前自檢（逐 alias）：「這個字串這個詞形，是否確實出現在【本章原文】？」——答案不是 → 刪。
```

接線點：以 `$schema` 反例字段（:1040 aliases 說明字符串）同步加一句「aliases 僅收【本章原文】中字面過詞形的原形寫法」——**一句**，不重複條款細則（SSOT：細則只在 system 條款）。

### Out of Scope（主上定案+geju 裁砍）

- 舊庫 aliases 清洗遷移——用户拒收。（殘留風險已記 R）
- 確定性別名過濾守閘（extractor normalize 層）——重現才開案。
- translator/polisher/reviewer 側 prompt 改動。
- `prompts.py:112` 邊界政策條款改動（共享，不屬 extractor 專門執法面）。
- prompt 模板**不新增**測試檔（主上硬約束）：靠既有回歸測試＋回放抽樣。

## Acceptance Criteria（可觀測）

1. 基線已留證（research 檔：13 條 10 污染）；prompt 改後需**重啟 pipe_p1.sh 跑一章**，抽樣新 extractor 回應：aliases 污染率顯著下降（目標 <20%；統計口徑＝alias 字串不出現於同批原文的比例，由回放報告逐批全量數，非抽樣平均）。數據貼回本任務。
2. `uv run ruff check trans_novel tests` clean。
3. 既有回歸 `uv run pytest tests/test_glossary_agents.py tests/test_glossary.py tests/test_extractor*.py -q`（存在者跑）綠；若 extractor prompt 逐字斷言失守，逐條列修正途徑（不刪斷言）。

## Risks

- 舊庫污染 aliases 仍在 db，R1 誤配面仍存在（主上拒遷移——風險已知並被封存，此處僅存檔）。
- prompt 讓 aliases 更空 → 語義家系連結一致靠 note；merge 側如隨此損信號，另案反饋。
- 自檢條款可能收窄別名召回（真短稱 abbreviations 被截）——驗收 1 數據一併觀察 alias 命中召回，外溢報主上。

## Stop rule（goudi）

若重啟後一章樣本污染率仍 >50%，判定 prompt 修法失效 → 返主上裁：加 extractor normalize 確定性能閘（alias 非同批源文子串即剔除）。本任務不做預港、不建閘。

## Open Questions

無（資料取樣+用戶停為打工停損已寫清）。

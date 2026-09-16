# Design — 敬稱/語氣保真與 glossary target 邊界

## 問題重述（第一性原則）

翻譯系統要同時保留四種不同事實：

1. identity：被叫的是誰。
2. lexical mapping：固定詞/專名應如何譯。
3. relation/deixis：說話人如何稱呼對方，雙方關係如何。
4. prosody/pragmatics：這句話如何被說出來，當下語用功能是什麼。

失敗不是「模型不懂語氣」；失敗是把 2/3/4 都塞進 glossary target，review 又把 target 當全書硬法條推回正文。

## 已觀測失敗

- `おっぱい -> 大胸（乳首）` 進 target 後，review arbitration 明確以 target 為全書統一固定譯法，patch 把「大乳是昨天…」改成「大胸（乳首）是昨天…」。括號註釋進正文。
- `柊木さん -> 柊木同學` 這類稱呼若進 target，會把「某場景/某關係中的稱呼策略」誤升格為全書專名譯法。
- `波多江 -> 波多江（敘事者，第一人称「我」）` 這類角色說明若進 target，會把 metadata 當正文譯名。
- review 能正確指出語氣損失（如 `言い含めるように` 的斷言/訓示感），但目前與 terminology 硬一致性混在同一修補管道，缺分流。

## 格局判斷（geju）

### Thesis

glossary target 必須降格為「lexical/canonical target」，不得承載語氣、敬稱、括號註釋、角色說明。敬稱/語氣應成為「source surface + pragmatics + prompt policy」的運行時約束，而不是 glossary target 靜態映射。

### Trap

既有相容性陷阱：因 review/fixer 已把 glossary target 當權威，直覺會想「把更好的敬稱譯法寫進 target」。這其實加劇污染：target 越豐富，review 越會把一次性聲音表演硬推成全書固定譯名。

### Clean target model

| 層 | 保存內容 | 不保存內容 |
|---|---|---|
| glossary.source | canonical source term / canonical person token | 句子級語氣說明 |
| glossary.target | canonical 譯名或固定 lexical mapping | 敬稱變體、拖音、括號註釋、角色說明 |
| glossary.aliases / canonical alias | surface forms：`波多江くぅんっ`、`静音さん`、`莉々子ちゃーん` | 對應中文句子 |
| glossary.note | 詞義/人工裁決理由，可標「target 不含敬稱」 | 可被直接照抄的正文片段 |
| characters[].pragmatics | 角色稱呼策略、語域、target_voice | 日語 marker enum 當主欄 |
| translator/reviewer prompt | 依 source surface + context 重建稱呼/語氣 | 機械照 glossary target 覆蓋語氣 |
| review terminology | 只檢查固定 lexical mapping | 不檢查一次性語氣/敬稱變體 |
| review pragmatics | 檢查語氣/稱謂/人物聲音損失 | 不寫 consistency key 變成全書術語 |

## 落地判斷（goudi）

### Verdict

Validate first：先做窄切片，修 review/prompt 的權責邊界；不要立刻重構 glossary schema。

### Minimum viable proof

選一個已觀測壞例：`おっぱい -> 大胸（乳首）` 或 `柊木さん -> 柊木同學`。

Proof 要證明：

1. translation/review prompt 明確說明 glossary target 不承載括號註釋/敬稱/語氣。
2. reviewer 對 target 中疑似註釋/稱呼/語氣的條目不得直接報 terminology 硬錯；只能報「glossary target 污染」或要求人工修 glossary。
3. 語氣損失仍可報 pragmatics/mistranslation，但 suggestion 是段內自然改寫，不產生 `consistency.kind=term`。

### Scope cuts

- 不新增 prompt 專門單元測試檔（專案硬約束）。
- 不先新增新 DB 欄位，如 `honorific_surface` / `prosody`。
- 不把所有 alias 立刻 migrate 成結構化 prosody record。
- 不嘗試一次清理全書 glossary 污染；先建立審計/降權規則。

### Stop rule

若實測發現 reviewer 無法在 prompt 層穩定分辨 target 污染與 terminology mismatch，才考慮 deterministic host-side guard：例如 render_glossary 時對 target 中括號註釋/角色說明標成「勿照抄」，或 review consistency key 生成前剔除污染 target。

## 對抗性審查

### 失敗模式 1：target 污染被強推正文

證據：`大胸（乳首）` patches。治理：target 污染先被識別為 glossary 問題，不得作正文 patch 權威。

### 失敗模式 2：敬稱固定化破壞上下文

證據：`test.sh` 有 `柊木さん`、`静音さんっ`、`莉々子ちゃんっ` 等 surface alias；同一角色不同 surface 不能全變固定 target。治理：alias 保存 surface，翻譯按場景補償。

### 失敗模式 3：語氣修補走 terminology consistency，導致全書硬化

證據：`r1-review-00025` 是正確語氣修補，但不應形成 `term:glossary:*` consistency。治理：語氣 issue type 走 pragmatics/mistranslation，consistency 空。

## 待決策

Q2：MVP 是否只改 prompt/review 規則，還是同步加 deterministic target 污染審計/降權？已決策：B，prompt + deterministic guard。

## 代碼落點（已查）

- `trans_novel/agents/prompts.py:1288-1315`：`render_glossary()` 統一把 `source → target(type; note; aliases)` 注入 translator/reviewer/fixer。
- `trans_novel/agents/reviewer.py:83-92`：reviewer 直接吃 `render_glossary(glossary_terms)`，產出初審 issues。
- `trans_novel/agents/review_loop.py:661-715`：`normalize_review_issues()` 將 LLM 回傳的 `consistency.kind/subject_source/proposed_value` 解析成 `key=term:glossary:<canonical>`，後續 arbitration/fixer 依此硬化。
- `trans_novel/agents/review_loop.py:718-752`：`build_conflict_groups()` 只看 consistency key/proposed_value；污染 target 一旦進 consistency，就可進 arbitration。
- `trans_novel/agents/review_loop.py:755-815`：`apply_review_arbitrations()` 會把落選值改寫成仲裁 recommended_value，detail/suggestion 變成「按終局仲裁統一」。污染 target 在此被放大。
- `trans_novel/pipeline/review_workflow.py:509-691`：`propose_review_patches()` 將 final issues 聚合後交給 `ReviewFixer` 產出補丁。
- `trans_novel/agents/review_fixer.py:177-188`：Fixer 只要求 issue 有 detail/suggestion，並把 `consistency/arbitration/evidence_refs` 原樣帶入 prompt；因此 guard 應在 final issues 前完成。

## 深度方案比較

### Option 1 — Prompt-only（拒絕作 MVP）

做法：只改 reviewer/agent/arbiter/fixer prompt，明說 glossary target 不得含敬稱/語氣/括號註釋，疑似污染不得硬推正文。

優點：diff 小。
缺點：已觀測事故正是模型把 target 當硬法條；只靠 prompt，review_agent fallback 或初審仍可能產生 polluted terminology issue。

結論：不夠。可作輔助，不作主防線。

### Option 2 — `render_glossary` 標註 target 邊界（必要但不充分）

做法：在 glossary 注入文本前加固定政策：

- `target` 只代表 canonical/lexical 譯法。
- target 中的括號、說明、敬稱或語氣疑似污染時，不得直接照抄進正文；應報 glossary 污染或保留自然譯文。
- aliases 是 source surface，不是 target 固定譯文；可用來判斷 honorific/prosody。

優點：translator/reviewer/fixer 全部受益，單點改 prompt 渲染。
缺點：仍是文字政策，不能阻止 consistency key 生成。

結論：納入 MVP，但必須配合 Option 3。

### Option 3 — `normalize_review_issues` consistency 降權（推薦核心）

做法：在 `normalize_review_issues()` 解析 consistency 前，根據 canonical term 的 target/note/type/aliases 判定 target 是否疑似污染；若污染，則：

1. 保留 issue 為可見問題，但清空 `consistency`，避免 arbitration/hard unification。
2. 加內部欄位如 `glossary_target_guard={"status":"downgraded","reason":"target_annotation"}`，供 debug JSON 可追溯。
3. 若 issue type 是 `terminology` 且唯一依據是污染 target，進一步改成 skipped 或 warning（Q3 待決）。

優點：卡在放大器入口；不改 DB schema；能直接防 `大胸（乳首）` 類 arbitration。
缺點：需要定義污染 predicate，過嚴會擋掉合法括號詞（如作品名、雙義術語）。

結論：MVP 核心。

### Option 4 — Review glossary pre-filter（可選）

做法：送 reviewer 前，將疑似污染 term 從 `term_snapshot` 剔除，或渲染成「污染候選，勿作固定譯法」。

優點：從源頭降低錯 issue。
缺點：若完全剔除，合法 target 仍可能需要 terminology 檢查；過濾位置在 review_chapter 前，喪失逐 issue 可追溯性。

結論：不作首選；可作 Q3 的強策略。

### Option 5 — DB schema 增欄（暫不做）

新增 `target_role` / `honorific_policy` / `prosody_policy` / `translation_hint`。

優點：長期乾淨。
缺點：遷移大，且當前痛點可由 guard 解。

結論：defer。

## 污染 predicate 初稿（需實作前細化）

以「只降權、不刪 LLM 輸出」為原則。候選規則：

1. `target` 含括號且括號內容像註釋：例如含 source script、性器/角色說明、第一人稱、敘事者、讀者不可直接讀出的 metadata。
2. `target` 含「（...）」且去括號後仍是完整可用譯名：`大胸（乳首）` → `大胸` 可用，括號疑似註釋。
3. PERSON target 含角色身份說明詞：`敘事者`、`第一人稱`、`女友`、`角色`、`同學`需慎判；`同學`可能是合法稱呼，但不能作 person canonical target。
4. source 或 aliases 顯示敬稱/呼格/prosody（さん/くん/ちゃん/先生/女史/っ/ー/〜/小假名拖音）而 target 是稱呼句，則 target 不能當全書 identity。
5. note 若明示 target 是「語氣」「稱呼」「注釋」「說明」，不得由 reviewer 轉成 terminology hard patch。

必須避免：把合法詞彙括號都擋掉。比如「做愛（性交）」若是人工裁決且全書確定要這樣顯示，可能是合法 target；但 R-18 正文中括號通常不自然，需 Q3 決定是降權 warning 還是硬跳過。

## 推薦 MVP

1. 新增純函式：`classify_glossary_target_for_review(term) -> ReviewTargetPolicy`（位置待定，優先 `review/evidence.py` 或新 `review/glossary_policy.py`，避免 store 反依賴 review）。
2. `render_glossary()` 或 review prompt 增加 target 邊界政策；不改 JSON schema。
3. `normalize_review_issues()` 在 canonical term 可解析且 consistency kind=`term` 時套 policy：污染 → 清空 consistency、寫 debug 欄位。
4. `ReviewConflictArbiter` prompt 補充：若 glossary target/note 與自然譯文/語境衝突，輸出 unresolved，不以 target 多數票硬推。
5. `ReviewFixer` prompt 補充：不得把 glossary target 裡括號註釋/角色說明照抄正文；已降權 issue 不應生成硬一致性替換。

## Coverage matrix：Option B 對 translation guide / test.sh / prompts 的覆蓋

Option B 的準確邊界已修正：它不只覆蓋「glossary target 不得承載敬稱/語氣，且 review/fixer 不得把污染 target 強推正文」。使用者要求的是 C-lite：translation / polish 必須主動把語氣翻出來；review 不能洗回去。C-lite 不新增 DB schema，但把 translation guide 的核心規則注入既有 prompt 與 review guard。

| 來源需求 | B 是否覆蓋 | 說明 |
|---|---:|---|
| guide §1 PERSON/HONORIFIC 分離 | 部分 | B 能防 `波多江くん -> 波多江同學` 進 target 後被硬推；但不新增結構化 `HONORIFIC` 欄位。 |
| guide §2 canonical honorific（くぅん/くーん 都是 くん） | 部分 | aliases 可保存 surface；B 不做 canonical_honorific 自動解析。 |
| guide §3 小假名 expressive prosody | 部分 | B 防止 `くぅん` 被當新 target；但不新增 prosody parser。 |
| guide §4 final っ vs lexical っ | C-lite 覆蓋 prompt 層 | 翻譯/潤色/審校 prompt 必須區分「詞內促音」與「句末 expressive っ」；host 不新增 parser。 |
| guide §5 常見排列組合 | 部分 | `test.sh` 已用 alias 覆蓋多數 surface；B 防止 alias 變 target。 |
| guide §6 internal/final prosody | C-lite 覆蓋 prompt 層 | 翻譯/潤色要把 internal/final prosody 功能性重建；review 檢查是否被洗掉。 |
| guide §7 裸名帶 prosody | 部分 | `莉々子ぉっ` alias 可保留；B 不解析 prosody list。 |
| guide §8 normalization 不丟 surface | 部分 | B 要求 alias/surface 不被 target 覆蓋；但不保證所有 surface 都被自動收錄。 |
| guide §9 Prosody ≠ Emotion | 是（prompt 層） | review/translator/polisher prompt 可明說 prosody 只保功能，emotion 看上下文。 |
| guide §10 pragmatic construction（ってば 等） | C-lite 覆蓋 prompt 層 | prompt 必須提醒 higher-level pragmatic construction 不可被 POS/normalization 切碎。 |
| guide §13 translation rule | 是（邊界層） | identity 用 target/canonical，honorific/prosody 用 surface/pragmatics 重建，不逐字翻小假名。 |
| `test.sh` canonical 人物行 | 是 | target/canonical identity 保持。 |
| `test.sh` honorific aliases（さん/くん/ちゃん/先生/女史/准教授） | 是（防污染） | alias 保留 source surface；不得固化到 target。 |
| `test.sh` prosody aliases（っ/ぇ/ぉ/ー/〜/小假名） | 是（防污染） | 防止變成固定譯名；翻譯仍靠 prompt/context。 |
| existing translation prompt | 需改 prompt | 已有 pragmatics/glossary，但需補「glossary target 不含敬稱/語氣；看 source surface 重建」。 |
| existing polish prompt | 需改 prompt | 已有 pragmatics lock，但需補「不得被 glossary target 拉回僵硬稱呼」。 |
| existing review prompt | 是（核心） | B 的 deterministic guard + prompt 政策主要作用點。 |
| review agent/arbiter/fixer prompts | 是（核心） | 防 consistency/arbitration/fixer 放大污染 target。 |

結論：B 能解主事故，但若目標是「完全落地 guide 中的 HONORIFIC/PROSODY 結構化解析」，B 不夠；那是後續 Option C-lite（新增結構化 surface analysis）或獨立任務。

## Better solution framing

最佳短期解不是「只防 review」，而是三層：

1. **B 作安全閘**：保證 glossary target 污染不再破壞正文。
2. **Guide-aware prompt policy 作生成層**：translator/polisher 明確使用 source surface + aliases + pragmatics 來重建 honorific/prosody，讓語氣真的翻出來。
3. **Review/Fixer 作保護層**：reviewer/review-agent/arbiter/fixer 檢查語氣保真，但不得用 glossary target 把語氣洗回 canonical/plain。

暫不做：把 guide 全部變成 deterministic parser 或 DB schema。理由：`test.sh` 已有人工 alias coverage；本輪先把「生成語氣」與「不被洗回」打通。

## C-lite prompt policy（新增 scope）

Prompt audit (`research/prompt-audit-honorific-prosody.md`) 已確認現況不能滿足需求：target authority 在 translator / polisher / reviewer / fixer 重複出現，consistency 是放大點，drill mode 會把 vocal repetition 視為冗餘。

### Shared policy text（實作時轉入 prompt 常量）

```text
【日文小說稱呼與聲音表演】人物 identity 用 canonical/lexical target 保持一致；敬稱與稱呼關係依當句 source surface、說話人、對象和語境以目標語重建；拖音、小假名延長、句末っ、重複、〜/～、省略、急停、呻吟/痛叫/撒嬌/調侃/害羞等是 speech performance，按功能以自然目標語節奏、語氣詞與符號保留或補償。Prosody 不等於 emotion，情緒只由上下文判定；不得機械逐字翻假名，也不得因 normalization、流暢化或 glossary target 把聲音表演洗成 plain canonical text。R-18 輕小說場景須保留或重建足量的拖音、急停、重複、破折、省略與波浪等效果。
```

```text
【對照表邊界】target 只表示 canonical identity 或固定 lexical mapping，不承載敬稱、稱呼關係、語氣、韻律、角色說明或括號註釋。aliases 是原文 surface evidence，不是固定中文譯文。若 target/note 疑似含註釋、人物說明、敬稱或語氣，不得照抄正文、不得據此報 terminology 硬錯、不得生成 term consistency；保留自然譯文並標示 glossary 資料問題。
```

### Translation

Translator prompt 必須新增明確規則：

- glossary target 只管 identity/lexical target；遇到 alias surface 含敬稱/拖音/急停時，不可只輸出 canonical target。
- 依 source surface 功能性重建語氣：拖音可用中文自然拖長、語氣詞、標點、節奏補償；句末 `っ` 可用急停、短促、驚/喘/斷句效果補償。
- 不要求每個小假名逐字對應；但不可因自然化而丟掉 speech performance。
- prosody 不等於 emotion；emotion 只能由上下文決定。

### Polish

Polisher prompt 必須新增明確規則：

- 潤色不得把 translator 已保留的敬稱/拖音/急停/呼喚感「修平」。
- 若原文 surface 有 prosody，而現譯文已用自然口語補償，應保留或改善，不可回退成 plain canonical name。
- glossary target 不可作為抹平語氣的理由。

### Target-language prosody style（使用者決策：R-18 輕小說優先）

R-18 輕小說是本專案主場，不是「允許」使用聲音符號，而是**必須**保留/重建足量聲音符號：

- R-18 輕小說/輕小說：呼喊、痛叫、喘息、撒嬌、害羞、高潮/驚恐、遠距離叫人，必須使用更多拖音、急停、重複、破折、省略、波浪號等聲音符號，保留 speech performance。
- R-18 場景中，polish 與 review/fixer 都不得把「啊、啊啊、嗯、嗯嗯、呀、呀啊、——、……、～」等聲音表演修成平直散文。
- 非輕小說（如科普書）：才依作品/角色/場景混合；普通說明文優先自然口語/書面補償，不硬塞符號。
- 角色 pragmatics 決定強度：活潑/撒嬌/誇張角色更顯眼；冷淡/正式角色仍可節制，但不能把原文明顯 prosody 洗平。
- 保留聲音符號不是逐字映射小假名；目標是功能等價：讀者能感到同等 speech performance。

### Review / Agent / Arbiter / Fixer

- Reviewer 要把「語氣/敬稱/韻律被洗平」視為 pragmatics/mistranslation，可報 issue。
- Review/review-agent/review-fixer 是主風險：不得把 R-18 輕小說必要的拖音、急停、重複、波浪號、喘息/痛叫/撒嬌聲音表演判成冗餘、過度、口語不順或 terminology mismatch 後修平。
- 這類 issue 的 `consistency` 必須空，不得形成 `term:glossary:*`。
- Arbiter 不得把語氣 issue 統一成 glossary target。
- Fixer 修語氣時只做段內同語域改寫；R-18 輕小說場景要保留或增強必要聲音表演，不得把污染 target 或括號註釋寫進正文，也不得把聲音修成平直散文。

### Producer prompts

Prompt audit 額外指出 glossary extractor/history/refine/vote/merge 也可能重新生產污染 target。C-lite 需補：

- 不把 honorific/prosody/calling-surface variants 做成獨立 lexical target。
- 精確 source surface 保存在 aliases / evidence；target 保持 lexical/canonical。
- note 可解釋語義與裁決理由，但不可寫成可直接照抄正文的聲音表演。
- merge/vote 不得因 shared target/alias 把一次性聲音表演合併成全書 target。

### Drill mode exception

`POLISHER_DRILL_SYSTEM` 的「砍掉冗餘、重複」規則必須加例外：source-evidenced vocal repetition / moans / pain / stammers / dragged sounds / acute stops / call rhythm 不是冗餘，不得刪平。

## 驗證想法

- 現有 state fixture 難以直接跑全 review；用小型單元測試覆蓋 deterministic guard（非 prompt 專測）：構造 term `おっぱい -> 大胸（乳首）` + issue consistency → normalize 後 consistency 清空/guard 註記。
- 既有 prompt 子串守衛/渲染 smoke：不新增專門 prompt 測試檔，可在既有 review/glossary 測試中加關鍵子串斷言（若實作需要）。
- 回歸命令：`uv run ruff check .` + 針對性 pytest（review_loop/glossary/prompts 相關）+ 必要時全 `uv run pytest`。

## 下一決策 Q3

deterministic guard 遇到疑似污染 target 時，應採哪個策略：

- Q3-A：soft downgrade，只清空 consistency，issue 仍可進 fixer（由 suggestion 自然改寫）。
- Q3-B：hard skip，terminology issue 若唯一依據是污染 target，直接跳過 patch，只記 debug warning。
- Q3-C：pre-filter，review 前就把污染 term 從 glossary 注入移除。

目前推薦 Q3-B：這類 issue 的 suggestion 多半正是污染 target；讓它進 fixer 仍可能寫壞正文。語氣保真另由 pragmatics/mistranslation issue 處理。

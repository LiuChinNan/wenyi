# Honorific prosody glossary prompt sync

## Goal

研究並規劃如何把日文小說中的敬稱、稱謂、呼格、語氣/韻律（prosody）從解析層一路保留或同步到 glossary target、翻譯 prompt、審校 prompt，避免 alias/canonical normalization 抹掉聲音表演與人物關係。

## Confirmed Evidence

- `japanese_fiction_honorific_prosody_parser_prompt.md:18-25` 明確分層：NER=叫誰、HONORIFIC=怎麼稱呼、PROSODY=用什麼聲音叫、PRAGMATICS=語用功能；不可混層。
- `japanese_fiction_honorific_prosody_parser_prompt.md:364-402` 明確要求 normalization 不得丟掉 surface form，必須同時保留 canonical identity、surface、honorific、prosodic modification。
- `japanese_fiction_honorific_prosody_parser_prompt.md:570-601` 要求翻譯時保留 identity、honorific relations、prosody function、emotion context，不機械逐字翻小假名。
- `test.sh:2-64` 現有人工 alias 把 `波多江くんっ`、`波多江くぅん`、`静音さんっ`、`莉々子ちゃーん`、`羽根田先生`、`大海渡女史` 等稱呼/韻律 surface 全部掛到 canonical 人物；這能統一 identity，但也有抹掉 surface/honorific/prosody 的風險。
- `test.sh:35-37` 有三行 `-type` 疑似 typo，應為 `--type`；這是現有 alias 腳本品質問題，是否納入本 task 待定。
- `trans_novel/agents/prompts.py:40-60` 已有語用保真常駐規則，含人物聲音、稱謂變化與 Translation-Loss 檢測。
- `trans_novel/agents/prompts.py:104-131` 已有角色語用鎖 schema（tenor/deixis/stance/act/modality/register/target_voice）。
- `trans_novel/agents/prompts.py:134-185` 翻譯 prompt 會提供 style/book/chapter/glossary/annotation/nlp/pragmatics/context/source。
- `trans_novel/agents/prompts.py:187-215` review prompt 已審查 terminology、pronoun、語用/文學效果、角色語用鎖串味。
- `trans_novel/agents/prompts.py:562-573` analyzer character schema 已有 `pragmatics`，但 `source` 欄位要求單一原文 token，禁止括號/斜槓拼接；敬稱/韻律是否進 alias、note、pragmatics、target 或其他欄位需設計裁決。
- 使用者已決策 Q1=A：glossary `target` 不承載敬稱/語氣；target 保持 canonical/lexical target，敬稱/語氣只在 prompts/pragmatics/surface 處理。
- `state/...All.v5_bad/reviews/manual-term-review-20260826.md:12-15` 記錄 glossary SSOT 源頭污染：`柊木さん -> 柊木同學`、`おっぱい -> 大胸（乳首）`、`波多江 -> 波多江（敘事者，第一人称「我」）` 等 target/note 混雜導致正文被 ReviewFixer 寫入括號註釋或不自然固定譯法。
- `state/...All.v5_bad/reviews/review-20260826-015632-414600/rounds/001/summary.json:5-16` round 1 有 754 issues、294 patches、451 fix failures，說明 review/fix 迴路大量把 glossary 視為強約束推回譯文。
- `rounds/001/final_issues.json` 實例 `r1-review-00116`：review 判定 `おっぱい -> 大胸（乳首）` 為固定譯法，並要求把「大乳」改成「大胸（乳首）」；同輪 arbitration 理由明說「以術語庫 target『大胸（乳首）』為全書統一固定譯法」。
- `rounds/001/patches.json` 實例 `patch-r01-10f3e61b9967cf06`：正文真的由「大乳是昨天…」改成「大胸（乳首）是昨天…」，證明括號註釋/target 污染會被 review/fixer 強推進正文。
- `rounds/001/final_issues.json` 實例 `r1-review-00025`：review 也能抓語氣軟化（「言い含めるように」→「用斷言式的語氣」），但這屬語用/語氣修補，不應走 glossary target 一致性硬推。
- `.trellis/spec/backend/glossary-guidelines.md:376-390` 已有 speech marker 不進 glossary SSOT 的同構決策：自稱/敬語/語氣是隨說話人×聽者×場景變化的語用指示，不是全局 source→target 靜態映射。
- `.trellis/spec/backend/prompts-conventions.md:190-227` 已定角色 pragmatics 7 欄是人物語氣/稱呼策略 SSOT；禁止 source-language enum → target rule 第二 SSOT。
- `research/prompt-audit-honorific-prosody.md:7-10` 結論：現有 prompt 只能 partial，不能滿足本需求；多個模板仍把 glossary target 稱為固定譯法，會 flatten source-side surface aliases，並透過 reviewer → agent consistency → arbitration → fixer hard-push。
- `research/prompt-audit-honorific-prosody.md:50-62` 列出 11 個 prompt/流程缺陷，Critical：`render_glossary` 無 lexical-only policy、Reviewer terminology policy 無污染例外、Review-agent consistency normalization 無 target-policy guard。
- `research/prompt-audit-honorific-prosody.md:76-92` 給出共享 prompt policy 與分階段修補文字：translator/polisher/reviewer/agent/arbiter/fixer 都需吃同一「日文小說稱呼與聲音表演」與「對照表邊界」規則。

## Requirements

- R1. 盤點現有 alias 與 prompt 契約，找出敬稱/語氣在哪裡會被保存、丟失或誤用。
- R2. 用第一性原則提出最小可行資料流：identity、surface、honorific、prosody、pragmatics 各自歸屬清楚，不混進同一欄位。
- R3. 用對抗性審查找出至少三類失敗模式，且每類必須連到實際 evidence（檔案行號或現有 alias 例子）；禁止空想錯誤參與決策。
- R4. 用 `geju` 打開設計空間：除了「全部塞 glossary target」外，提出更乾淨 target model。
- R5. 用 `goudi` 壓成可落地 MVP：明確保留/刪減/延期項、成功/失敗信號、止損規則。
- R6. 若進入實作，使用 `implement`/`code-review` 或 Trellis implement/check 流程；prompt 改動不新增專門單元測試，只依既有回歸測試/關鍵子串守衛。
- R7. Review/Fixer 必須區分「glossary target 硬一致性」與「語用/語氣保真建議」：前者只管 lexical mapping，後者不得把一次性語氣固化成全書術語值。
- R8. 設計必須處理既有污染 target：括號註釋、角色說明、敬稱/稱謂、語氣描述進入 target 時，review 不得再強推正文。
- R9. MVP 採 B：prompt + deterministic guard。除 prompt 指令外，host-side 必須能審計/降權疑似污染 target，防止其生成 terminology hard patch。
- R10. 使用者已升級 scope：本 task 不只是防 review 洗回去；還必須讓 translation / polish 主動翻出敬稱/語氣/韻律效果，並在 review/fixer 階段不被 glossary target 洗掉。
- R11. 實作方案採「B + C-lite」：不新增 DB schema，但 prompt 與 deterministic guard 必須覆蓋 translation / polish / review / review-agent / arbiter / fixer 六個環節。
- R12. translation guide 的核心規則必須進 prompt policy：identity semantic、honorific pragmatic、prosody functional、emotion contextual；不可機械逐字翻小假名，也不可 normalization 抹除聲音表演。
- R13. review/review-agent/review-fixer 是主要回歸風險：它們不得把 R-18 輕小說必要的拖音、急停、重複、波浪號、喘息/痛叫/撒嬌聲音表演判成冗餘、過度、口語不順或 terminology mismatch 後修平。
- R14. 必須修 prompt audit 指出的全鏈缺口：`render_glossary` policy、translator、all polisher modes、reviewer、review-agent consistency、arbiter、fixer、glossary extractor/history/refine/vote/merge prompt 邊界。

## Acceptance Criteria

- [ ] PRD 記錄 evidence-backed 現況與決策問題。
- [ ] `design.md` 定義敬稱/語氣資料歸屬：glossary target / aliases / note / pragmatics / translation prompt / review prompt 各自責任。
- [ ] `implement.md` 定義實作順序、驗證命令、回滾點。
- [ ] 至少一個高價值 open question 被詢問並由使用者決策。
- [ ] 規劃完成前不修改正式 code/prompt。

## Open Questions

- Q1. glossary target 應不應承載敬稱/語氣？已決策：A，target 保持 canonical，不承載敬稱/語氣。
- Q2. MVP 是否只改 prompt/review 規則，還是同步加 deterministic target 污染審計/降權？已決策：B，prompt + deterministic guard。
- Q3. deterministic guard 的處理策略要「只降權到非 patch 警告」還是「自動把 target 污染條目從 review glossary 中剔除」？待使用者決策。
- Q4. 是否把完整 honorific/prosody parser schema 納入本 task，還是先只做 B + prompt policy？已決策：B（C-lite）——不新增 DB schema，但翻譯/潤色/審校 prompt 與 review guard 都要覆蓋 guide 核心規則。
- Q5. translation/polish 對 prosody 的目標語策略要偏「自然口語補償」還是「保留更多拖音/急停符號」？已決策修正：R-18 輕小說預設必須使用更多拖音、急停、重複、波浪號等聲音符號；科普書/非輕小說才依作品/角色/場景混合。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.

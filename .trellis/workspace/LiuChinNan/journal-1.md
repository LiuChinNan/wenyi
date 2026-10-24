# Journal - LiuChinNan (Part 1)

> AI development session journal
> Started: 2026-08-09

---



## Session 1: init backend AI guidelines spec from codebase evidence

**Date**: 2026-08-09
**Task**: init backend AI guidelines spec from codebase evidence
**Branch**: `feat-v0.4.1`

### Summary

Filled 5 placeholder backend spec templates with codebase-grounded AI guidelines (quality, error handling, database, directory structure, logging) plus guides; pipeline: recon(exp-1) -> implement(tre-1) -> check(tre-2) -> commit message(doc-1).

### Git Commits

| Hash | Message |
|------|---------|
| `99ca402` | (see git log) |
| `c05d88b` | (see git log) |

### Status

[OK] **Completed**


## Session 2: Standalone polish workflow command + inline polish restore

**Date**: 2026-08-10
**Task**: Standalone polish workflow command + inline polish restore
**Branch**: `feat-v0.4.1`

### Summary

Implemented standalone chapter-level polish command (polish/expand/drill, strict equal-length rewrite contract, PolishRunStore before/after snapshots, review --chapter N with dual content digests, digest-based staleness). Two oracle review rounds applied. Per user reversal, restored translate inline polish as opt-in (pipeline.polish default false, --polish/--no-polish) using same strict contract. 450 tests + 38 subtests pass (1 pre-existing env failure).

### Git Commits

| Hash | Message |
|------|---------|
| `cb2a495` | (see git log) |

### Status

[OK] **Completed**


## Session 3: R-18 語域守恆修復：oracle 高階審查重構 + spec 同步

**Date**: 2026-08-11
**Task**: R-18 語域守恆修復：oracle 高階審查重構 + spec 同步
**Branch**: `feat-v0.4.1`

### Summary

完成 08-10-r18-register-keep：先收尾 option A（validate_term_input 集中校驗 / 刪 RefineSuggestion.candidates / 最小 DRY / design transformers 版本 / test 隔離），經 oracle 高階審查後由 @fixer 落地重構——新增 GlossaryStore.validate_term_claim 收斂 extractor/refiner/manual 三條入庫路徑、NLP 標註 JSON key aggregate→lexical_evidence（含 surface/label/occurrence_count 欄位改名）、error_record .reason 脫敏 whitelist、runstore 去重、prompts 單一 target。spec/design/PRD 同步更新（高熵，Evidence-Bound Lexical Claim 框架）。兩顆乾淨 commit（ce73ee7 refactor / 2967b70 docs），保留既有 5ae7c71 不動。

### Git Commits

| Hash | Message |
|------|---------|
| `ce73ee7` | (see git log) |
| `2967b70` | (see git log) |

### Status

[OK] **Completed**


## Session 4: prepare-nlp 命令家族規劃收尾：高熵軌跡落檔 + commit message 語言認知學審查

**Date**: 2026-08-12
**Task**: prepare-nlp 命令家族規劃收尾：高熵軌跡落檔 + commit message 語言認知學審查
**Branch**: `feat-v0.4.1`

### Summary

Phase 3.3 spec 同步（flow-diagrams 併入 backend spec、glossary-guidelines 對帳、README 管線圖）；08-11-prepare-nlp-loop prd/design 高熵決策軌跡補寫（Q6 前提錯誤、glossary 重建張力、SKIP 由來、不引入外部 tracker、Q1/Q2/Q4/Q5 裁決）；git_commit_msg 草案經 ora-3 語言認知學審查 PASS-with-fixes 後修訂；主上以 10ee3f4 打包 commit 全部 22 files（含 prompts.py）；archive 08-10-T01-r18-resume-nlp

### Git Commits

| Hash | Message |
|------|---------|
| `10ee3f4` | (see git log) |

### Status

[OK] **Completed**


## Session 5: T02 nlp-config-params：config nlp 區段 + 白名單 + 高熵決策軌跡

**Date**: 2026-08-12
**Task**: T02 nlp-config-params：config nlp 區段 + 白名單 + 高熵決策軌跡
**Branch**: `feat-v0.4.1`

### Summary

T02 落地：config.yaml nlp: 區段（token_mtl/token_eos/models 白名單覆寫）驅動 HanLP 模型選擇/開關。流程：oracle 對抗性審查（2 P0+4 P1）→ 主上裁決最小可用（砍 ModelSpec、固定策略寫死 code）→ trellis-implement 實作 → trellis-check 修 3 缺陷（覆寫實載入/未知 re-raise/EOS 白名單）→ 507 tests 綠。高熵化：T02 PRD 重寫保留主上原話與選項 A/B 決策、flow-diagrams spec 補設計意圖、T04 EOS 所有權校準；ora-1 語意保真 review 兩輪通過。git_commit_msg 草稿已備（主上執行 commit 使用完整草稿全文，含 prompts.py 排除項）。

### Git Commits

| Hash | Message |
|------|---------|
| `bc0d6fb` | (see git log) |

### Status

[OK] **Completed**


## Session 6: T03 v12 落地 + spec/任務工件 high-entropy 重寫（9 檔 v12 同步 + 語言認知學 review 兩輪閉合）

**Date**: 2026-08-13
**Task**: T03 v12 落地 + spec/任務工件 high-entropy 重寫（9 檔 v12 同步 + 語言認知學 review 兩輪閉合）
**Branch**: `feat-v0.4.1`

### Summary

主上指令（2026-08-12）：更新 all SPECs + DESIGN/PRD（含 meta + child），以 geju/goudi 第一性原則 + 對抗性審查，把過去 low-entropy 壓縮的決策脈絡擴展重寫為 high-entropy context。盤點 12 tasks + 13 spec：meta 三檔 + T05/T06/T08/T09/T04 停在 v9/半 v12（誤導源頭）。派 3 fixer 平行重寫（meta design/implement、T05/T06、T08/T09/T04）+ orchestrator 自寫 meta prd（528 行）+ fix-4 回修 T04/T09。定義 high-entropy 重寫標準（7 層骨架）與語言認知學 review 準則（E1-E6 六維，design.md）。ora-1 兩輪對抗性審查：抽樣三檔全過，抓出 T04/T09 缺漏 + meta design list[dict] 契約殘留 → 全修。580 passed + 40 subtests、ruff 綠。git_commit_msg 4 commits 提案經 ora-1 復審閉合，主上執行 commit a5c0532。

### Git Commits

| Hash | Message |
|------|---------|
| `a5c0532` | (see git log) |

### Status

[OK] **Completed**


## Session 7: T04 nlp_digest 失效重譯機制實作 + 決策軌跡落檔

**Date**: 2026-08-13
**Task**: T04 nlp_digest 失效重譯機制實作 + 決策軌跡落檔
**Branch**: `feat-v0.4.1`

### Summary

T04 REDESIGN 實作落地：nlp_digest per-stance 失效重譯（digest.py 純函數 + orchestrator skip 判定 + meta 寫入 + runner dict_identity），19 tests 全綠、零回歸。oracle 架構審查 P1 降級裁定（corrections 結構 B 屬 T03/T05）。Phase 3.3 補齊決策軌跡落檔 + 語言認知學 review 準則昇華（high-entropy-review-guide）。commit message 過語言認知學 review（ora-1 27/30，3 處校正）。

### Git Commits

| Hash | Message |
|------|---------|
| `98cacef` | (see git log) |

### Status

[OK] **Completed**


## Session 8: T05 corrections 資料層 REDESIGN（結構 B + legacy migration + review-nlp POS-only 收斂）

**Date**: 2026-08-14
**Task**: T05 corrections 資料層 REDESIGN（結構 B + legacy migration + review-nlp POS-only 收斂）
**Branch**: `feat-v0.4.1`

### Summary

T05 corrections.json 資料層 REDESIGN 落地：頂層 pos/ner_dict_tags（結構 B，無 kind/schema_version）、兩層 API、upsert_pos/upsert_ner_dict_tag、legacy migration fail-fast 落清單、深度校驗。審查循環：ora-4 code/arch review（3P1+2P2 全修）→ ora-5 語言認知學診斷 8 檔（6 檔不通過）→ 5 lane 高熵重寫（主上原話 verbatim 嵌入）→ ora-6 複審通過（T05 prd 30/30、meta prd/design 28）。commit message high-entropy 準備稿過語言認知學 review（24/30）。驗證：ruff passed、目標 suite 144 passed、全套件 21 failed = 既有 baseline 零回歸。

### Git Commits

| Hash | Message |
|------|---------|
| `fe0e2de` | (see git log) |

### Status

[OK] **Completed**


## Session 9: T05 fix：21 tests 失敗歸零（prompt 路由劫持 + polish 繁簡失配 + normalize 恢復含 zh_TW 例外）

**Date**: 2026-08-14
**Task**: T05 fix：21 tests 失敗歸零（prompt 路由劫持 + polish 繁簡失配 + normalize 恢復含 zh_TW 例外）
**Branch**: `feat-v0.4.1`

### Summary

修復 21 個 pytest 失敗：① prompts.py 12 處非翻譯模板移除「資深R-18文学翻译」（保留 line 34 TRANSLATOR_SYSTEM 與「資深R-18文學編輯」，362/388 雙逗號整理）；② tests 6 處 handler「中文润色编辑」→「潤色编辑/润色编辑」雙條件（polish 模板繁簡不一致）；③ orchestrator.py _normalize_lang 恢復對 target 套用 + zh_TW 例外（主上方案 B）。fix-1 空回報實已落地、fix-2 session error → 主上裁定親手修。驗證：641 passed / 1 skipped / 0 failed，ruff clean。commit message 過語言認知學 review（ora-1 三評 E1-E6 全 ≥3 通過）。

### Git Commits

| Hash | Message |
|------|---------|
| `45b86f8` | (see git log) |

### Status

[OK] **Completed**


## Session 10: T06 prepare-nlp-cmd 完成：dict identity seam + Legacy NER migration（契約 3 A 案 + 契約 5.1）

**Date**: 2026-08-14
**Task**: T06 prepare-nlp-cmd 完成：dict identity seam + Legacy NER migration（契約 3 A 案 + 契約 5.1）
**Branch**: `feat-v0.4.1`

### Summary

T06 全線落地：dict identity seam（resolve_ner_dict_state 唯一注入 API 四 consumer 閉合 + oracle 審查後抽純函數至 ledger.py）+ Legacy NER migration（sidecar index 值配對、fail-fast、manual review gate）+ T09 前置 groundwork 先行 commit。驗證：700 passed + 1 skipped + 40 subtests，ruff clean，diff-check clean。oracle 審查 PAUSE（不阻塞）：P1 CLI 接線記錄為後續項、P2 refactor offer 執行、P3 docstring 修正。spec 同步 flow-diagrams.md T06 DONE。

### Git Commits

| Hash | Message |
|------|---------|
| `1e9dab7` | (see git log) |
| `6218ffb` | (see git log) |

### Status

[OK] **Completed**


## Session 11: T08 fix-nlp 命令 + NER dict_tags 產出 pipeline（ora-1 修補輪 + high-entropy spec 重寫）

**Date**: 2026-08-15
**Task**: T08 fix-nlp 命令 + NER dict_tags 產出 pipeline（ora-1 修補輪 + high-entropy spec 重寫）
**Branch**: `feat-v0.4.1`

### Summary

T08 prepare-nlp-review 完成並 archive。內容：① fix-nlp 人工白名單命令（錨定消歧 segment+token index + 全書共享語境擴散，真書實錘美佳は 5 標 8 不標/杨辰同段 2 次）；② ora-1 高階審查修補輪（P1-1 _validate_fixes POS-only 硬限制 kind==pos、P1-2 anchor_token_index + --token-index + prompts 錨語、P2-1 book containment、P2-2 Text() markup 防護、P2-3 刪 _first_ngram_for_target + derive 不帶 comment + is_valid_ner_tag 公開、二輪 P1-a target slot 驗證、二輪 P1-b manual JSON 收斂至 ledger）；③ Phase 3.3 high-entropy spec 重寫（flow-diagrams 契約 3、T08 prd、meta design/implement、T06 prd）——主上原話 verbatim + 決策鏈 + 否決軌跡 + 代價 + 實錘出處，ora-1 語言認知學審查多輪通過；④ commit message 依語言認知學準則撰寫（git_commit_msg_1/2）。驗證：758 passed + 54 subtests、ruff clean、diff-check clean。

### Git Commits

| Hash | Message |
|------|---------|
| `f1e0b51` | (see git log) |

### Status

[OK] **Completed**


## Session 12: RD-7 架構 C + A2 JA NER 修正完成收尾（commit + archive + journal）

**Date**: 2026-08-16
**Task**: RD-7 架構 C + A2 JA NER 修正完成收尾（commit + archive + journal）
**Branch**: `feat-v0.4.1`

### Summary

收尾兩 task：① 08-11-prepare-nlp-loop（RD-7 架構 C 每 phase 模型 + 三通道白名單 + glossary set，bae5fb1 已 commit，spec/task 高熵重寫 + ora-1 語言認知學 review PASS）；② 08-16-ja-ner-a2-apply-nlp（fix-nlp 重造 --idx/--to/--tag + apply-nlp source replace 渲染 + reviewed A 案 + lexicon 四組，4560d0a + 5703afa commit）。本 session 補 A2 兩筆 commit（code/tests + spec/task）、驗證 793 passed + ruff 綠、archive 兩 task。

### Git Commits

| Hash | Message |
|------|---------|
| `4560d0a` | (see git log) |
| `5703afa` | (see git log) |
| `bae5fb1` | (see git log) |

### Status

[OK] **Completed**


## Session 13: fix-nlp partial 錨定（surface_offset + is_partial render-only）

**Date**: 2026-08-16
**Task**: fix-nlp partial 錨定（surface_offset + is_partial render-only）
**Branch**: `feat-v0.4.1`

### Summary

fix-nlp/apply-nlp 支援 join(tok)!=source 錯切段 partial 錨定：surface_offset（單一偏移取代 v1 begin/end）+ is_partial 旗標（render-only 判準=段級 join 錯切，非 offset>0，修型態3 regression + offset=0 漏判）+ entry identity (tokens, surface_offset) + 碰撞升級。真書エピローグ 4 段全錨定渲染。304 tests 綠，spec flow-diagrams.md 7 段式契約。

### Git Commits

| Hash | Message |
|------|---------|
| `7150cc8` | (see git log) |

### Status

[OK] **Completed**


## Session 14: token_eos 三態分流：ja→repo SENT_SPLIT regex、zh/en→HanLP EOS

**Date**: 2026-08-17
**Task**: token_eos 三態分流：ja→repo SENT_SPLIT regex、zh/en→HanLP EOS
**Branch**: `feat-v0.4.1`

### Summary

分析 nlp/*.json vs chapters/*.json 對齊品質：3642 段中 4.9% 前綴截斷（100% 段尾缺字，集中在 』!】☆ 等閉合標點與名詞尾字）；實錘根因 = HanLP MTL tok/fine 對段尾字元系統性吞字（7/9 案例，tok/pos/ner 一致缺尾、span 不越界、非管線 bug）；EOS 句分割模型 14/14 保真無此缺陷。主上裁示三態分流：token_eos auto=ja→repo _SENT_SPLIT regex、zh/en→HanLP EOS；yes=全語言 EOS；no=全語言 regex。實作：_uses_eos_model SSOT、_sentence_projection 雙路徑、D4 補查（regex 模式 sidecar 缺 sentences→重標補，analyzer_id byte 相容不重譯）。真書 regex 保真 3642/3642 100%（含 \u3000 247 段、… 935 段）。測試 124+914 passed、ruff 乾淨。spec 更新 flow-diagrams + layout-clues-reflow（三態分流契約 + MTL 吞字缺陷實錘）。

### Git Commits

| Hash | Message |
|------|---------|
| `77b6782` | (see git log) |
| `72200d1` | (see git log) |
| `78a3bcf` | (see git log) |

### Status

[OK] **Completed**


## Session 15: lexicon CLI 四組檢視 + book 彈性雙契約全 repo 統一

**Date**: 2026-08-17
**Task**: lexicon CLI 四組檢視 + book 彈性雙契約全 repo 統一
**Branch**: `feat-v0.4.1`

### Summary

lexicon --side new|reviewed 四組檢視取代 fix-nlp --list-new；主上 epub 檔名工作流實錘 → lexicon/fix-nlp/apply-nlp 三命令共用 _resolve_book_store_flexible 彈性雙契約（先目錄名、isfile fallback _runstore_for、路徑逃逸 Exit 2）；spec 三檔同步；932 passed + ruff green

### Git Commits

| Hash | Message |
|------|---------|
| `963d530` | (see git log) |
| `ea6cb53` | (see git log) |

### Status

[OK] **Completed**


## Session 16: 将语用翻译准则并入相关 prompt + 身份就地替换

**Date**: 2026-08-23
**Task**: 将语用翻译准则并入相关 prompt + 身份就地替换
**Branch**: `feat-v0.4.1`

### Summary

把 JA->TW 文学翻译语用准则（语义/语用/文学效果三层 + Translation-Loss 检测器 + 12 条 JA 专属机制）以多语言方式并入 10 个翻译 prompt：PRAGMATIC_FAITHFULNESS 常驻 + JA_PRAGMATIC 仅 src=ja 注入。身份扩展原误用前置块（f588117 回退），改为就地替换 16 处認知語言學教授为含源/标语用学、对比语言学、文学语感的列表。新增 spec backend/prompts-conventions.md 记录 render() 注入约定与 safe_substitute 不递归陷阱。

### Git Commits

| Hash | Message |
|------|---------|
| `dd42b9c` | (see git log) |
| `f588117` | (see git log) |
| `f402e46` | (see git log) |

### Status

[OK] **Completed**


## Session 17: rich-synthesis-redesign: 角色 rich 欄位結構化合成 + 單測修復

**Date**: 2026-08-23
**Task**: rich-synthesis-redesign: 角色 rich 欄位結構化合成 + 單測修復
**Branch**: `feat-v0.4.1`

### Summary

child2: vote_merge_character rich 欄位改結構化物件（sub_attrs/conflicts/evidence_refs），新增 _parse_rich_field/_validate_rich_struct/_rich_to_text，host 驗證/回退已知值、矛盾經 conflicts 記錄不靜態多數刪除；VOTE_MERGE_CHARACTER_SYSTEM 教結構化輸出+非獨立觀測約束；rich_bible_brief 走 _rich_to_text 向下兼容。另修 test_map_excludes_real_meta_chapters 指向本地 _All fixture（缺則 skip）。全綠 1115 passed。

### Git Commits

| Hash | Message |
|------|---------|
| `a5fb665` | (see git log) |
| `517fcd6` | (see git log) |
| `40eaec8` | (see git log) |
| `d285f1c` | (see git log) |

### Status

[OK] **Completed**


## Session 18: 潤色索引輸出契約 + 恢復路徑重構

**Date**: 2026-08-24
**Task**: 潤色索引輸出契約 + 恢復路徑重構
**Branch**: `feat-v0.4.1`

### Summary

實證定位 empty_polished_item 根因（模型合併相鄰段後補空串湊數）；polisher 輸出契約改帶索引對象 {"i","text"}，缺/重索引結構可測、亂序本地重排；刪除拆半恢復改整批糾偏重投真實2輪（修 depth 名實不符 bug）；oracle 對抗審查 + trellis-check 抓出越界索引漏網並修；1134 tests 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `dda4477` | (see git log) |
| `8bfd865` | (see git log) |

### Status

[OK] **Completed**


## Session 19: 潤色契約強化三部曲 + 採樣配置透傳

**Date**: 2026-08-25
**Task**: 潤色契約強化三部曲 + 採樣配置透傳
**Branch**: `feat-v0.4.1`

### Summary

①索引輸出契約({"i","text"})：缺/重索引結構可測、亂序本地重排，刪拆半改整批糾偏2輪。②empty_content 偵測：Qwen thinking 燒盡預算 content=0/stop 不再誤報 malformed_json，polisher 砍半重投一次。③float 整數索引寬容 + 分數索引/相鄰重複段(原文對齊)砍半恢復。④llm.sampling 配置透傳 vLLM：七參數範圍校驗、tier 逐鍵覆蓋、OpenAI 標準/vLLM 擴展分路、家族門禁 fail-fast；Qwen3.5 模型卡建議值入註釋。全程 oracle 對抗審查 + trellis-check 質檢，1167 tests 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `9201937` | (see git log) |
| `f5f20ab` | (see git log) |
| `64cb723` | (see git log) |
| `62865d6` | (see git log) |
| `3f80cfa` | (see git log) |
| `f50d1b3` | (see git log) |

### Status

[OK] **Completed**


## Session 20: polished 段級旗標 + 譯後獨立潤色遍

**Date**: 2026-08-25
**Task**: polished 段級旗標 + 譯後獨立潤色遍
**Branch**: `feat-v0.4.1`

### Summary

修復 translate 開 polish 時失敗丟譯文的 bug：翻譯/潤色徹底解耦——Segment 新增 polished 旗標（None=遺留段向後相容），翻譯只產 polished=false 譯文，章末獨立潤色遍按字元預算打包未潤色段逐子批送 LLM、成功翻旗增量落盤；子批失敗記 polish_deferred 不影響其他子批與章完成；run_polish 自動只補 false 段 + CLI --full 強制全章；質檢抓出並修復章末潤色後滾動上下文/術語歷史未同步的缺陷。1174 tests 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `ae1f122` | (see git log) |
| `6616ffe` | (see git log) |

### Status

[OK] **Completed**


## Session 21: Glossary 抽取端閘門前移：審查炸量根因 + R1-R4 修復

**Date**: 2026-08-26
**Task**: Glossary 抽取端閘門前移：審查炸量根因 + R1-R4 修復
**Branch**: `feat-v0.4.1`

### Summary

用戶回報 glossary-review 一本書炸出 1806 條、89% keep。第一性原則+對抗性審查定位根因：extract 端無閘門（無頻率/POS/type 門檻、字面命中只驗存在不驗術語、NLP 高頻名詞誘餌、type 幻覺 90+ 值、reviewer 偏 keep）。實施 R1 type 白名單 SSOT(TERM_TYPE_ORDER)+歸一化、R2 整句/超長結構拒收、R3 reviewer 預設 noise、R4v2 glossary 停用 NLP 注入。120 passed，ruff 綠，spec §1.8.4 收口契約。

### Git Commits

| Hash | Message |
|------|---------|
| `fd79b87` | (see git log) |
| `cdb9003` | (see git log) |

### Status

[OK] **Completed**


## Session 22: Glossary reviewer 缺 complete 重試修復

**Date**: 2026-08-26
**Task**: Glossary reviewer 缺 complete 重試修復
**Branch**: `feat-v0.4.1`

### Summary

fix: glossary_reviewer.review_terms 對 malformed_json/completion_marker_missing 重試最多3次，修復 --apply 整輪中止；response_not_object 確定性錯誤不重試。ruff 綠，113 tests passed。spec §4 錯誤矩陣補註。

### Git Commits

| Hash | Message |
|------|---------|
| `172fd92` | (see git log) |

### Status

[OK] **Completed**


## Session 23: Glossary 括號污染源清洗 A/C

**Date**: 2026-08-26
**Task**: Glossary 括號污染源清洗 A/C
**Branch**: `feat-v0.4.1`

### Summary

新增 split_parenthetical_source（store.py）：inner 命中源文才拆 xxx(yyy)→source=xxx+target=yyy。A 在 extract 前哨拆分；C 在 glossary-review --apply 對既有條目重鍵（保留 target/型別/別名/白名單）。另 reviewer 改 strong tier（05663e2）。ruff 綠，125 tests passed。

### Git Commits

| Hash | Message |
|------|---------|
| `8f25ea7` | (see git log) |

### Status

[OK] **Completed**


## Session 24: 術語抽取源頭重構：source 原形禁展開 + target 假名閘門

**Date**: 2026-08-26
**Task**: 術語抽取源頭重構：source 原形禁展開 + target 假名閘門
**Branch**: `feat-v0.4.1`

### Summary

診斷 glossary.db 事故（リモコン→テレビリモコン 等，112 條 conflict）：根因為抽取 prompt 無原形禁令＋CJK 子串閘放水＋PK 隔離。修復：store.py 新增 KEEP_JAPANESE_TYPES={'口癖'} 假名閘門與 _contains_kana（不含長音符）；prompts.py 三處抽取約束（source 字面原形 token、target 台灣繁體中文）；24 條新測試；存量抽樣 38/1806 會被拒收。check 階段發現 type 歸一化陷阱（物品/ITEM/TERM→術語）致白名單收窄為僅口癖，主上裁示接受、歸一化治理另開任務。spec §11 落檔。Deferred：type 歸一化、superstring 歸併、存量清洗、reviewer agent_fallback 協議修復。

### Git Commits

| Hash | Message |
|------|---------|
| `6f8da84` | (see git log) |
| `f946828` | (see git log) |

### Status

[OK] **Completed**


## Session 25: 術語契約 v2：type 拆分 + 語言對規則引擎 + 人機分工

**Date**: 2026-08-28
**Task**: 術語契約 v2：type 拆分 + 語言對規則引擎 + 人機分工
**Branch**: `feat-v0.4.1`

### Summary

glossary 契約 v2 落地：①type/type_secondary 拆分 + _normalize_term_type SSOT；②語言對規則引擎（LanguagePairRules/validate_target_for_pair）取代 salvage 拆段——只驗證不改寫，7 條 state 實證污染全 reject；③glossary-set/glossary-refine CLI + source_only 空 target 人機分工；④LLM reviewer 移除改 review_term_verdict 規則判定；⑤$target_rules 注入 4 生產者模板；⑥oracle 雙軸審查後修 F3 spec 同步 + F4 反向依賴（structural predicate 移入 store）。spec 新增 §1.8.4.7 + prompts §6。驗證：ruff clean、pytest 1236 passed/12 skipped。

### Git Commits

| Hash | Message |
|------|---------|
| `702c388` | (see git log) |
| `292f1f0` | (see git log) |
| `e99dd67` | (see git log) |

### Status

[OK] **Completed**


## Session 26: 修復語言對鍵正規化與書級雙語政策

**Date**: 2026-08-28
**Task**: 修復語言對鍵正規化與書級雙語政策
**Branch**: `feat-v0.4.1`

### Summary

診斷 v6 analysis.json 全日文：pair 鍵底線/連字號錯位致 target 閘靜默失效 + $target_rules 渲染 fallback + 雙語政策只在 user 尾端被日文樣章淹沒。修復：get_pair_rules 通用鍵正規化（7 呼叫點）、_target_rules_text 改 langprofile label 生成、ANALYZER_SYSTEM 補接政策。pytest 1236 passed。另完成 v5/v6 逐章分析比對、JP target 清空（27+40 條）、ch3/4/5/10/14 空 terms 診斷（一次性模型行為，v6 未再現）。

### Git Commits

| Hash | Message |
|------|---------|
| `8a2bb2c` | (see git log) |

### Status

[OK] **Completed**


## Session 27: tier 語義重定義與三組 sampling 分工

**Date**: 2026-08-28
**Task**: tier 語義重定義與三組 sampling 分工
**Branch**: `feat-v0.4.1`

### Summary

G1 生成=strong(temp1.0 模型卡)/G2 判斷=cheap(temp0.5)/G3 機械=fast(no thinking,temp0.3)。code 重歸屬 9 處；review_agent_tier→cheap 使 review-fix 自動落 fast；translator 查證已落 strong、glossary Refiner 本寫死 fast（PRD 假設修正）。首跑 0.3 觸發 12/15 章 EmptyContentError（_ask_json 靜默吞掉）→ 加 llm_ask_fallback 回退遙測 + cheap 上調 0.5（主上二次裁決）。pytest 1246 passed；spec §8 tier 語義 SSOT。

### Git Commits

| Hash | Message |
|------|---------|
| `c02276c` | (see git log) |

### Status

[OK] **Completed**


## Session 28: 術語 type 指南 + 燒盡二輪修復

**Date**: 2026-08-29
**Task**: 術語 type 指南 + 燒盡二輪修復
**Branch**: `feat-v0.4.1`

### Summary

_TERM_TYPE_GUIDE 26 類型描述注入三模板（虛構產物→SETTING）；EmptyContentError 二輪修復：cheap effort low + analyzer 對半重投（8000→4000）。遙測實證 0.3/0.5 各燒 12/15、9/15 章；type guide 落地 00:01 晚於成功章分析（23:12-23:50 pre-guide），type 分佈評估待 post-guide 資料。pytest 1257 passed。

### Git Commits

| Hash | Message |
|------|---------|
| `HEAD` | (see git log) |

### Status

[OK] **Completed**


## Session 29: 調校 analyzer 術語收錄準則：裁決需求測試

**Date**: 2026-08-29
**Task**: 調校 analyzer 術語收錄準則：裁決需求測試
**Branch**: `feat-v0.4.1`

### Summary

診斷 v5_bad term.json ch4 噪音（21 條中 8 條日常詞）與漏抓（はうあーゆー/ヤマトナデシコ 誤譯）。改 prompts.py 三常數：ANALYZER_CHAPTER_SYSTEM terms 任務框改收錄/排除準則（收錄測試=譯者是否需裁決，非罕見度；必收新增音寫外語/易誤判人名文化套語/變形發音模式）、_ANALYZER_ENTITY_FIELDS note 欄加音寫還原要求、_ANALYZER_FILL_RULE 加寧缺毋濫。spec 記 glossary-guidelines §14。pytest 1257 passed、ruff 乾淨。待驗：重跑 ch4 逐章分析驗證。

### Git Commits

| Hash | Message |
|------|---------|
| `4fa3f2a` | (see git log) |
| `7b2e576` | (see git log) |
| `a5b68c2` | (see git log) |

### Status

[OK] **Completed**


## Session 30: Merge v0.4 add-on commands into v0.5 workflow

**Date**: 2026-08-30
**Task**: Merge v0.4 add-on commands into v0.5 workflow
**Branch**: `my-v0.5.1`

### Summary

Brainstorm（geju/goudi）+ 規劃（prd/design/implement）→ 實作：A 修 report KeyError；B1 review 遷 ReviewService 純路徑；B2 新建 PolishService；B3 新建 UnderstandingService 遷 style layer 22 方法。全套件 1301/77/12 baseline 持平。Oracle 複審駁回 glossary 全量注入誤報（chapter 級裁剪）。trellis-update-spec 捕捉 PolishService/UnderstandingService/ReviewService 契約。

### Git Commits

| Hash | Message |
|------|---------|
| `0f17f9a` | (see git log) |
| `453c81c` | (see git log) |
| `a74043b` | (see git log) |

### Status

[OK] **Completed**


## Session 31: Runtime vs Orchestrator Unify — P0/P1 修復與 spec 更新

**Date**: 2026-08-31
**Task**: Runtime vs Orchestrator Unify — P0/P1 修復與 spec 更新
**Branch**: `my-v0.5.1`

### Summary

修復 oracle 審查 P0/P1：GlossaryStore 無副作用、review loop 續跑邏輯、schema→json_mode 契約、chat_template 能力閘、SRT 路由、PolishService 行為測試；更新 5 個 backend spec 文件。1354 passed / 0 failed。

### Git Commits

| Hash | Message |
|------|---------|
| `355e23c` | (see git log) |
| `3264f39` | (see git log) |
| `07996c5` | (see git log) |
| `cf6467b` | (see git log) |
| `971de2d` | (see git log) |
| `e1de7e3` | (see git log) |

### Status

[OK] **Completed**


## Session 32: P2/P3 修復 + orchestrator 薄協調器瘦身

**Date**: 2026-08-31
**Task**: P2/P3 修復 + orchestrator 薄協調器瘦身
**Branch**: `my-v0.5.1`

### Summary

修復 oracle P2/P3 發現（config 淺拷貝、重複 warning、未用參數、死碼、gitignore）；orchestrator.py 924→501 行（領域邏輯下推 PreparationService/TranslationService）；測試 mock patch 目標跟隨新 owner；spec 捕捉 orchestrator-architecture.md 薄協調器架構契約。1354 tests 全綠，ruff 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `6c7aa17` | (see git log) |
| `c6f0911` | (see git log) |

### Status

[OK] **Completed**


## Session 33: prepare 逐章分析 wave 並行 + 全命令並行審查

**Date**: 2026-08-31
**Task**: prepare 逐章分析 wave 並行 + 全命令並行審查
**Branch**: `my-v0.5.1`

### Summary

實作 _map_chapter_evidence wave 並行（chapter_analysis_concurrency 預設4，wave 內 digest+analyze 線程池，wave 末主線程 reconcile）；補 wave 並行測試（含 concurrency=1 逐章回饋 byte-identical）；產出 4 命令並行審查報告；spec 補 wave 並行契約（事件確定性 + reconcile 失敗 propagate）。

### Git Commits

| Hash | Message |
|------|---------|
| `986d70b` | (see git log) |
| `9dc27f3` | (see git log) |

### Status

[OK] **Completed**


## Session 34: config chapter_analysis_concurrency + v0.4 新命令文檔 + spec 同步

**Date**: 2026-08-31
**Task**: config chapter_analysis_concurrency + v0.4 新命令文檔 + spec 同步
**Branch**: `my-v0.5.1`

### Summary

config.yaml 加 chapter_analysis_concurrency；docs en/zh 補 v0.4 NLP/術語庫/canonical 命令文檔；代碼 spec 校驗已同步 + subagent-reconciliation 加 2026-08-31 fixer 未落盤案例

### Git Commits

| Hash | Message |
|------|---------|
| `7082edf` | (see git log) |
| `042046d` | (see git log) |

### Status

[OK] **Completed**


## Session 35: Analyzer 分析狀態化 + understand 命令 + MD5 遷移 + P0-P2 修復

**Date**: 2026-09-01
**Task**: Analyzer 分析狀態化 + understand 命令 + MD5 遷移 + P0-P2 修復
**Branch**: `my-v0.5.1`

### Summary

08-31-analyzer-state-recovery：逐章分析結果狀態機 + 有界恢復 + 單一 MD5 action_fingerprint（含 LLM profile）+ understand 命令 + 全倉 SHA-256→MD5 遷移 + Oracle 接受項 P0-P2 修復；全量測試 1374 通過 + ruff 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `4c85d66` | (see git log) |
| `71f2392` | (see git log) |
| `8f72ff1` | (see git log) |

### Status

[OK] **Completed**


## Session 36: 09-01 log-final-analyze-traffic / prompt JSON 白名单 + 全域 I/O 日志

**Date**: 2026-09-01
**Task**: 09-01 log-final-analyze-traffic / prompt JSON 白名单 + 全域 I/O 日志
**Branch**: `my-v0.5.1`

### Summary

fix(prompts)移$ target_rules出JSON+守卫；feat(llm)模板方法双日志+ SrtRunStore + config透传；analyzer白名单10键SSOT丢","/""";

### Git Commits

| Hash | Message |
|------|---------|
| `af7b9ee` | (see git log) |
| `0ac9c8a` | (see git log) |
| `f580f9c` | (see git log) |
| `c96139a` | (see git log) |

### Status

[OK] **Completed**


## Session 37: 分析提示詞重構 C1：V0.5 回退收口 + content_rating 白名單修復

**Date**: 2026-09-02
**Task**: 分析提示詞重構 C1：V0.5 回退收口 + content_rating 白名單修復
**Branch**: `my-v0.5.1`

### Summary

審查 llm_prompts.jsonl 審計發現 Analyzer prompt 補丁沉積病灶（A1-A6）；C1 四段骨架重構實測未提升品質且疊加 vLLM xgrammar disable_any_whitespace 旗標退化（{"": ""} 三連退化，三輪 bisect 誤歸因後定位雙根因）。主上裁決：分析模板全量回退 V0.5（byte-identical 對齊晨跑實證形狀），C1 設計 PARKED（備份存 task research/rollback-backup）。保留真修復：content_rating 白名單 10→11 鍵（rich_bible_brief 消費端斷糧）+ CHAPTER_DIGEST :999 persona 重複修復。spec §8 白名單更新 + §9 雙根因教訓與排查紀律（server 環境先於 prompt 文本、bisect 須凍結 server 環境）。全測試 1393 passed；主上實證 analysis.json 首次全量成功。C2（merge by subkey）prd 已備未啟動。

### Git Commits

| Hash | Message |
|------|---------|
| `40fc5e7` | (see git log) |
| `7994634` | (see git log) |
| `cbc89b1` | (see git log) |
| `8d7a265` | (see git log) |

### Status

[OK] **Completed**


## Session 38: 審查 book scope 分析流程 + F1/F2/F3 修正落地

**Date**: 2026-09-02
**Task**: 審查 book scope 分析流程 + F1/F2/F3 修正落地
**Branch**: `my-v0.5.1`

### Summary

審查 prepare/book-scope/chapter-scope 三條 no-content 跳過 lane：F1 sample_text 改用 _is_meta_chapter SSOT（廢 len>200）；F2 digest 缺失章 digest-only 回填（零 analyze、不破冪等契約）；F3 CLI prepare 報數分母排除 meta 章。spec §12 落 chapter-bible-reconcile。新增 tests/test_scope_skip_consistency.py 6 測試；pytest 1397 passed（2 個 pre-existing 失敗 test_term_type_guide 與本任務無關）+ ruff 全綠。

### Git Commits

| Hash | Message |
|------|---------|
| `dff0977` | (see git log) |
| `179e2bb` | (see git log) |
| `103da20` | (see git log) |

### Status

[OK] **Completed**


## Session 39: nlp-util grep 顯示對應譯文

**Date**: 2026-09-02
**Task**: nlp-util grep 顯示對應譯文
**Branch**: `my-v0.5.1`

### Summary

nlp-util --grep/--pos 命中段加譯文行（_nlp_get_cached_translation 章快取，譯文行 Text 包裝，缺檔靜默跳過，3 例單測 25 passed，spec flow-diagrams 更新）

### Git Commits

| Hash | Message |
|------|---------|
| `04d7304` | (see git log) |

### Status

[OK] **Completed**


## Session 40: glossary manual review loop：oracle 審查 + 3 項修復 + spec/usage 更新

**Date**: 2026-09-03
**Task**: glossary manual review loop：oracle 審查 + 3 項修復 + spec/usage 更新
**Branch**: `my-v0.5.1`

### Summary

委派 @oracle 對 09-02 glossary manual review loop 做第一性/對抗性架構審查（9 項 file:line 證據）。Senior 二審依「空想錯誤不參與決策」用 state 真實語料驗證：接受 #1 manual override 顯式覆寫、#2 --idx 存在性早退、#8 help 文案；拒絕 #3/#4/#5/#6/#7（無 state 實例）。@fixer 實作 3 項修復 + 2 條單元測試（manual override replaces target / --idx 不存在→Exit 2）。更新 spec §15（顯式覆寫 design decision + --idx 早退）與 usage.md 5 步閉環用法。Commit 拆 4 個（fix/spec/config/usage），archive parent + 6 子任務。

### Git Commits

| Hash | Message |
|------|---------|
| `f34af38` | (see git log) |
| `e8c7b53` | (see git log) |
| `8372736` | (see git log) |
| `9ee336e` | (see git log) |

### Status

[OK] **Completed**


## Session 41: NER 記錄指南：fix-all→fix + 刪 fix_nlp + X-NER glossary type + P1 元資料刷新 + grep_count

**Date**: 2026-09-04
**Task**: NER 記錄指南：fix-all→fix + 刪 fix_nlp + X-NER glossary type + P1 元資料刷新 + grep_count
**Branch**: `my-v0.5.1`

### Summary

nlp fix-all 重命名為 nlp fix、刪 fix_nlp、X-NER 渲染改 glossary type 屬性、P1 重跑刷新既有 entry metadata、glossary export CSV 加 grep_count 欄 + 預設降序

### Git Commits

| Hash | Message |
|------|---------|
| `9086ad1` | (see git log) |
| `dd6c6c9` | (see git log) |
| `39cc8ce` | (see git log) |

### Status

[OK] **Completed**


## Session 42: 新增 FOREIGN_LANG 外國語抽取類型

**Date**: 2026-09-04
**Task**: 新增 FOREIGN_LANG 外國語抽取類型
**Branch**: `my-v0.5.1`

### Summary

glossary 白名單 26→27 加 FOREIGN_LANG；_TERM_TYPE_GUIDE 補齊 27 類；extractor 加外國語單獨抽取段（原文直出+片假名轉寫，標原文語言+原字，target 掛書級風格簡報 content_rating/genre/tone/style_guide，收錄門檻=裁決需求）；render() 複用既有 style 簡報漏斗（YAGNI，不新增獨立變數）；spec §1.8.4.1 記入可執行契約。驗證：ruff 綠、防漂移 8/8、glossary 166 過（1 既有紅燈 test_full_closed_loop 基線也紅）。

### Git Commits

| Hash | Message |
|------|---------|
| `0fd0bd6` | (see git log) |
| `9f00381` | (see git log) |

### Status

[OK] **Completed**


## Session 43: NLP annotated digest downstream consume

**Date**: 2026-09-04
**Task**: NLP annotated digest downstream consume
**Branch**: `my-v0.5.1`

### Summary

nlp fix 渲染 X-NER 後 translation/polish/review 統一消費 eff，v2 雙欄結構戳記只+N續跑；qa 無 source 槽列不做

### Git Commits

| Hash | Message |
|------|---------|
| `af73556` | (see git log) |
| `d371e43` | (see git log) |

### Status

[OK] **Completed**


## Session 44: Character pragmatics dialog attribution

**Date**: 2026-09-05
**Task**: Character pragmatics dialog attribution
**Branch**: `my-v0.5.1`

### Summary

Implemented character pragmatics schema, dialog attribution, speech fix CLI, prompt injection, QA warnings, glossary speech-marker stoplist, state cleanup, full trellis-check validation, and backend spec updates.

### Git Commits

| Hash | Message |
|------|---------|
| `ed8ee60` | (see git log) |
| `353a409` | (see git log) |

### Status

[OK] **Completed**


## Session 45: speech-marker SSOT merge

**Date**: 2026-09-05
**Task**: speech-marker SSOT merge
**Branch**: `my-v0.5.1`

### Summary

Merged store/understanding pronoun lists into store.py union SSOT (Q1-A) with dual predicates; 123 tests green, ruff green; 3 work commits

### Git Commits

| Hash | Message |
|------|---------|
| `742e467` | (see git log) |
| `5cb164c` | (see git log) |
| `d26cd20` | (see git log) |

### Status

[OK] **Completed**


## Session 46: Unify chapter pre-scan into 2-req (digest folded into analyzer)

**Date**: 2026-09-06
**Task**: Unify chapter pre-scan into 2-req (digest folded into analyzer)
**Branch**: `my-v0.5.1`

### Summary

Pilot PASS then pipeline migration: digest merged into analyzer JSON (1 logic req/ch), dialog kept separate (whitelist defense), spec section 13, 1519 passed with 3 pre-existing failures

### Git Commits

| Hash | Message |
|------|---------|
| `2a18c08` | (see git log) |
| `6559b85` | (see git log) |
| `da0f609` | (see git log) |

### Status

[OK] **Completed**


## Session 47: glossary-dump-trim rework: full-field export

**Date**: 2026-09-06
**Task**: glossary-dump-trim rework: full-field export
**Branch**: `my-v0.5.1`

### Summary

First-pass trim revoked for entropy loss; render_glossary now exports all nlp-fix fields without type gating plus conflict-only marker; terms_active rowid kept; spec §16 added; title scope split to child task

### Git Commits

| Hash | Message |
|------|---------|
| `697b485` | (see git log) |
| `a0115e2` | (see git log) |

### Status

[OK] **Completed**


## Session 48: known_context身份映射蒸餾+B檔重跑

**Date**: 2026-09-06
**Task**: known_context身份映射蒸餾+B檔重跑
**Branch**: `my-v0.5.1`

### Summary

render只留身份映射去gender+空跳過；ch6/11/14/15掉失角色逐字回歸稀釋實錘；oracle SHIP；spec§14；title-scope pending封存P-Q1/P-Q2+design

### Git Commits

| Hash | Message |
|------|---------|
| `4a42f3d` | (see git log) |
| `e1910e5` | (see git log) |
| `4e7a22b` | (see git log) |

### Status

[OK] **Completed**


## Session 49: translator-rich-dedup 章索引去重

**Date**: 2026-09-07
**Task**: translator-rich-dedup 章索引去重
**Branch**: `my-v0.5.1`

### Summary

章級四信號角色索引永不空+count≤3直通；批級說話人rich+lock去重，note全域一次；oracle審查4MAJOR中2擋merge已修、控制字元駁回、spec重複段另案；1540 passed

### Git Commits

| Hash | Message |
|------|---------|
| `97d9549` | (see git log) |

### Status

[OK] **Completed**


## Session 50: speaker-null-fix: 灰區三分 তিনি方案A + zh引號候選

**Date**: 2026-09-07
**Task**: speaker-null-fix: 灰區三分 তিনি方案A + zh引號候選
**Branch**: `my-v0.5.1`

### Summary

實證 speaker null（log 14.5%/落盤 21%）；ch2:7 術語引用與 ch2:13/14 廣播續段定為灰區；方案A non_dialog 跳寫＋zh引號入候選；28 pytest 綠；spec §11 入庫

### Git Commits

| Hash | Message |
|------|---------|
| `df2b48d` | (see git log) |
| `4aeff11` | (see git log) |
| `eced8b8` | (see git log) |

### Status

[OK] **Completed**


## Session 51: term-target-picker: JA picker + wiring + pick-names

**Date**: 2026-09-07
**Task**: term-target-picker: JA picker + wiring + pick-names
**Branch**: `my-v0.5.1`

### Summary

09-07-term-target-picker slice-1 done: lookup_names_ja + picker + extractor hook + translation wiring + prompts + glossary pick-names (dry-run default, --apply only); 33 tests green, glossary 183 green, ruff clean. Deferred slices: lookup_names_en, translator-side check wiring, compositional generator, conflict-rerun zero-write decision, unknown-gender m-page, negative-cache TTL.

### Git Commits

| Hash | Message |
|------|---------|
| `82f04c0e659b3e4e9bf4bd6c23f1265033d047d1` | (see git log) |
| `c8e3a54348a214fa20c127399433577ea459e61d` | (see git log) |
| `e9a854c87083ade3066b3f4698193f5624240589` | (see git log) |

### Status

[OK] **Completed**


## Session 52: understand 三步開關＋X-NER雙軌

**Date**: 2026-09-07
**Task**: understand 三步開關＋X-NER雙軌
**Branch**: `my-v0.5.1`

### Summary

understand 新增 --extract/--no-extract --dialog/--no-dialog --reduce/--no-reduce（全關 exit 2）；build() 分支＋skip 事件；LLM 輸入切 eff、校驗留原文、指紋用 eff 窗口；Oracle P2 進度條縮排回歸已修；spec §15＋中英 usage；ruff 綠、1580 tests 綠（3 pre-existing 失敗）。

### Git Commits

| Hash | Message |
|------|---------|
| `b6c81d8` | (see git log) |
| `e57cfa4` | (see git log) |

### Status

[OK] **Completed**


## Session 53: nlp-fix export/import commands

**Date**: 2026-09-08
**Task**: nlp-fix export/import commands
**Branch**: `my-v0.5.1`

### Summary

glossary import logic moved to nlp-fix export/import (pack with idx, same-book replay, --candidate cross-book term merge); glossary import kept as deprecated shim; glossary export untouched. oracle review adjudicated: no blockers, follow-ups deferred (shim regression test, drop thin wrappers).

### Git Commits

| Hash | Message |
|------|---------|
| `577c467` | (see git log) |
| `c7e05c1` | (see git log) |

### Status

[OK] **Completed**


## Session 54: 统一 nlp-util --grep 与 nlp-fix fix 的 occurrence 渲染与索引契约

**Date**: 2026-09-11
**Task**: 统一 nlp-util --grep 与 nlp-fix fix 的 occurrence 渲染与索引契约
**Branch**: `my-v0.5.1`

### Summary

修复三处确认真问题：nlp-fix fix 选号清单显示譯文+完整 morph；索引统一为 ch:seg:occ 且 --idx 接受冒号与斜杠；nlp-util --grep 改为每匹配渲染并复用共享渲染器 _nlp_render_occurrence。ruff 绿、NLP 测试全绿。已记 spec 索引契约。

### Git Commits

| Hash | Message |
|------|---------|
| `5544629` | (see git log) |
| `0aeb026` | (see git log) |

### Status

[OK] **Completed**


## Session 55: nlp-refactor: NLP 命令邏輯搬遷 nlp/util.py（SSOT）+ spec

**Date**: 2026-09-12
**Task**: nlp-refactor: NLP 命令邏輯搬遷 nlp/util.py（SSOT）+ spec
**Branch**: `my-v0.5.1`

### Summary

將 NLP 顯示/掃描/錨點/occurrence 邏輯自 cli.py 搬遷至 trans_novel/nlp/util.py（12 公開符號 SSOT）；cli.py 的 nlp-util/nlp-grep/nlp-fix 削為純 Typer wrapper；TDD 先寫 tests/test_nlp_util.py（38 seam 測試 red→green）；全量 NLP 回歸 520 passed, 8 skipped；ruff 全綠；spec directory-structure.md 補 7 節 code-spec（signatures/contracts/tests/wrong-correct）。

### Git Commits

| Hash | Message |
|------|---------|
| `bc34763` | (see git log) |
| `c3f8e33` | (see git log) |

### Status

[OK] **Completed**


## Session 56: Speaker voiceprint maximal payload

**Date**: 2026-09-16
**Task**: Speaker voiceprint maximal payload
**Branch**: `my-v0.5.1`

### Summary

Dialog attribution names-only→maximal (roster+X-NER+digest/synopsis+preflight); geju→goudi→code-review→round2; check green; deferred: understanding threading+new tests pending 09-12 merge, A/B proof unrun

### Git Commits

| Hash | Message |
|------|---------|
| `e47af50` | (see git log) |
| `7990dff` | (see git log) |

### Status

[OK] **Completed**


## Session 57: analysis.json character SSOT

**Date**: 2026-09-16
**Task**: analysis.json character SSOT
**Branch**: `my-v0.5.1`

### Summary

Moved character identity SSOT to analysis.json, added character commands, migrated nlp-fix/understanding/export/docs/tests, archived task.

### Git Commits

| Hash | Message |
|------|---------|
| `bdbe96b` | (see git log) |

### Status

[OK] **Completed**


## Session 58: character conflicts 回 canonical.json

**Date**: 2026-09-17
**Task**: character conflicts 回 canonical.json
**Branch**: `my-v0.5.1`

### Summary

角色 vote 冲突落点由 analysis.json 迁回 canonical.json，去重键(canonical,key)，先save_canonical后save_analysis，analysis删键；64 vote测试绿，全套件1744 passed

### Git Commits

| Hash | Message |
|------|---------|
| `b84255d` | (see git log) |

### Status

[OK] **Completed**


## Session 59: Fix merge reading/source-surface boundary

**Date**: 2026-09-17
**Task**: Fix merge reading/source-surface boundary
**Branch**: `my-v0.5.1`

### Summary

Found root cause of kana pollution in character merge prompts using latest state evidence; separated canonical reading metadata from pragmatics source-surface evidence, added merge reading validation and honorific stripping, updated prompt conventions spec, validated ruff/py_compile/glossary tests.

### Git Commits

| Hash | Message |
|------|---------|
| `c5c1c43` | (see git log) |

### Status

[OK] **Completed**


## Session 60: nlp-fix alias蓋target與--no-db身份合併修復

**Date**: 2026-09-19
**Task**: nlp-fix alias蓋target與--no-db身份合併修復
**Branch**: `my-v0.5.1`

### Summary

修attach以alias target覆寫master、--no-db仍全域合併身份、merge自別名；check全綠；手動還原真書state target與DB aliases

### Git Commits

| Hash | Message |
|------|---------|
| `7524887` | (see git log) |
| `2be8ddc` | (see git log) |

### Status

[OK] **Completed**


## Session 61: Review Workbench雙面板＋refine前文B-for-all

**Date**: 2026-09-19
**Task**: Review Workbench雙面板＋refine前文B-for-all
**Branch**: `my-v0.5.1`

### Summary

頂層web命令＋glossary審查端點＋前端雙面板＋Oracle5修＋refine出現文脈/strong/審計/B-for-all；驗證全綠

### Git Commits

| Hash | Message |
|------|---------|
| `f4289dd` | (see git log) |
| `2cb1f1f` | (see git log) |
| `aa148c1` | (see git log) |
| `cf0c3fc` | (see git log) |
| `06f4ec2` | (see git log) |
| `dcbf7e5` | (see git log) |

### Status

[OK] **Completed**


## Session 62: Glossary surface target prompts

**Date**: 2026-09-20
**Task**: Glossary surface target prompts
**Branch**: `my-v0.5.1`

### Summary

Two-lane glossary target model: surface-PK targets like OL小姐～ preserve honorific prosody; canonical identity stays with understanding/character merge

### Git Commits

| Hash | Message |
|------|---------|
| `c6bbcf6` | (see git log) |

### Status

[OK] **Completed**


## Session 63: Dialog TERM bulk assign: filter-select-apply + R6/R7/R8/R8b/R9

**Date**: 2026-09-20
**Task**: Dialog TERM bulk assign: filter-select-apply + R6/R7/R8/R8b/R9
**Branch**: `my-v0.5.1`

### Summary

BulkAssignBar TERM regex filter with select-all/character-dropdown/apply; fixed real 409 trap with refresh-keep-dirty; skip-hide confirmed/assigned with union K/J counts. vitest 51/51, tsc clean, pytest 37.

### Git Commits

| Hash | Message |
|------|---------|
| `213e352` | (see git log) |
| `3bc5a78` | (see git log) |

### Status

[OK] **Completed**


## Session 64: frontend 0.0.0.0绑定与iPad RWD重构

**Date**: 2026-09-20
**Task**: frontend 0.0.0.0绑定与iPad RWD重构
**Branch**: `my-v0.5.1`

### Summary

web --host/--port(4569 fixed) + Tailscale URLs; iPad/iPhone RWD shell (lg+drawer, dvh, 44px); oracle review 1 accept 1 reject; 44 pytest + 51 vitest green

### Git Commits

| Hash | Message |
|------|---------|
| `79ea15a` | (see git log) |
| `2e02cf5` | (see git log) |
| `ebe5637` | (see git log) |
| `6b45068` | (see git log) |
| `ea71d8a` | (see git log) |
| `fbc22ea` | (see git log) |
| `0e143fb` | (see git log) |

### Status

[OK] **Completed**


## Session 65: Term review grid workbench

**Date**: 2026-09-22
**Task**: Term review grid workbench
**Branch**: `my-v0.5.1`

### Summary

Card to editable grid (source/type/gender + grep_count default sort), 27vh occurrence HV table with select-all, full-width action panel; oracle review KEEP fixes (no_db scope, stale guard, blur compare); 64/64 vitest + tsc clean; spec speech-web §12

### Git Commits

| Hash | Message |
|------|---------|
| `bf15ee1` | (see git log) |
| `1ef33e6` | (see git log) |

### Status

[OK] **Completed**


## Session 66: Grid stability CSV counts + retire

**Date**: 2026-09-23
**Task**: Grid stability CSV counts + retire
**Branch**: `my-v0.5.1`

### Summary

Frozen grid order (no reorder under user), CSV batch grep counts, ok+unconfirmed default filter, POST retire + row button + 6 tests; pytest 54, vitest 68, tsc/ruff clean; spec speech-web count/retire contracts

### Git Commits

| Hash | Message |
|------|---------|
| `172101c` | (see git log) |
| `ca94076` | (see git log) |
| `c173bb2` | (see git log) |

### Status

[OK] **Completed**


## Session 67: dialog-review iPad docked layout

**Date**: 2026-09-25
**Task**: dialog-review iPad docked layout
**Branch**: `my-v0.5.1`

### Summary

Kill modal drawer, md(768px) docked dual-pane, 80dvh root budget, A2UI SSOT saved as frontend spec; typecheck/test/build green, iPad device matrix left for real-device verify

### Git Commits

| Hash | Message |
|------|---------|
| `0f9daae` | (see git log) |
| `39463bc` | (see git log) |

### Status

[OK] **Completed**


## Session 68: 對話審查三項UI優化

**Date**: 2026-09-26
**Task**: 對話審查三項UI優化
**Branch**: `my-v0.5.1`

### Summary

建議區跳Tab、角色下拉1-9數字快選、保存後回焦；疊建議鏈地基一起提交；隔離驗證tsc+85 tests全綠

### Git Commits

| Hash | Message |
|------|---------|
| `2474ecb` | (see git log) |
| `59c2394` | (see git log) |

### Status

[OK] **Completed**


## Session 69: MISC雜角下拉+建議排除

**Date**: 2026-09-26
**Task**: MISC雜角下拉+建議排除
**Branch**: `my-v0.5.1`

### Summary

行內/Bulk/Filter下拉加MISC虛擬項，後端assign/confirm放行，classifier rules/dump/suggestions全排除MISC；spec §14入庫

### Git Commits

| Hash | Message |
|------|---------|
| `ff8fb85` | (see git log) |
| `391b493` | (see git log) |

### Status

[OK] **Completed**


## Session 70: punct 邊界＋PUCT SSOT＋oracle 複審收尾

**Date**: 2026-09-27
**Task**: punct 邊界＋PUCT SSOT＋oracle 複審收尾
**Branch**: `my-v0.5.1`

### Summary

punct-boundary direct change（同 span 同句、強終止符分句、『』零授權）＋PUCT SSOT（_PUCT_TERM_CORE 唯一字面、_expand_punct、巢狀 dump）上線，106 測全綠 LOSS=0；code 由 sibling ff8fb85 混合入庫，spec 單筆 e8e4579；逐章 roster harness 證實產品口徑零增益，pair 家族 stop；oracle 初審＋複審＋dump 冗餘審計三輪 senior 過濾（標註派）；空想錯誤不決策

### Git Commits

| Hash | Message |
|------|---------|
| `e8e4579` | (see git log) |

### Status

[OK] **Completed**


## Session 71: Apriori 重構＋oracle 四輪評審＋prompt 落地

**Date**: 2026-09-27
**Task**: Apriori 重構＋oracle 四輪評審＋prompt 落地
**Branch**: `my-v0.5.1`

### Summary

通用 Apriori core＋口頭禪／序列重構（116 passed）；逐章對帳 Δ=0 stop 維持；oracle 四輪評審（dump 冗餘／算法適配／槽位擴張／prompt 精修）；prompts.py 4 行證據措辭；spec §15＋research 白話版結案

### Git Commits

| Hash | Message |
|------|---------|
| `ba50549` | (see git log) |
| `f530dc3` | (see git log) |
| `7449936` | (see git log) |
| `f55186a` | (see git log) |
| `80b3ef9` | (see git log) |

### Status

[OK] **Completed**


## Session 72: 术语研议refine apply修复

**Date**: 2026-09-27
**Task**: 术语研议refine apply修复
**Branch**: `my-v0.5.1`

### Summary

note双轨≤64截断+note_truncated，note_only次按钮，ValueError→400，前端stale/冲突流程；ruff/pytest/tsc/vitest绿

### Git Commits

| Hash | Message |
|------|---------|
| `6e7964f` | (see git log) |
| `5d46933` | (see git log) |
| `cd49707` | (see git log) |

### Status

[OK] **Completed**


## Session 73: 术语研议missing_orig_spelling修复与web错误日志

**Date**: 2026-09-28
**Task**: 术语研议missing_orig_spelling修复与web错误日志
**Branch**: `my-v0.5.1`

### Summary

apply继承FOREIGN_LANG而LLM note缺原語致400，apply侧合并既有原語前置；refine双handler失败记web_error进events.jsonl，错误包带code/log_ts，前端错误条可追溯；spec+ A2UI契约同步

### Git Commits

| Hash | Message |
|------|---------|
| `7a0ace4` | (see git log) |
| `d1831bb` | (see git log) |
| `2b2ee69` | (see git log) |
| `e7bf206` | (see git log) |

### Status

[OK] **Completed**


## Session 74: 術語審查狀態機三步解耦

**Date**: 2026-10-02
**Task**: 術語審查狀態機三步解耦
**Branch**: `my-v0.5.1`

### Summary

保存／裁決／確認解耦：後端 keep 副作用拆除＋confirm/unconfirm 端點＋未決投影，前端 toolbar 選中詞狀態機＋預設待裁決可見；oracle 複審 9 項接受修復，實書 51 詞正規化；後端 181＋前端 107 全綠

### Git Commits

| Hash | Message |
|------|---------|
| `c38b518` | (see git log) |
| `0a894ea` | (see git log) |
| `96081b1` | (see git log) |

### Status

[OK] **Completed**


## Session 75: bible merge kill-loop 修復：字段領地/殼解包/source字面正名/字形收束三層/canonicalize accept 防護
<!-- trellis-session: v=2 fp=c5fba5a83fba3baa -->

**Date**: 2026-10-22
**Task**: bible merge kill-loop 修復：字段領地/殼解包/source字面正名/字形收束三層/canonicalize accept 防護
**Branch**: `my-v0.5.1`

### Summary

修復 pipe_p1 understand 歸併 kill-loop（invalid literal 崩潰 + 每輪 30+ 分鐘 ~400 次 LLM 不收斂）。落地：字段領地+殼解包主鍵聲明制+seed int 容錯+digest 命中零 LLM 回填；B2 fallback 封頂；_source_matches 字形變體相符；_source_form_on_accept source 欄回歸章源文本字面；rebuild 同人 source 去重；unmapped/master 層字形收束；canonicalize accept 併入既有 master 防護（run9 實證 LLM 自挑繁體名建平行 row）。實證 11 輪 vLLM 直連：零崩潰、run11 merged 0/fallback 0/capped 9 零 LLM/1.7 分鐘、digest 孤兒鍵 0。回歸 1961 passed、ruff 綠；spec §16 三層收束契約 + index 同步。}

### Git Commits

| Hash | Message |
|------|---------|
| `2978a0d` | feat(bible): 終局歸併契約——字段領地/殼解包/seed容錯/收斂封頂/source字面正名 |
| `45be662` | docs(spec): chapter-bible-reconcile §16 終局歸併契約（含字形收束三層） |
| `61d8379` | chore(task): 10-21-bible-merge-kill-loop 規劃/研究/驗收紀錄 |
| `8f1fc94` | docs(spec): backend index 補 §16 終局歸併契約摘要 |

### Status

[OK] **Completed**


## Session 76: vote 重燒環 + replay memoize + echo 守衛三修
<!-- trellis-session: v=2 fp=efda2ef7cde744c7 -->

**Date**: 2026-10-22
**Task**: vote 重燒環 + replay memoize + echo 守衛三修
**Branch**: `my-v0.5.1`

### Summary

日誌審查：909/3268 位元組級重複請求（20.8% chars）；根因 vote source-mismatch 逐章重燒（老陈 digest 2ea9… 30+ 次 merged、fallback 1505）。修：A 簇感知正名門檻、B LLMReplayCache（only-success put + 分批/usage_summary 收尾 flush）、translate 對話段簡體 echo 守衛三態（子 task 10-22-translate-echo-guard 已歸檔）+ 存量 39 段清空（備份 temp/chapters_bak_1022）。spec 新指南 llm-replay-and-echo-guard.md。pytest 1975 綠。父 task vote-replay-memoize 留 in_progress 等 e2e 四點驗收（重複率≤5%、老陈 digest 落盤、replay cache、ch24 reopen 無 echo）。

### Git Commits

| Hash | Message |
|------|---------|
| `05241a8` | feat(llm): vote source-mismatch 簇感知正名（解 digest 不推進重燒環） |
| `9b65f75` | feat(llm): LLM 位元組級 replay memoize + usage_summary 收尾 flush |
| `954f0cd` | feat(translate): 對話段簡體 echo 守衛（target==source 拒寫+重試） |
| `bf4f4e2` | docs(spec): llm-replay-and-echo-guard 指南（gate 死路徑重試環教訓） |
| `91b182e` | chore(task): 10-22 vote-replay-memoize + translate-echo-guard 規劃/研究紀錄 |

### Status

[OK] **Completed**


## Session 77: batch-grep-prefix：翻譯前綴批級/章級 grep + 重試拆半 + 對齊事件可觀測
<!-- trellis-session: v=2 fp=be6988ecb72e7b71 -->

**Date**: 2026-10-22
**Task**: batch-grep-prefix：翻譯前綴批級/章級 grep + 重試拆半 + 對齊事件可觀測
**Branch**: `my-v0.5.1`

### Summary

考古 262MB llm_request_logs 後定因：章級術語快照近乎全表（2,903條）入 prefix（1-seg 兜底 prompt 104,678 字），對齊失敗（段數±1、JSON 截斷）致尾端 83 筆一段一請求、39.2M tokens。實作：R1 術語批級 grep（terms_in SSOT）；R2 角色章級 grep（char_keys source+alias，不含 target，章內跨批 byte 穩定護前綴快取，09-06 rich-dedup 標 SUPERSEDED）；R3 兜底繼承縮水；R4 attempt3 中點拆半、成功半原下標回填；R5 batch_align_fallback 事件恰一筆。ruff 綠；全套 1,985 過、3 失敗經 stash 對照定性 pre-existing。spec：prompts-conventions §17＋logging-guidelines 事件樣式。trellis-check 子代理因模型不可用兩度失敗，降載主 session inline 檢查。待辦：驗收7 pipe_p1.sh 實測回放（人工，token 成本），未跑。

### Git Commits

| Hash | Message |
|------|---------|
| `bcc4804` | feat(translate): 批級術語/章級角色 grep 前綴 + 重試拆半 + batch_align_fallback 事件 |
| `244974b` | docs(spec): translator prefix grep 契約（prompts-conventions §17）＋ batch_align_fallback 事件樣式 |

### Status

[OK] **Completed**


## Session 78: extractor aliases 硬規化（prompt 執法）
<!-- trellis-session: v=2 fp=09c5cc68c5e07544 -->

**Date**: 2026-10-22
**Task**: extractor aliases 硬規化（prompt 執法）
**Branch**: `my-v0.5.1`

### Summary

19:00 log 實證 extractor aliases 污染（13 條 10 污染：譯文詞族/跨 canonical/家系訴求）→ GLOSSARY_EXTRACTOR_SYSTEM 硬規條款（dirty a-d 拒收+留空原則+輸出前自檢）+ schema 行一句同步。geju/goudi 判斷：prompt 執法不對稱是根因，不加守閘、不做舊庫遷移（主上定案）。stop rule 啟動門檻：重啟一章樣本污染率>50% 才升級。post-fix 自修兩處瑕疵（編號亂序、字面過詞形亂碼）。驗收：重啟 pipe 跑一章污染率<20% 待回放。新案 queue：瘦身回翻請求、schema 例盤點補缺（主上已定向）。

### Git Commits

| Hash | Message |
|------|---------|
| `87d2b68` | feat(glossary): extractor aliases 硬規——僅收原文 surface 變體，禁 target 詞族/跨 canonical 引用 |
| `72d57a6` | docs(spec): prompts-conventions §18 aliases 硬規契約（含 stop rule 與驗收口徑） |

### Status

[OK] **Completed**


## Session 79: extractor dump note 截斷（鍥桿 A）＋era 分層實證
<!-- trellis-session: v=2 fp=abd3b0bba348adb5 -->

**Date**: 2026-10-22
**Task**: extractor dump note 截斷（鍥桿 A）＋era 分層實證
**Branch**: `my-v0.5.1`

### Summary

兩次採證反轉：terms_in 過濾已上線(3ecd9c2, 08-25)；今日肥大(med 32k/max 150k)非舊 binary 而是章級掃描命中全表 44%＋note 內嵌『本批出現於』引用(行均~117字)。交付：render_glossary note_max_len 參數化(預設 None 後向相容, 8 呼叫點零變化)，extractor dump 端 24 字截斷(INPUT 側 LLM 輸出保護許可例外)；既有測試檔補截斷案例。§19 spec 增補。R2 回放(三項:dump 縮量/aliases 污染率/R1 前綴)待主上重啟 pipe_p1.sh 跑一章收數。schema 例盤點、09-06 欄位線維持排隊。

### Git Commits

| Hash | Message |
|------|---------|
| `b011af6` | perf(glossary): extractor dump note 截斷 24 字（INPUT 側；render_glossary note_max_len 參數化） |
| `3ae59d3` | docs(spec): prompts-conventions §19 dump note 截斷契約（era 分層實證＋例外邊界） |

### Status

[OK] **Completed**


## Session 80: 修復 translate_titles 全表注入 400（R1-R5）
<!-- trellis-session: v=2 fp=9214c63ef4a91b70 -->

**Date**: 2026-10-23
**Task**: 修復 translate_titles 全表注入 400（R1-R5）
**Branch**: `my-v0.5.1`

### Summary

translate_titles 因 all_terms() 全表 408k 字符撐爆 vLLM 180k 上限 400。修復：R1 術語批级 terms_in 命中子集；R3 探測服務端 /v1/models max_model_len(180000)−輸出 reserve(cfg 100000)=80k 輸入預算、折半遞歸拆批、單條超限 fail-loud；R4 批级角色 rich 注入（char_keys 不含 target）；R5 逐章摘要 source_digest 對位注入既有 $digests 槽。pytest 2024 綠、ruff 清潔。§21 spec 落檔。R2 同族注入口（consistency.py:49 / understanding.py:1060）另案。

### Git Commits

| Hash | Message |
|------|---------|
| `e002164` | fix(pipeline): 標題批注入瘦件＋請求預算契約（R1 術語批级 terms_in 子集＋R3 服務端 max_model_len 預算折半拆分＋R4 批级角色 rich 注入＋R5 逐章摘要對位；修復 4018 條全表 408k 字符撐爆 180k 上限之 title_translate 400） |
| `5728e72` | docs(spec): prompts-conventions §21 標題批注入與請求預算契約（batch 级 grep 子集＋服務端預算基準＋同族注入口風險留档） |
| `91bd8fd` | chore(task): 10-23-title-batch-glossary-overflow 規劃＋research 產物 |

### Status

[OK] **Completed**


## Session 81: Option A 總帳＋1.4 校準：glossary 溢出族修復收尾
<!-- trellis-session: v=2 fp=d52da62fbb2ac632 -->

**Date**: 2026-10-24
**Task**: Option A 總帳＋1.4 校準：glossary 溢出族修復收尾
**Branch**: `my-v0.5.1`

### Summary

10-23-qa-understanding-glossary-overflow：llm/budget 共享模組＋base clamp 接線、consistency 分塊＋dedup、understanding R2-Delete；真機驗收逼出保守比 1.5→1.4 校準；pytest 2046 passed/12 skipped

### Git Commits

| Hash | Message |
|------|---------|
| `adf32af` | fix(pipeline): Option A 總帳＋共享 llm/budget＋consistency 分塊＋understanding R2-Delete |
| `78df1ff` | docs(spec): prompts-conventions §21 Option A 總帳修訂＋新增 §22 共享預算/分塊契約 |
| `282250b` | fix(llm): 保守换算比 1.5→1.4（CJK 散文实测 1.45 证伪旧下界） |
| `a6a778b` | docs(spec): §21 保守比 1.4 校准＋Good 例重算（总帐口径） |

### Status

[OK] **Completed**


## Session 82: llm-redundancy-fix 收尾：全套綠＋修3測試＋4 commit＋歸檔
<!-- trellis-session: v=2 fp=cbf5a6961a5222af -->

**Date**: 2026-10-24
**Task**: llm-redundancy-fix 收尾：全套綠＋修3測試＋4 commit＋歸檔
**Branch**: `my-v0.5.1`

### Summary

M1a/M1b/R4/M3＋R2完成，M2依閘留待下輪；修 docx/term-guide 3 pre-existing 失敗，全套2009 passed；spec四檔增補；4 commit落地並archive。

### Git Commits

| Hash | Message |
|------|---------|
| `79d644e` | chore(task): archive 10-22-llm-redundancy-fix |

### Status

[OK] **Completed**


## Session 83: pipe_p1 重啟回放三項驗收
<!-- trellis-session: v=2 fp=0db4cc3cd5125ed4 -->

**Date**: 2026-10-24
**Task**: pipe_p1 重啟回放三項驗收
**Branch**: `my-v0.5.1`

### Summary

10-23 run（214 extractor terms 新回應；21 mains）：(1) dump 未達標 med49k/max121k vs 目標≤12k；note 截斷生效99.6% 省478k字(59%)，但 83.4% dump 行為 alias-only 命中，主因舊庫污染 aliases（我/依彤/穎兒/肉棒）隨 glossary 2903→4062 放大；(2) 新回應 aliases 污染率 0%（11/214 帶 aliases，全命中源文，零跨 canonical），stop rule 未觸發，但 aliases 變稀疏召回待觀察；(3) translator 前綴今日僅18筆 med87k，rich-bible 混雜無法隔離判定。

### Git Commits

(No commits - planning session)

### Status

[OK] **Completed**


## Session 84: strata provider migration + zh_TW smoke（含 reasoning/採樣契約釐清）
<!-- trellis-session: v=2 fp=955f311b8d3ceabb -->

**Date**: 2026-10-24
**Task**: strata provider migration + zh_TW smoke（含 reasoning/採樣契約釐清）
**Branch**: `my-v0.5.1`

### Summary

新增 StrataClient（llama.cpp 系）並把 config.yaml 遷到 provider=strata／SC117-Qwen3.8-Flash-Next-IQ3_S，金鑰只走 STRATA_API_KEY。建立 19 案 zh_TW smoke（IT＋校園師兄姐→學長姐＋R-18，zh 15/ja 4，temperature=0）連兩次全綠。關鍵釐清：reasoning_effort low/medium/high 在 Strata 無分級（中位數 420/394/430 vs 未設置 430），只有 thinking 開/關有效，深度由服務端依 max_tokens 扣 reserve 決定；『temperature=0 仍不確定』真因是 tiers.<name>.sampling 被 config.py:364-367 靜默丟棄（改放 options.sampling 後完全可重現）；cfg.max_tokens 是總帳（input+output，須對齊 n_ctx 並留 CLAMP_FLOOR 4096）而非輸出上限；超 ctx／reasoning 吃光預算時服務端回 HTTP 200 + content:null 不拋錯。Spec：新增 backend/strata-provider.md，補 sampling-config／error-handling／structured-output／index。全 suite 2054 passed。strata-retest 仍 in_progress（等 R-18 ready 模型）。

### Git Commits

| Hash | Message |
|------|---------|
| `ffa3afb` | feat(llm): migrate provider to strata (SC117-Qwen3.8-Flash-Next-IQ3_S) |

### Status

[OK] **Completed**

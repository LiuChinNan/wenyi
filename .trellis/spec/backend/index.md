# Backend Development Guidelines

> Best practices for backend development in this project.

---

## Overview

This directory contains guidelines for backend development. Each file documents the project's **actual conventions** (not ideals), with `file:line` anchors and real code snippets from the codebase.

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Directory Structure](./directory-structure.md) | Module organization and file layout | Ready |
| [Database Guidelines](./database-guidelines.md) | sqlite3 stdlib + JSON state persistence；**regional 參考庫**（第二個 sqlite，lean schema／可重建） | Ready |
| [Regional Injection](./regional-injection.md) | **per-stage vendor 規範注入 + zh/ja→zh_TW 單一參考 DB**（2026-10-24）：`Config.regional`（`target_langs`／`stage_files`）、`RegionalContext` 快照、lean `regional_terms(pair,source,target,domain)`、append-only system/user 注入、pair 過濾、**review/fixer/loop/arbiter 不注入（review isolation）**、`regional-build` vendor 優先序、fail-open、錯誤矩陣、預算與已知覆蓋缺口 | Ready |
| [Glossary Guidelines](./glossary-guidelines.md) | `validate_term_input` 契約、oracle 駁回範圍、R-18 源文錨定意圖、**v12 corrections.json 迴路**（**REDESIGN 結構 B + NER dict_tags + nlp_digest**）、**A2 人工修正通道**（**2026-08-16：fix-nlp `--idx/--to/--tag` 重造 + reviewed A 案 + lexicon 四組，extractor 只吃 `*_reviewed`**）、**§7 prepare 逐章證據管線 + glossary provenance（2026-08-20：digest 存 `source_digest`、逐章分析存 `chapter_analysis`、PROVISIONAL/FINAL/manual 語意、`upsert_term(replace_provisional=)`）+ §7.8 主上自調 ANALYZER 欄位不可刪（human/age/sexual/illustrate_reference）**、**speech marker stoplist（2026-09-05：代名詞/語氣標記不進 glossary SSOT）**、**§10 注入側裁剪契約 + retired/merged 生命週期 + 術語策展命令簽名（review v2/merge/keep，2026-08-25）**、**§1.8.4.10 refine note 雙軌（2026-09-27：NOTE_MAX_LEN=64 截斷進庫 + note_truncated + note_only 合併分支）** | Ready |
| [Error Handling](./error-handling.md) | Exception hierarchy, protocol errors, CLI exit codes, **输出截断（finish_reason 前置拦截 + max_tokens 优先级链 + Qwen 方言 gotcha，2026-08-20）**、**Polisher 索引输出契约 `{"i","text"}` 校验矩阵 + 恢复分级（2026-08-25）**、**EmptyContentError 恢復契約 + 協議校驗分層（響應級 raise / 條目級丟棄，2026-08-25）** | Ready |
| [Polish Pipeline](./polish-pipeline.md) | **段級 `polished` 旗標 + 譯後獨立潤色遍（2026-08-25）**：翻譯/潤色解耦（polish 失敗永不丟譯文）、None=遺留段向後相容、章末順序與滾動上下文同步 gotcha、run_polish 三態 + `--full`；**§8 B2 入口遷移（2026-08-30）：`PolishService` 唯一入口、複用 `runtime.polisher`、`run_polish` DEPRECATED**、**潤色狀態重入（2026-10-25）：`Chapter.unpolished_segments` 為 `polished` 判定 SSOT；`pipeline.polish=True` 的全書 `translate` 在章迴圈後掃 `done × unpolished_segments` 補潤（章 `done` 即永不再進 `translate_chapter`）；`only_chapter` 不掃全書**、**§9 請求預算與術語子集（2026-10-25：真實請求粒度＝`_pack_by_budget` 子批）**；**2026-10-26 附註：正文 target 的其他合法寫入者 = `review-apply`（見 Review Pipeline §Scenario review-apply）** | Ready |
| [Review Pipeline](./review-pipeline.md) | **ReviewService 純路徑契約（2026-08-30 B1）**：review 命令直呼 `run_session`、shadow overlay 永不改正式章、chapter 級 glossary 裁剪、`chunks/` 目錄產物、consistency_qa 對 review 命令失效（降本）、`_review_chapter` DEPRECATED**、**QA re-entry 閘（2026-10-25）：`chapter_digests` + `system_digest`/`ledger`/`glossary_fingerprint` 全同 → 0 請求且必須回傳上次 issues；章級摘要**禁止**寫入 `chapters/*.json`（擊穿 Review 只讀契約）；`qa/qa-<stamp>/` 結果目錄、failed 記錄不復用**、**§7 請求預算契約（2026-10-25：`build_messages` SSOT + `input_budget_for` 折半 + 塊級術語 + 事件矩陣）**、**§Scenario review-apply（2026-10-26）：shadow 建議唯一落盤入口（`changes[].suggested_target` 只此寫入）、三道閘（completed-only 來源 / `review_content_digest` 新鮮度 fail-closed / 鎖內前置 `STATUS_DONE` 全驗——半套用事故已修）、`parse_selection` 4-tuple + `-N` 剔除、`applies/apply-<ts>/` before/after 快照、互動選號仿 `nlp fix`、§來源可選/合併（viable 菜單+剔除原因砍「默認最新」、newer-win 覆蓋+ctx 互檢整批拒、`r` 取消零目錄零事件、rows 四要素顯示、理由池=issues ∪ rounds final_issues）** | Ready |
| [Sampling Config](./sampling-config.md) | **採樣參數透傳 vLLM（2026-08-25）**：`llm.sampling` 七鍵範圍校驗、tier 逐鍵覆蓋、OpenAI 標準/vLLM 擴展分路（頂層 vs extra_body）、家族門禁 fail-fast、Qwen3.5 模型卡基準值、chat_template 已知限制；**§5 補 tier 層級 `sampling` 靜默丟棄反例（2026-10-26）** | Ready |
| [Strata Provider](./strata-provider.md) | **本地 llama.cpp 系服務契約（2026-10-26）**：`StrataClient`（`STRATA_API_KEY` fail-loud、`supports_json_schema`）、**reasoning 只有開/關有效**（low/medium/high 實測無分級、thinking 預算由服務端依 max_tokens 推得）、**`llm.max_tokens` 是總帳非輸出上限**（須對齊 n_ctx 且留 CLAMP_FLOOR 4096）、`content: null` 靜默空回應風險、**金鑰只存 `~/.bash_profile`——非互動 shell 取不到須手動 export（2026-10-27）** | Ready |
| [Structured Output](./structured-output.md) | **JSON Schema 結構化輸出（2026-08-25）**：`schema` kwarg 契約（complete/complete_json/_ask_json）、provider 能力表（vllm/openai 文法約束、gemini response_schema 子集、其餘降級 prompt）、禁 `guided_json`/strict mode、能力閘門前置 | Ready |
| [LLM Output Preservation](./llm-output-preservation.md) | **禁止因長度丟棄 LLM 輸出（除 glossary SSOT 鍵）**；證據層只守 source 命中 + 控制字符 + schema 白名單（2026-08-21 修復 `analyzer._valid_claim` 長度閘） | Ready |
| [LLM Replay & Echo Guard](./llm-replay-and-echo-guard.md) | **vote source-mismatch 簇感知 + LLM 位元組級 replay memoize + translate 對話段簡體 echo 守衛（2026-10-22）**：gate 死路徑重試環教訓（`老陈` 30+ 次重燒）、only-success put、usage_summary 收尾 flush、`_is_source_echo` 三態守衛 | Ready |
| [LLM I/O Forensics](./llm-io-forensics.md) | **逐階段定位「誰改掉了 LLM 輸出」的免 LLM 法證（2026-10-28）**：`merged/llm_pairs_*.jsonl` 的 `request.stage` 分流、`[i] 源文`↔`translations[i]` **等長對位**法、判引號必須測全集合 `「」『』“”‘’"'`（誤判 7→17 實測）、**日誌可能比 target 舊**（raw 與 target 不同句＝另一輪輸出）、實測基準 `3015 0 2761 254` | Ready |
| [Chapter Bible Reconcile](./chapter-bible-reconcile.md) | **逐章 evidence 增量归并回 book-scope bible（option C，2026-08-21）**：`_reconcile_bible` 共用核心 + digest 門控 + append-only + 下一章 `known_context` 讀歸并結果；歸并層不丢 LLM 輸出；**§9 B3 遷移（2026-08-30）：方法遷 `UnderstandingService`、`understanding_fn` 縫契約、`analysis.characters` 空 `{}` 既有債**、**§10 wave 並行契約（2026-08-31：`chapter_analysis_concurrency` wave 內 `digest`+`analyze` 線程池、wave 末主線程 `_incremental_reconcile`、state/事件按章序確定性、LLM telemetry 保留完成序、reconcile/state 未處理失敗 propagate、concurrency=1 逐章回饋 byte-identical）+ §10.6 全命令並行審查表**、**§16 終局歸併四契約（2026-10-22）：字段領地 `_field_territory`、主鍵聲明制殼解包 `_unwrap_single_item_shell`、seed int 容錯 + digest 命中零 LLM 回填、B2 fallback 封頂、`_source_matches`/`_source_form_on_accept` source 欄＝源文本字面、字形收束三層（unmapped 變體感知/master 併形/canonicalize accept 併入既有 master）** | Ready |
| [Canonical De-Alias & Vote Merge](./canonical-dealias.md) | **canonical 歸一 + MAJOR VOTING（2026-08-22）**：SSOT 分層（角色 SSOT=`analysis.json`、術語 SSOT=`glossary.db`、`canonical.json` 僅 merge 日誌）+ 逐 key 計票（嵌套葉鍵）+ digest 命中零 LLM（terms 復用）+ F1 conflicts 合併 + F2 glossary 同步時序 + R6 口癖/敬語開關（drop_speech_marks）+ **§8 角色命令裁剪（2026-09-16：character 只留 merge、list/edit/rebuild 移除、`migrate_canonical_characters` 已殺）+ CLI canonical list/edit | Ready |
| [Logging Guidelines](./logging-guidelines.md) | Rich console + per-book JSONL event log | Ready |
| [Quality Guidelines](./quality-guidelines.md) | ruff, pytest, naming, required patterns | Ready |
| [Prompts Conventions](./prompts-conventions.md) | `render()` 占位注入约定（常驻/语言条件块）、**safe_substitute 不递归陷阱**、persona 身份句就地替换（禁前置）、**角色 pragmatics 7 欄語用檔契約（2026-09-05）**、**JSON 示例花括号内禁注占位/政策文本（2026-09-01 事故）**、**glossary target 語義與所指錨點／語境化措辭（§16）、**標題批注入與請求預算契約（§21，2026-10-23：批級 grep 子集注入 + 服務端 max_model_len 預算拆分 + 逐章摘要對位）**、**§23 regional append-only system/user 注入（2026-10-24；2026-10-25 review isolation）**、**§24 情緒增益檔位 emotion_gain（2026-10-27：config 三檔 faithful/amplified/loud、`emotion_gain_clause()` helper 收口、8 模板靜態注入、事實層放大三檔全禁）**、**§25 zh_TW 標點契約（2026-10-27 `10-27-zh-tw-punct-rules`：引號正典「」『』、`PUNCT_RULE_TW`／`PUNCT_RULE` 按 `is_tw_target(tgt)` 分流、postprocess 彎引號反向收斂、`_CJK` 必須含 」』；2026-10-28 `10-28-seg55-quote-loss-rootcause` 補條：源文外殼「…」而譯文零引號時 postprocess **確定性補引號**（三條件、全集合 `_QUOTE_GLYPHS`、先補再規範化、冪等、`sources=None` 逐字相容）＋ `punct_dialogue_quotes_restored` 偵測事件）**、**§28 編者註記層 editor notes（2026-10-28 `10-28-editor-notes-layer`：preset registry code SSOT（preset:kind 1:1 import fail-loud）、`language.editor_notes` 總閘＋`editor_presets` 分閘未列預設 off／未知 key fail-loud、偵測+生成兩 prompt 批內 0-based index、三閘校驗（quote source 字面命中/控制字符/白名單、越權欄剝離不丟條、無長度上限）、冪等只動本輪候選段、渲染端復閘＋按啟用 kinds 再過濾、零註記 byte-identical、epub 行內注記卡片（2026-11-01 取代 noteref/aside 腳註）＋txt 段尾〔編注/編描/攻略/編補〕、review 後掛點＋`editor-notes` 指令共用 SSOT**、**§28 四 preset 擴充（2026-10-29 `10-28-r18-preset-male-gaze-coach`：`preset_R18_literary_master`→r18_literary／編描（男凝AV導演×官能作家、男凝描述體第三人稱）、`preset_R18_coach_master`→r18_coach／攻略（PUA大師×AV編劇、可對男讀者實戰含義）、兩 preset action 內嵌強制四段因果鏈「刺激→性開關→性感受→性反應」越詳細越好＋嚴禁改寫正文；`preset_R18_female_master` 降級 LEGACY 可選（key/kind/marker 不動、舊語料開閘仍渲染）；2026-10-29 `10-29-editor-notes-pipeline-hardening` 補條：替換語義改 (段,kind) 生成成功集合（失敗不清存量，實測修正）、回傳 dict 統一帶 `editor_notes` 摘要、`editor_notes_concurrency`（1–8、預設 1，wave 內並行／主線程依序落盤、=1 byte-identical）、`notes` 升 `ALL_STEPS` 一級step 且**移到 review 之前**（notes 不依賴 review）、`translate --notes/--no-notes`、`run_review` 不再隱式跑註記）；**§28 三職能互斥＋進度感知（2026-10-29 `10-29-r18-note-roles-split`：literary=譯文必丟的語文裝置／coach=可操作點／female=女角反差弧（肉體/心理/言語、角色基線、女性性心理學、全火力、擬台詞、進度貼合）；偵測判準證據型互斥；editor-notes prompt 注入【本章梗概】/【本章角色】/【章內上下文】；統掃 digest 記 per-pair 性進度、截斷 200→300）；**§28 `--clear` 回爐閘（2026-10-29 `10-29-editor-notes-clear`：先清啟用 kind 舊註再重生成、未帶 `--yes` 預覽 0 呼叫、修偵測決定論性下舊註無 revisit 缺口）**；**§28 五 preset 正交化＋沉浸契約（2026-10-29 `10-29-r18-supplement-immersion`：新增 `preset_R18_director_master`→r18_director_supplement／編導（第三人稱編導拆手法×機制×下一拍、單條≤400）；kind 間去互斥改**正交獨立鏡頭**——detect 逐 kind 獨立判定、同段多條並存互不否決、判準第 5 條＋規則 3 正交語義；編補重寫嚴格第一人稱意識流（零編輯旁白、禁【】小標編號、機制無痕禁術語入文只準體感＋≤1 半吊子詞、三態加料契約未插入只三軸想要/剛破處只小動作/已插入加好加滿、意淫三條合法管道開關自開/超前伏筆/慕強想被強迫＝暗自渴望非現實事件、擬台詞可淫語、單條≤1200（400→800→1200 兩輪放寬）；引用譯文台詞照譯文逐字搬；第四輪再補**力度兩段曲線**（溫柔啟動→開關後被壓著強制高潮、順序不可逆）、**全文目標語言**（禁假名、呻吟轉中文擬聲）、**場面事實原文優先**（禁常識道具捏造，實測裙子vs全裸）；director 維持≤400）；detect tier cheap→strong（實測 cheap 漏提 ch12 segs 15/21/74））**；**§28 不要硬加＋kana/旁白觀測（2026-10-29 `10-29-r18-kana-and-glyph-p1`：detect 規則 2 改寫、無章級配額、假名/旁白只發事件不改文）**；**§29 保護區逐字收斂（歧義字白名單、中文照轉）**；**§28 prompt 契約 P0（2026-10-29 `10-29-prompt-contract-p0`：解 5 組互斥＋優先序、state 不截斷改事件、備援 max_tokens 依角色預算、主備援同源 normalize_state、未述/無消歧、常數接線）**；**§28 state key 正規化（2026-10-29 `10-29-state-key-canonicalization`：canonical 對齊＋≥3 章門檻＋描述型丟＋事件可觀測）**；**§28 digest 單一契約（2026-10-29 `10-29-chapter-digest-contract-razor`：razor 重構——digest/state 兩欄各 400 字、主要角色衣著道具、未述規則、主產出與備援同源、`source_digest_source` 可觀測、`source_content_hash` 改名）**；**§28 衣著/專名/本色/直呼四契約（2026-10-30 `10-30-r18-female-rewrite-v2`：GENERATE 規則 8 衣著以該章【本章狀態】為硬約束（男女角皆同、不跨章、全裸禁衣物、濕痕不得暗示布料）、規則 9 專名照譯文不搬假名、絕世痴女本色＋其餘個性照原作、直呼禁「腿中間／兩腿中間／兩瓣」、稱呼照譯文（駿馬くん→駿馬君）、`_has_control_char` 換行例外復產）**；**§28 detect 判準由 registry 派生（2026-10-30 `10-29-detect-criteria-derivation`：`evidence_clause`＋`criterion_label`、模板單一佔位 `$editor_note_evidence_criteria`、未啟用不注入、編號固定 registry 序；coach×director 量測 Jaccard 0.0038 → keep）**；**§29 字形純化（2026-10-29 `10-29-llm-zh-glyph-purity`：zhconv s2t＋含假名 CJK 段保護、7 寫回點、只管新產出）** ；**§28 EPUB 三層語意輸出（2026-11-01 `11-01-epub-dialog-bubble-note-card`：① 對話＝`<fieldset class="tn-dlg">`＋`<legend>` 泡泡，判定取或 `meta.speaker` 非空／原文 `「`|`『` 開頭（實測缺口 bookA 30、bookB 154 行），無 speaker 走 `tn-dlg--anon` 不印 legend；② 注記＝行內內縮 `blockquote.tn-note`＋巢狀 `tn-note-supplement` 引例，插在 `</p>` **之後**（blockquote 在 p 內是非法巢狀）；③ 排版基線＝地の文 `text-indent:1em`、會話文不另加縮排（`「` 自帶 1em，泡泡以負 text-indent 掛到框線）、編注不套用；樣式注入用**邏輯屬性**（`padding-inline` 等），直書才不會對錯軸；**ebooklib 會丟 `item.content` 的 `<style>`**（實測 head 只剩 `<title>`）→ 章節重建／html 模板只能用寫盤後 `_inject_chapter_styles`；代價：`byte-identical` 不變量失效，驗收改結構性斷言；④ 譯文前導 `　` 輸出層剝除——回填字串 `html_renderer._strip_leading_indent` ＋ identity 段（譯文==原文不回填）首個 DOM 文字節點 `_strip_leading_indent_node`，只在 EPUB 路徑 `strip_indent=True` 生效（實測 bookA 4→0，identity 判定必須用原始值））**| Ready |
| [Assemble Rendering](./assemble-rendering.md) | **EPUB 三層語意輸出（2026-11-01）**：地の文首行 1em／台詞 `fieldset.tn-dlg` 泡泡（**整段引號** 才上框、`meta.speaker` 只決定 legend、相鄰同說話人合併成一個框多個 `<p>`、無 speaker 走 `tn-dlg--anon`）／編注行內 `blockquote.tn-note` 卡片（插在 `</p>` 之後，腳註 API 全退役）；樣式一律邏輯屬性、注入點 = 寫盤後 zip 重寫（**ebooklib 會丟 `item.content` 的 `<style>`**）；byte-identical 不變量作廢；**§8 可執行契約**（簽名／旗標表／錯誤矩陣／必測斷言／Wrong-vs-Correct） | Ready |
| [Flow Diagrams](./flow-diagrams.md) | prepare-nlp/review-nlp 命令家族流程圖 + **REDESIGN（nlp_digest 失效重譯 + NER dict_tags 通道 + corrections 結構 B）** + **架構 C 模型層（2026-08-15：每 phase 不同模型 + 三通道白名單 `nlp_dict.manual.json` + glossary set）** + **A2 人工修正通道（2026-08-16：fix-nlp `--idx` 重造 + apply-nlp source replace 渲染 + prepare-nlp --apply 增量 + reviewed A 案 + lexicon 四組；2026-09-03 重命名 `nlp fix`、刪 fix_nlp、移除 `--to`/`--label`/`--tag`/`--tok`/`--pos`）** + **契約 3b NER 黑名單通道（2026-08-16：`ner_blacklist.csv` + `dict_blacklist` 注入 + `\|blk:` identity 段 + cache 污染 gotcha）** + **nlp-util 檢視命令（2026-08-17：`--grep` 原文子字串檢索可跨 tok 邊界 / 可重複 `--pos` case-insensitive / `--skip-reviewed` 跳過已審核（**字元區間重疊**判定，2026-09-13 修：`nlp grep` 取 `ner_candidates.csv` reviewed NER 在 clean_source 的字元區間、`nlp-util --grep` 取 `manual_dict.ner` reviewed NER 在 search_text 的字元區間，grep 命中區間與其重疊才跳過；根因：`occurrence` 序號是 per-surface 會跨 surface 碰撞（梅屋敷/龍田川虎太郎 同 (11,51,1) 互遮）、且 `surface==term` 精確比對會讓「審全名 龍田川虎太郎 不遮蔽子串 grep 龍田川」——字元區間不碰撞且能遮蔽子串） / EAW 對齊顯示器，取代 `--pul`）** + **2026-09-11 索引契約統一：`nlp-util --grep` 與 `nlp fix` 共用 `_nlp_render_occurrence` 渲染器（tok+pos+譯文、每匹配獨立 `[n]` 塊）；occurrence 索引統一為 `ch:seg:occ`（冒號，segment=0-based seg.index、occurrence=1-based）；`--idx` 同時接受 `ch:seg:occ` 與舊式 `ch/seg/occ`** + **段內切句移除（2026-08-17：`sentences=[source]`、EOS 整棵退役）** + **F1/F2（2026-08-18：`nlp fix` `--extra` + `<X-NER type=... extra=... alias-to=...>` 渲染格式（2026-09-03 新 schema）+ analyzer/summarizer/translator 消費 `source_annotated` inline 註標，與 T09 互斥 + `strip_inline_ner` 泄漏安全網）** + v12 corrections.json 契約 + 已定型 NLP sidecar 契約（v3 圖保留 appendix） | Ready |
| [Layout Clues & Full Reflow](./layout-clues-reflow.md) | **排版線索分層 L0-L5 + zh-TW 全書重排契約**（2026-08-13 主上裁示；`\u3000`=`<br/>`、`…`=語氣單位；不變契約/消費端契約/主上原話出處索引） | Ready |
| [Orchestrator Architecture](./orchestrator-architecture.md) | **Orchestrator 薄協調器（2026-08-31）**：`orchestrator.py` <500 行、領域邏輯歸 domain service（PreparationService/TranslationService/ReviewService 等）、`dict_state_fn` 注入模式、config 淺拷貝、**§3 ad-hoc 腳本禁 `Config()` 預設值——須 `Config.load("config.yaml")`+`model_copy` 覆寫（2026-10-27 踩坑：預設 provider=deepseek 直接錯 kill 驗證腳本）**、SSOT 重複移除、測試 mock patch 目標跟隨規則 | Ready |
| [Speech Web](./speech-web.md) | 本机说话人审校 Web 命令、静态资产、单书 JSON API、revision 与原子批量写入契约、**refine note 雙軌 + note_only + ValueError→400（2026-09-27）**、**§17 術語審校狀態機：保存／裁決／確認三步解耦 + confirm/unconfirm 端點 + open_conflict_count（2026-10-01）** | Ready |

---

## Pre-Development Checklist

> 在 backend 層寫程式碼前，先確認以下事項（依序檢查，任一未過先補）：

1. **讀本 index 相關指南**：至少讀與本次改動最相關的 1-2 個指南全文（含
   file:line 錨點與 Common Mistakes），不要只靠記憶。
2. **確認資料契約**：改動是否觸及 glossary.db / sidecar / corrections /
   manifest？查 `glossary-guidelines.md`（§1 validate_term_input 契約 + §6
   corrections 迴路）與 `flow-diagrams.md`（sidecar [定] 契約 +
   corrections 契約）。
   **SSOT 治理**：glossary.db 只由 extractor/refine/resolve/seed 寫入；
   corrections.json 是標注修正 SSOT（不觸 glossary store）；sidecar = 只讀
   raw baseline（寫入者僅 HanLP runner；POS overlay 消費端純函數不落盤，V1
   不遷移）。
   **REDESIGN（2026-08-13）**：corrections.json 結構 B——頂層 `pos` +
   `ner_dict_tags` 取代 v12 `kind`；**NER 修正走 HanLP `dict_tags`**（`pipe.tasks
   ["ner/..."].dict_tags` 注入，時機 = prepare-nlp 重跑，仍由 HanLP runner 寫
   sidecar）；**無 NER overlay**（dict_tags 已落 sidecar `ner[]`，overlay 僅 POS，
   refine.py:493）——任何「overlay 套 POS+NER」語 = 歷史 v12 快照，不得作現行
   實作依據（見 flow-diagrams.md v12 補充歷史框）；   **`nlp_digest`** per-stance 失效重譯（`segments[].meta.nlp_digest`，
   窗口 = 既有 `pipeline.rolling_context_segments`（預設 6，不新增
   `retranslate_context_sentences`），只重譯窗口 k..k+N，避免全書重翻）。
   **契約 2**：per-stance 標注（tok/pos/ner）要跟 source 一起喂 LLM translator
   （增進正確率，T09 `$nlp_annotations`）——標注是拿來消費的，不是存檔。
   **A2（2026-08-16）標注消費通道**：人工修正入口 = `fix-nlp --idx/--to/--tag`
   （ja tok/pos 通道移除）；待辦檢視 = `lexicon --side new`（2026-08-17 取代
   `--list-new`）；extractor 只吃 lexical_evidence 四組的
   `*_reviewed`（`entities_reviewed/nouns_reviewed`，reviewed SSOT = manual
   dict occurrences，`source_annotated` 由 `apply-nlp` 渲染不覆寫 source）；
   `*_noreview` 退待辦（`lexicon --side new` + `ner_candidates.csv`）。詳見
   `flow-diagrams.md`「JA NER 修正架構 A2」段。
   **book 參數契約（2026-08-18 對齊源檔路徑）**：主上工作流必然用 epub 檔名
   跑（同樣工作流）——lexicon/fix-nlp/apply-nlp 三命令 book 參數 = 源檔路徑
   （與 prepare-nlp/nlp-util 相同「書參數契約非資料夾」），一律走
   `_runstore_for`（cli.py:231-240）：`_require_input_file` 驗證檔案存在
   （不存在 → Exit 1「输入文件不存在」），再從 epub metadata title / PDF 檔名
   → slugify 推 `state/<目錄>`。`""`/`.`/`..` 非檔案 → 同樣「输入文件不存在」
   Exit 1（路徑逃逸自然被拒）。目錄名直查契約已移除。新命令一律沿用。
   **analyzer_id 複合身分**：**五態**——① `"<mtl>"`（EOS 停用、dict 空、MTL
   整包）② +`eos:` ③ +`dict:` ④ 並存；**⑤ `phase:<tok>|<pos>|<ner>`（架構 C
   per-phase 模型，2026-08-15）**——缺省 phase 以 `-` 表示；全 null per-phase
   dict → 維持 MTL 格式（與 legacy byte 相同）。EOS 開關 / NER dict / per-phase
   模型任一變 → analyzer_id 變 → sidecar 判無效重跑（失效語意軸）。
   改動前先讀 `flow-diagrams.md`「REDESIGN」段 7 契約 +「架構 C 模型層」段
   （2026-08-15：config `nlp.models` 兩形狀、三通道白名單 `nlp_dict.manual.json`
   （書根目錄，2026-08-17 遷移出 `nlp/` 產物目錄）、
   Q9 舊檔直接刪、glossary set `--female/--male/--unknown`）+「JA NER 修正架構
   A2」段（2026-08-16：fix-nlp `--idx/--to/--tag` 重造、`apply-nlp` source
   replace 渲染、`prepare-nlp --apply` 增量、reviewed A 案、lexicon 四組）。
3. **確認持久化模式**：JSON 原子寫（`write_json_atomic` / `os.replace`）+
   `.run.lock` 跨進程鎖；sqlite3 僅用於術語庫與 regional 參考庫（見 `database-guidelines.md`／`regional-injection.md`）。
4. **確認錯誤處理**：`ValueError` 錯誤碼規格（`error_record` 脫敏 whitelist）、
    重試僅 408/409/429/5xx + 網路/超時、Agent `_ask_json` 失敗回退預設值
    （見 `error-handling.md`）。**輸出截斷**：`finish_reason=="length"` 必須在
    取 content / `json_repair` 修復**之前**攔截（`llm_truncated` 事件 +
    `OutputTruncationError`，不重試）；max_tokens 優先級鏈 = 顯式 → 全局
    `llm.max_tokens` → tier → 服務端預設，新增 provider 必須實作同一鏈。
5. **確認 logging 禁令**：模組層禁止 `logging.basicConfig`/`setLevel`/`addHandler`
   （見 `logging-guidelines.md`）。
6. **確認命名與風格**：snake_case / PascalCase / `__all__`；中文 docstring
   （見 `directory-structure.md` §Naming + `quality-guidelines.md`）。

## Quality Check

> **2026-08-17 更新**：段內切句與 EOS 身分段已退役；讀取舊規格中的
> `token_eos` / `eos:` 時，以 `08-17-nlp-util-grep-context` 現行契約覆蓋。

> 程式碼寫完後，依序驗證（見 `quality-guidelines.md`）：

1. **ruff**：`uv run ruff check .` 全綠（line-length 100；E501 豁免中文 prompt 字面量）。
2. **pytest**：`uv run pytest` 全綠；新增行為要有對應測試（含 fake LLM /
   契約 parse 失敗路徑）。
3. **跨層一致性**：改動跨層時檢查資料流契約（Document→Chapter→Segment；
   sidecar↔corrections↔glossary 的 SSOT 關係）。
4. **向後相容**：無 sidecar 書 / 舊 `aggregate` key 檔 / 既有 glossary 通道行為
   ——舊 `aggregate` key nlp 檔**判無效並觸發重標註**（不靜默消費、不當有效
   sidecar 讀）；glossary extractor 通道行為不退化。

---

## How These Guidelines Were Filled

For each guideline file:

1. **Actual conventions** — documented from real codebase evidence, not ideals
2. **Code examples** — with `file:line` anchors pointing to real source files
3. **Forbidden patterns** — listed in "Common Mistakes" sections, grounded in evidence

The goal is to help AI assistants and new team members understand how THIS project works.

---

**Language**: All documentation is written in **Chinese** (code identifiers, file names, and commands remain in English). This overrides the template default; the codebase uses Chinese docstrings, comments, and user-visible strings throughout.

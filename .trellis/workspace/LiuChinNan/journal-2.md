# Journal - LiuChinNan (Part 2)

> Continuation from `journal-1.md` (archived at ~2000 lines)
> Started: 2026-10-25

---

## 2026-10-26 review-apply 命令（10-25-review-apply-command）

- 起因：真書實測兩次 review `content_digests` 全同、105 個 issue 位置重報——shadow delta
  無落盤 consumer。geju/goudi 定案：獨立 mutation 命令為唯一入口（不 embed review、不
  內嵌 translate、不做 pending_fixes 雙源）。
- 主上裁示：交互選號仿 `nlp fix` + `-N` 剔除語法；`parse_selection` 擴 4-tuple。
- 落地：review_apply.py（service + ApplyRunStore）、runstore 公開 `review_content_digest`、
  cli review-apply 命令、tests/test_review_apply.py（23 tests）。trellis-check 抓 2 缺陷：
  ①章狀態閘在寫入迴圈內 → 半套用（改鎖內前置全驗 + 回歸測試）；②error code 手拼繞過
  `error_record` whitelist（改 SSOT）。
- 真書演練：131 段落盤（28 章，只改 target）→ 二次套用被新鮮度閘零寫入拒絕 → assemble
  重渲 → 重審 ch2 初 6 項剩 2 項，原 seg12 不再報。真正的 propose→adopt→apply 閉環通了。
- 後續候選（未排）：selection folding 三處重複 → `resolve_selection(raw, total)` helper；
  `content_digests.subject` 語義分叉（apply=本次落盤章集合 vs review=被審範圍）需文件化；
  `unresolved_issue_count` 未隨 `--chapter` 過濾。

## 2026-10-26（續）review-apply 來源可選/合并 + 行顯示（10-26-review-apply-selection-display）

- 主上兩連裁示：來源不可「NO last review result only」→ viable 菜單多選合併；
  行顯示四要素（原文/舊譯/新譯/理由）。
- 落地：review_apply.py +454（_list_candidates/_merge_results/select_reviews 回呼/
  cancelled outcome）、cli 雙層交互 + R6 顯示、tests 23→42。
- check lane 掃到實證缺口：rows 理由行空——`changes[].issue_keys` 引用任意輪次
  issue，result.json `issues[]` 只留尾輪存活項（ch2 seg83 實證 key 在
  `rounds/002/final_issues.json`）。修：pool = result.json issues ∪
  rounds/*/final_issues.json（同鍵 result 權威覆蓋、輪次 IO 只對被選源）。
- AC8 真書：雙源合併 5 行（ch2×3 + ch16×2）、排除清單四類原因、衝突率 0%；
  全量 2136 passed / ruff 綠。
- check 遺留觀察（未修，記錄）：cancelled summary 缺 `unresolved_issue_count`
  形狀不對稱；`unresolved_issue_count` 多源重報會重複計數；head type×N 依 ≤3
  reasons 統計可能低估。


## Session 85: review-apply 閉環：影子建議落盤 + 來源可選/合併 + 行顯示四要素
<!-- trellis-session: v=2 fp=9f100309cf4c0f51 -->

**Date**: 2026-10-26
**Task**: review-apply 閉環：影子建議落盤 + 來源可選/合併 + 行顯示四要素
**Branch**: `my-v0.5.1`

### Summary

兩連 task（10-25-review-apply-command → e9aacff；10-26-review-apply-selection-display → cbc63be）：新增 review-apply 命令把 Review 影子修改建議落進正式章（三道閘：completed-only 來源 / review_content_digest 新鮮度 fail-closed / 鎖內 STATUS_DONE 前置全驗；before/after 快照；零 LLM）；再依主上裁示砍「默認最新」——viable review 菜單可單選/合併（newer-win + ctx 互檢整批拒 + r 取消零目錄），選號行升級原文/舊譯/新譯/理由四要素（理由池 = result.json issues ∪ rounds final_issues，實證修复 rows 理由空）。parse_selection 擴 4-tuple + -N 剔除。真書演練：131 段落盤 + 重審 ch2 6→2 項 seg12 不再重報；雙源合併 5 行衝突率 0%。全量 2136 passed；spec §Scenario review-apply 全契約入庫。

### Git Commits

| Hash | Message |
|------|---------|
| `e9aacff` | feat(cli): 新增 review-apply 命令——Review 影子修改建议唯一落盘入口（含选号语法扩充） |
| `cbc63be` | feat(review-apply): 来源 selectable/合并——viable 审显菜单砍「默认最新」，行显示四要素 |

### Status

[OK] **Completed**

## 2026-10-26（三）review-apply 成功文案釐清（10-26-review-apply-success-copy）

- AC8 實證：主上把成功輸出「导出物仍是旧文本…重跑 assemble」誤讀為 chapters
  未寫回（實際 5 段已寫進 ch2/ch16 target 逐項驗證 True）。文案問題非行為問題。
- 修：成功首行明示 `已写回 chapters/（ch2、ch16）共 5 段`；快照注記
  `回滚快照，非数据主源`；assemble 提示明示對象為 output/ 產物。四支 CLI
  測試斷言同步（fake service 補 applied[] 行）。42 passed、全量 2136 passed。
- 佐證：套用後零 viable → fail-loud 列排除原因正確；wait ch2 重審完成即新源。

## 2026-10-26（四）review-apply 逐段新鮮度閘 + 舊格式快照鏈（10-26-review-apply-segment-gate）

- 實證動機：套 ch2 一段 → 全書 digest 變 → full-book review 其餘 138 段全凍，
  主上逐章人工 apply 工作流不可用。裁示：segment based diff。
- 改造：viable = completed ∧ changes 非空；`_check_fresh` 全刪；三態判定
  （冪等先於 base，退化 base==suggested 歸冪等）；管線 `_review_net_changes`
  寫出 `base_target`；ctx digest 降級統計；STATUS_DONE 前置閘與座標 SSOT 不變。
- 舊格式支援（主上再裁示「find a way to support old format」）：`_SnapshotChain`
  快照鏈回推——review 後無 apply 觸碰該段 → 可套；有 → 最後一次觸碰的
  before 值；快照缺失/記錄損壞 → 保守 stale。每來源各自 cutoff（共用會誤報
  審校前 apply）；空白源文段按位置語義過濾。三組 RED 驗證均還原。
- 真書：020952（139 建議舊格式）進菜單可套；ch4 drill 舊路 stale→新支援後
  可套；CLI 成功文案含 过期跳过 N 段。57 tests（+SnapshotChain 9 支）、
  全量 2151 passed、ruff 綠。spec §Scenario 同步（舊 row 規則 SUPERSEDED 標注）。
- 檢查 lane：首派因增量中途落降重派；trellis-check 完成。

## 2026-10-26（四）來源閘 status-agnostic + 尾訊息取代註記（any-status / stale-note）

- 主上：「I want all status can apply」。實測真書 10 筆 review：4 筆 running/
  failed/零建議者 `changes` 全 0（`ReviewRunStore` 只在 finish 寫 changes）→
  拔閘不會多出可套內容，但去掉與「changes 為空」重複的狀態閘與誤導文案。
- 改造：`_list_candidates` viable = changes 非空（status 不參與）；
  `_require_completed` → `_require_changes`；剔除理由附真實狀態；候選帶
  `status`，菜單對非 completed 打「未完成」標記（僅提示）。
- 尾訊息拆分（前一日主上裁示）：過期段現値命中別源建議 → `stale_superseded`，
  尾訊息「过期跳过 N 段（其中 M 段已被较新建议取代）」；寫入決策零變更。
- 驗證：64 tests（+7）、全量 2158 passed / 2 個既有 smoke 環境失敗、ruff 綠、
  pinned format 乾淨；真書菜單 4 筆理由改為「没有修改建议（状态 …）」、
  `--review-id review-20261026-083711-342235` 錯誤改為 changes 空而非狀態錯。
- 實作 lane 首次派發撞免費額度上限（Free usage limit reached），改為 parent 直接
  實作（上下文完整、改動有界）。
- 主上另裁示做 salvage（chunks → changes），已列為後續任務。

## 2026-10-26（四）review-apply 搶救通道 salvage（chunks → changes）

- 主上裁示「做 salvage：chunks → changes」。動機實證：中斷 review 的 changes 恆 0
  （ReviewRunStore 只在 finish 寫），但 chunks 裡已有帶完整段落改寫文本的 issues。
- 新增 `trans_novel/pipeline/review_salvage.py`（純讀、零 LLM）：來源優先序
  `rounds/final/initial_issues.json` → `chunks/*.json`；dismissed（candidate_id 或
  位置+detail）一律剔除；同位置衝突留 review_round 大者並計數。
- **索引語義實測校正**：chunk 內 `issues`（後處理）已是全章絕對位置；
  `initial_issues`（模型原吐）是 chunk 內相對位置，須加檔名 `base<起點>`，
  chapter 缺則由檔名補（顯式 null 不猜）。此點若搞錯會整批套錯段。
- 顯式 opt-in：菜單列搶救來源（`[可抢救 N 条]`，選號即同意）；`--all` 需
  `--salvage`（否則計 salvage_skipped + CLI 提示）；`--review-id` 零 changes 有
  殘料未帶旗標即報錯並提示條數；落盤行 `applied[].review_result="salvaged"`。
- 真書（副本 state 演練，不動主上書）：failed `155503` 可搶救 44 條（衝突 2）、
  running `162652` 5 條、`083711` 2 條。`--chapter 2 --salvage` → 寫回 2 段、
  1 段過期且被較新建議取代（184250/211021 對該段建議＝現值，佐證語義正確）、
  summary `salvaged_count=2`。
- 測試：+13（module）+10（service/CLI）= 全量 2181 passed / 2 個既有 smoke 環境
  失敗、ruff 綠、pinned format 乾淨。實作由 parent 直接完成（派遣 lane 撞免費額度）。

## 2026-10-26（四）salvage 事故與修復（指令型建議被當譯文寫入）

- **事故**：真書首跑 salvage（`--all` 選三個中斷來源）套 33 段，其中 **17 段**
  的 `suggestion` 其實是改寫指令（`滑潤度依然极好 → 滑潤度依然極好`、
  `改為「觸感」`、`將「菜鳥」改為「…」`），被當整段譯文寫進 `chapters/`。
- **處置**：用該次 apply 的 `before/ch*.json` 全量回滾 8 章（byte-equal 驗證），
  污染版另存備份；再在 `review_salvage.resolve_suggestion` 加形態守門：
  ① 整段改寫直收；② `A → B` 只在 A 於現譯恰出現一次時 `replace`；③ 指令式
  （`改為`/`將「…」改為`/`（見上條`）直接丟；④ 長度比 0.4–2.5 帶外視 snippet。
  被擋計 `instructional`。守門後真書可搶救 44→20 條（155503 跳過 26 條）。
- 另修：交互菜單選了搶救來源卻仍印「另跳过 M 个可抢救来源」→ `salvage_skipped`
  只在非交互路徑計。
- 測試：module 22（+9 形態守門）+ service/CLI 76；全量 2192 passed / 2 個既有
  smoke 環境失敗、ruff 綠。

## 2026-10-26（四）review-apply `--chapters` 章範圍（10-26-review-apply-chapter-ranges）

- 主上問「--chapter 支不支援範圍」→ 不支援（單 int）。裁示：新增 `--chapters`，
  不動 `--chapter`（translate/review 同名旗標維持單章語義）。
- 實作：`parse_chapter_ranges("2-5,7") -> frozenset`（0 起、含頭含尾、容忍空白/
  尾逗號/重複；空字串與 `5-2`/`a-3`/`3-`/`-3`/`2.5` 一律 ValueError 且訊息含原文）；
  `run(chapters=)` 正規化（與 chapter 互斥）、filter 改章集合、覆蓋檢查抽到
  `if not changes` 之外（請求源沒審過的章＝用法錯，零寫入，未覆蓋章一次全列）；
  `scope` 落盤擴充 `{"chapter": int|null, "chapters": [int]|null}`（單章兩欄皆填）。
- 測試 +13（語法 4 型 + service 5 + CLI 3 + 1 回歸調整）；全量 2204 passed /
  2 個既有 smoke 環境失敗；ruff 綠；pinned format 只動到本次新增 hunk
  （cli.py 其餘漂移屬既有，未動）。
- 真書 drill（零寫入）：`--chapters 5-2` → Exit 1 含原因；`--chapter 2 --chapters 1-3`
  → 互斥 Exit 1；`--review-id 155503 --salvage --chapters 2-5` + 全拒 → 11 筆
  （4 過期/7 冪等，皆為前次已套）→ 訊息「在第 2、3、4、5 章」、未建目錄。


## Session 86: zh_TW 標點契約：引號正典「」＋ prompt 分流
<!-- trellis-session: v=2 fp=16b6be9aac9cddf1 -->

**Date**: 2026-10-27
**Task**: zh_TW 標點契約：引號正典「」＋ prompt 分流
**Branch**: `my-v0.5.1`

### Summary

postprocess 引號正典改「」『』（移除「」→“” 映射，彎引號反向收斂、撇號保留、_CJK 補 」』）；prompts 新增 PUNCT_RULE_TW 並讓 render() 依 is_tw_target(tgt) 分流，PUNCT_RULE 還原為純簡體版；tests/test_newfeatures.py TW 斷言同步。spec 新增 prompts-conventions §25（七段式：正典引號、反向收斂、注入面 53 模板／6 產文佔位、診斷邊界、Wrong vs Correct）＋ §1 分流說明、regional-injection 權威順序、backend/index 索引。驗證：pytest 2208 passed/12 skipped、ruff clean、render 分流指紋實測通過。未結案：seg55 引號消失的階段根因未定位（state 只存最終 target，無逐階段快照；清單中 seg54/55 source 為敘述非對話），需重跑最小批次留證；歷史語料 “”→「」 重跑待批准。

### Git Commits

| Hash | Message |
|------|---------|
| `3db66b3` | feat(punct): zh_TW 標點契約落地（引號正典「」＋ prompt 分流） |

### Status

[OK] **Completed**


## Session 87: review-apply --chapters 章範圍套用
<!-- trellis-session: v=2 fp=eb7bc2f934a48c8e -->

**Date**: 2026-10-27
**Task**: review-apply --chapters 章範圍套用
**Branch**: `my-v0.5.1`

### Summary

--chapter 不吃範圍，裁示新增 --chapters（不動 --chapter，translate/review 同名旗標維持單章）。parse_chapter_ranges("2-5,7")→frozenset（0 起、含頭含尾、容忍空白/尾逗號/重複；空串與 5-2/a-3/3-/-3/2.5 → ValueError 含原文）；run(chapters=) 與 chapter 互斥並正規化，_merge_results/_select_changes（含 salvage 展開）改章集合過濾；覆蓋檢查抽離 if not changes——請求源沒審過的章＝用法錯、零寫入、未覆蓋章一次全列；scope 落盤相容擴充 {chapter:int|null, chapters:[int]|null}（單章兩欄皆填，舊讀者不受影響）。測試 +13（語法/service/CLI），全量 2204 passed／2 個既有 smoke 環境失敗；ruff 綠、pinned format 只動新增 hunk。真書零寫入 drill：非法語法 Exit 1、互斥 Exit 1、--salvage --chapters 2-5 全拒 11 筆全為已套/過期、未建 apply 目錄。spec review-pipeline.md 同步 CLI 簽名/覆蓋規則/Error Matrix/Tests Required。

### Git Commits

| Hash | Message |
|------|---------|
| `7009d25` | feat(review-apply): 新增 --chapters 章範圍（2-5,7） |

### Status

[OK] **Completed**


## Session 88: emotion_gain 三檔落地驗證 + spec gotcha 增補
<!-- trellis-session: v=2 fp=1545a9edcb618300 -->

**Date**: 2026-10-27
**Task**: emotion_gain 三檔落地驗證 + spec gotcha 增補
**Branch**: `my-v0.5.1`

### Summary

10-27-emotion-gain-profiles 收尾：config.yaml 设 language.emotion_gain: loud（全书共用，换书须回拨）并实测载入；Step 4 构造集双档×3 实测差分方向正确（A1/E1 faithful 3/3 added→amplified 0/3；D 组命题型增译两档 3/3 拦；faithful 14 issues×3 轮一致），报告在 task research/step4-report.md；Step 5 真书 ch5 seg40 loud 档重审不再报 added（review-20261027-143028-855226），正式译文本就保留「啊……完了……」无需 apply。主 commit 8a83f2a（22 档）+ 任务归档。向 PM 解释该 review 另 3 条 issue：seg20 少女→女孩年龄语感、seg55 起引号系统性漏失（~40 段，需专门根因排查任务，勿走 review-apply 单段修）、seg97 あげてあげない 语用反转。bd9ad79 spec 增补 3 条实证 gotcha：STRATA_API_KEY 只在 ~/.bash_profile 非互动 shell 须手动 export；ad-hoc 脚本禁 Config() 预设值须 Config.load+model_copy；index 补挂 §24。踩坑实录：Config() 预设 provider=deepseek 错杀验证脚本。未决：seg20/seg97 走 review-apply 选号；引号漏失根因排查开轻量任务。

### Git Commits

| Hash | Message |
|------|---------|
| `8a83f2a` | feat(prompts): 情緒增益檔位 emotion_gain（config 三檔 + 八模板注入） |
| `bd9ad79` | docs(spec): 增补 3 条 2026-10-27 实证 gotcha 至 backend spec |

### Status

[OK] **Completed**


## Session 89: seg55 引號漏失根因定案：Translator 端不合規 ＋ 確定性補引號落地
<!-- trellis-session: v=2 fp=32ad35d87502a45d -->

**Date**: 2026-10-28
**Task**: seg55 引號漏失根因定案：Translator 端不合規 ＋ 確定性補引號落地
**Branch**: `my-v0.5.1`

### Summary

以免 LLM 法證把「seg55 起引號系統性漏失」從猜測變實證定案：merged/llm_pairs_*.jsonl 每行 request.stage 標階段，用 re.findall(r'\[(\d+)\] ([^\n]+)') 取批次源文與 json.loads(response)['translations'] 等長對位（本書 155 批全部等長、6335 條），實測正式語料源文含「 3015 段 → 譯文含「 0、含 “ 2761、零引號 254；漏失 312 段中 295（94.5%）Translator 原始回應即無引號，17 段 raw 有引號（13 為舊 postprocess 『』→‘’／」→” 字形轉換、4 屬後續重譯覆蓋標 [INFERRED]）；本書 Polisher 呼叫 0 次＋無 reviews/applies＋polished=True 0 段 → polisher 與 review-fix 未參與，推翻昨日 10-27-zh-tw-punct-rules/research/seg55-quote-loss.md「語料不足以定位階段」。兩個踩坑：判有無引號必測全集合「」『』“”‘’"'（只測左引號 A 桶 7→17 誤判）、日誌可能比 target 舊（raw 與 target 不同句＝另一輪）。主上裁 A+C：postprocess 確定性補引號（三條件：源文完整外殼「…」∧譯文零引號字形∧非空；只加首尾字元不刪不截；行內詞語級與「…」他說型不補；實測覆蓋 242/243、行內型全書僅 1 段故 YAGNI 不做語義級插入）＋ punct_dialogue_quotes_restored {chapter,candidates,repaired} 事件走既有 runtime.log_event；否決 B 重譯 254 段（燒 LLM、改措辭需重審、不保證不再漏）與只偵測不修。normalize_zh_segments 新增選填 sources（None 時逐字相容、不就地改輸入、cont 組首補「 末補」、長度不符 ValueError），三個呼叫點 translation.py:740-778/annotations.py:208-217/docx_styles.py:187-196 一律傳 sources；測試 +11 條入 tests/test_newfeatures.py::TestPunct（未開新檔）。驗證：pytest tests/ → 2219 passed 12 skipped 73 subtests（基線 2208）、ruff 全綠、唯讀語料回放 21 章 candidates=242 repaired=242、零引號邏輯段 3549→3307、以「開頭段 0→2939（2697 字形收斂＋242 補回）、全章冪等、sources=None 路徑 3549 未退化；state/ 零改動。spec：新檔 llm-io-forensics.md＋index 索引，prompts-conventions §25 補確定性補引號契約（含 10-27 原「禁 postprocess 增刪引號」的放行例外）。踩坑：trellis-implement 子代理仍 Free usage limit reached，故 orchestrator 直接實作。未決：語料 254 段落地需批准重跑（會連帶把全書 “” 收斂成 「」，改 3236 段）、242 段補引號人工抽樣僅看 6 段、93 個 active 任務清理暫緩。commit 9bb7dac（15 檔）。

### Git Commits

| Hash | Message |
|------|---------|
| `9bb7dac` | feat(punct): 確定性補引號＋翻譯端零引號偵測閘（seg55 根因落地） |

### Status

[OK] **Completed**


## Session 90: editor notes 編者註記層：preset 驅動平行註記層落地（語文教學＋R18 補充）
<!-- trellis-session: v=2 fp=4ea424c467fb0ea8 -->

**Date**: 2026-10-28
**Task**: editor notes 編者註記層：preset 驅動平行註記層落地（語文教學＋R18 補充）
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

以 preset 驅動的平行編者註記層落地：註記存 `Segment.meta["editor_notes"]`（meta 既有欄位零遷移），譯文 `target`/polish 等長/review 判準/postprocess/A2 annotation 子系統全部不動，R18 補充永不進正文。二輪規劃定案（用戶否掉我原 off/lean/full 三檔設計——preset 才是正確 SSOT 單元）：`language.editor_notes` 總閘＋`editor_presets` 分閘（未列預設 off、未註冊 key ValueError fail-loud 防拼錯靜默失效）；code registry `EDITOR_NOTE_PRESETS`（EditorNotePreset=key/kind/persona_clause/action_clause/marker_label，preset:kind 1:1 import fail-loud）；首發 `preset_translator_master`→lang_teaching（翻譯教授×日本語教育專家→〔編注〕）、`preset_R18_female_master`→r18_supplement（性社會學×兩性心理學×R-18女性情色編輯，沿用 prompts.py:696 先例血統→〔編補〕）。產生＝候選點觸發兩階段（cheap 偵測批→strong 生成批按 kind，批內 0-based index）；三閘校驗比照 analyzer（quote source 字面命中/控制字符/白名單；越權欄剝離不丟條＝LLM 輸出保護契約，lane 偏差裁決）；冪等＝只替換本輪候選段的啟用 kind 舊註記（provider 失敗不清存量）、非啟用 kind 保留、渲染端復閘＋按啟用 kinds 再過濾（關閉 preset 殘留不洩漏）、啟用集空 byte-identical。掛點 review 後（run_review 尾＋_finish_steps_locked）＋獨立 `editor-notes --chapter N` 指令共用 EditorNotesService SSOT。渲染三路徑（模板回填/章節重建/html 模板）共用 epub_note_plan/chapter_note_blocks：真腳注 noteref＋章末 aside＋xmlns:epub 條件宣告；txt 段尾〔編注/編補〕bilingual 只掛譯文側；首版只渲染 epub/txt。踩坑：trellis-implement 子代理全程 Free usage limit（~11h），Lane 3 掛一半改 orchestrator 接手補測試；dry-run 被既有髒 config 擋——`review_clean_confirmations: 4` 违反 committed le=2（任何 CLI 都掛、test_cli 紅根因），回 2（le=2 下 4 意圖從未生效），同檔 fix_max_rounds:4 合法保留他人實驗。實證 ch6（294 段）：5 候選段 7 條註記（51.6k tok/14 呼叫，候選觸發生效全書估 ~350k tok）；教學條含「〜したんだが？」語用對比、R18 條含おま×こ censorship 替字/擬音修辭/膣壁褶襞生理說明；渲染 mono 7=bi 7 處（原文側零掛註）、epub noteref 7＋aside 7 真腳注非降級；重跑冪等＝寫7/替7、byte-identical、LLM 快取命中零新呼叫 0:00:00。全量 pytest 2173 passed（排除 worktree 已知髒 test_docx/test_cli/test_glimmer）。spec：prompts-conventions §28＋index 掛行。限制：orchestrator 588 行超 <500 目標（只佈線）；html/pdf/docx 渲染、yaml 內聯自創 persona 後續任務。commit 9be4c06（28 檔 2832 行）；cli.py 用 add -p 與 review-apply hunk 分離、config.yaml 只入總閘區塊（fix_max_rounds hunk 留工作樹）；git_commit_msg 保留 review-apply 草稿待另批。未決：全書 21 章產生須批准（估 ~350k tok）；代碼 review 因 sub-agent 用量上限改以逐 lane 對抗性審查＋全量回歸取代。


### Git Commits

| Hash | Message |
|------|---------|
| `9be4c06` | feat(notes): 編者註記層 editor notes（preset 驅動平行註記層，語文教學＋R18 補充） |

### Status

[OK] **Completed**


## Session 91: r18 preset 男凝化：文學(編描)＋攻略(攻略)雙 preset 與四段因果鏈契約
<!-- trellis-session: v=2 fp=e456b1ba7be5b302 -->

**Date**: 2026-10-28
**Task**: r18 preset 男凝化：文學(編描)＋攻略(攻略)雙 preset 與四段因果鏈契約
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

r18 編者註從學術教授人設改男凝創作雙 preset（主上原話「不要新教授，要 AV導演/編劇/PUA/官能作家，寫刺激→性開關→性感受→性反應，越詳細越好」）：registry 新增 preset_R18_literary_master（kind r18_literary／「編描」，男凝AV導演×官能小說家，action 內嵌四段因果鏈＋男凝描述體第三人稱＝鏡頭語言感官詞彙禁第一人稱攻略）＋ preset_R18_coach_master（kind r18_coach／「攻略」，PUA大師×AV編劇，可對男讀者點訊號判讀實戰含義）；兩者皆嚴禁主張改寫正文。對抗性審查三點（偽科學斷言三閘不防 text 真實性、PUA 滑實戰教学口吻、與編輯客觀腔張力）經問答裁決：拆兩 preset、男凝描述體、建輕量任務。關鍵裁決偏離 prd 初稿：舊 preset_R18_female_master 不翻 kind/marker，原樣降級 LEGACY 可選——已付費 ch6 學術編補開閘即續渲染、測試零翻修（prd 記 DEPRECATED-by）。改動面驗證「擴展=registry 加一條+config 加一行」契約成立：config 分閘校驗/三閘/冪等/渲染/pipeline 全部零邏輯改，detect 判準 2→4 型別（三 r18 共享明確性描寫場景閘＋寧缺毋濫）。踩坑：新 run 端到端測試 fake handler 把生成批 index 回成全局段 index（1）——生成批 index 是批內 0-based（每 preset 批只含該 kind 段），回 1 越界被丟；改回 0 即綠。ch6 dry-run 副作用先報主上：lang_teaching 會被快取命中替換（byte-identical 零成本）、5 條 legacy 編補因 kind off 保留與新編描/攻略並存（四標記混渲）。測試：registry 斷言四 preset＋因果鏈術語逐項在場＋四 marker 標籤；run 加雙 preset 端到端案例；無 prompt 專門測試檔（調度硬約束）。驗收 editor-notes 64 passed、全量 2174 passed/12 skipped、ruff 綠。spec §28 標題/preset 條/prompt 條/渲染 markers 四處同步＋index 掛行。commit 6927186（12 檔 242 行；config.yaml add -p 只取 editor_presets hunk，fix_max_rounds:4 他人實驗留工作樹）。未跑：實書男風註記 dry-run（~50k tok，主上裁示後另跑）；全書 21 章仍未跑。


### Git Commits

| Hash | Message |
|------|---------|
| `6927186` | feat(notes): r18 編者註改男凝創作雙 preset（刺激→性開關→性感受→性反應鏈） |

### Status

[OK] **Completed**


## Session 92: editor notes 硬化：P0 資料遺失實測修正＋章級併發＋notes 升一級 step（前置於 review）
<!-- trellis-session: v=2 fp=cdab51c1cab2d181 -->

**Date**: 2026-10-29
**Task**: editor notes 硬化：P0 資料遺失實測修正＋章級併發＋notes 升一級 step（前置於 review）
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

以 code-review 兩軸＋geju/goudi 審查 editor-notes 層（固定點 9be4c06~1，spec＝兩份 prd），查出四缺口並全修。P0（唯一不可逆）：舊 `_apply_notes` 以「本輪候選段」為替換範圍，而 `_ask_json` 失敗回 `{}` 與「模型判定不需要」同形 → provider 一次失敗就刪掉候選段已付費註記。不是推論：probe 實測 detect 成功＋generate 拋錯 → notes_replaced=1、seg1 notes=None；修後 replaced=0、舊註記完整。修法：`generate_batch` 回 `GenerationBatch(notes_by_position, ok)`，`_ask_json(default=None)` 區分失败/空結果，回應非 list／notes 非 list／回應全被三閘擋掉一律 ok=False；`_apply_notes` 替換條件改 (段,kind) 成功集合 `succeeded: dict[int,set[str]]`——失敗批保留、成功回空仍移除（既有語意不回歸）。P1：`run_steps`/`run_all`/`run_review`/`run_assemble` 回傳統一帶 `editor_notes` 摘要（關閉 None），translate 印「編者注记 N 条」，解決使用者跑完 pipe_p2 看不到狀態（2026-10-28 困惑根因）。P2：新 `pipeline.editor_notes_concurrency`（1–8 預設 1，live config 2）；wave 內 worker 只唯讀 load+LLM、主線程依章序 _apply_notes+save+事件（比照 chapter-bible-reconcile §10）；測試鎖 =1 與 =2 章節 JSON 逐位元組相同。P3：主上中途修正「editor-notes 不需要在 review 後才能跑」→ notes 進 ALL_STEPS 且位置移到 review **之前**（只依賴 translate+polish），`run_all` 依 config.editor_notes 加 step，`run_review` 移除隱式 hook（review 指令不再順帶跑），`translate --notes/--no-notes` 覆寫、--chapter 併用報錯（CLI 實測）。踩坑：`config.language.editor_notes` 不存在——Config 是扁平模型（editor_notes 直掛 Config），contract 測試立刻炸 AttributeError；`_orchestrator` spy 未 mock `_editor_notes` 導致 `assert_not_called` 落在真函式（改 patch.object）。測試 +8 案、修正 2 條既有 contract 斷言。全量 2321 passed/12 skipped（先前排除的 test_docx/test_cli/test_glimmer 因上一輪 config 修復已轉綠，本次一併跑）、ruff 綠。spec：§28 冪等→(段,kind)、掛點/回報/併發三段、orchestrator-architecture 領域表＋ALL_STEPS 條。commit 07dacc4（19 檔；cli.py 8 hunks、config.yaml 僅 concurrency 行，review-apply 全排除）。未做：實書重跑驗證新 kind（~50k tok，等主上指示）；審查殘留清理清單（orchestrator 588>500、editor_notes_run 命名、_pack_batches 三處重複、EditorNote.at 無消費者、繁簡 docstring 混用）未動，屬另案。


### Git Commits

| Hash | Message |
|------|---------|
| `07dacc4` | fix(notes): 生成失敗不再清空既有註記＋章級併發＋notes 升一級 step（不依賴 review） |

### Status

[OK] **Completed**


## Session 93: r18 三 preset 職能拆分＋進度感知 (10-29-r18-note-roles-split)
<!-- trellis-session: v=2 fp=f51cf812e772bc03 -->

**Date**: 2026-10-29
**Task**: r18 三 preset 職能拆分＋進度感知 (10-29-r18-note-roles-split)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: r18 三 preset 職能拆分＋進度感知（10-29-r18-note-roles-split）

**Commit**: `4099b6e` refactor(notes): r18 三 preset 職能拆分（文義／實戰／女角反差弧）＋偵測判準互斥化＋進度感知（17 files；config.yaml 僅 stage female 行，`review_fix_max_rounds: 4` hunk 留在 working tree 屬另一實驗）。

**主上 6 點需求落地**：①反差三軸（肉體/心理/言語，階段差不寫結論）②痴女風格長在角色基線（同一人的崩壞非換角色）③偷看原文進度（統掃 digest 強制記 per-pair 性進度＋生成端注入【本章梗概】【本章角色】【章內上下文】；進度未到＝「很想要但停住」三軸演出想要）④女性性心理學/性生理機制根據⑤全火力（器官/體液/淫語直寫，僅註記層）⑥可擬 1–2 句台詞（GENERATE_SYSTEM 規則 3/7 kind 例外）。

**關鍵教訓（實測校準）**：
- run 1（嚴判準）：77 段僅 4 候選、coach/female 零候選——「純呻吟不列」殺掉 coach 訊號判讀本職；「進度貼合」放在偵測端錯置（舊 digest 無 per-pair 進度→偵測判不了→全滅）。校正後 run 2 female 2 條落地且品質正中需求。
- **沉澱原則**：偵測端（cheap、無上下文）只守「有沒有素材」；「寫到什麼深度、停在哪」由生成端守。
- **殘留缺口（主上裁定接受）**：偵測端決定論性（prompt 不變→回應不變），segs 15/21/74 穩定不被提出→4 條舊生理註記（Cooper 韌帶/副交感/不應期）永久殘留；「全書重跑自然覆蓋」被證偽（同 prompt 同結果）。既有註記段無 revisit 機制——留待未來任務（--refresh 或強制回爐）。

**驗收**：全量 pytest 2325 passed / 12 skipped（含 glimmer live 煙霧轉綠）；ruff 綠；ch12 實跑 14 條（lang 2／literary 4／coach 6／supplement 2），female 段（seg14/seg1）反差弧停點正確、零禁詞。

**Follow-ups**：全書重跑（~500k tok，主上決定成本）；既有書 digest 重生（無 per-pair 進度）；stale 註記 revisit 機制；deferred cleanups（orchestrator 588 行、`_pack_batches` 與 dialog_attribution 重複、`EditorNote.at` dead field、docstring 繁簡混用）。


### Git Commits

| Hash | Message |
|------|---------|
| `4099b6e` | refactor(notes): r18 三 preset 職能拆分（文義／實戰／女角反差弧）＋偵測判準互斥化＋進度感知 |

### Status

[OK] **Completed**


## Session 94: editor-notes --clear 回爐閘 (10-29-editor-notes-clear)
<!-- trellis-session: v=2 fp=62a78088c7cb3627 -->

**Date**: 2026-10-29
**Task**: editor-notes --clear 回爐閘 (10-29-editor-notes-clear)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: editor-notes `--clear` 回爐閘（10-29-editor-notes-clear）

**Commit**: `fa16c1a` feat(notes): editor-notes 新增 --clear／--yes 回爐閘（舊註記唯一 revisit 路徑）

**病灶（實證）**：偵測端決定論性（同 prompt → 同候選）造成缺口——既有註記段一旦偵測不再提出，
無任何 revisit 路徑。ch12 三連 run 穩定不提出 segs 15/21/74 → 4 條契約違反舊生理註記
（Cooper 韌帶／副交感／不應期）永久殘留；「全書重跑自然覆蓋」被證偽（同 prompt 同結果）。

**交付**：`editor-notes --clear` 先清範圍內**啟用 kind** 既有註記再整輪重生（非啟用 kind 保留，
對齊「降級不刪」）；未帶 `--yes` 為預覽閘（只報數量＋0 次模型呼叫＋狀態逐字不動）。
**先清後跑＝明示資料損失**（P0 只保護非 clear 路徑），已寫入 help 與 spec。
新增 `count_chapter_notes(only_kinds=)`／`clear_chapter_notes`、`editor_notes_cleared` 事件、
摘要 `notes_cleared`／`clear_preview`／`ran`。主流程 hook 預設 clear=False（非 clear 路徑逐字不變）。

**驗收**：ch12 預覽列 14 條 0 呼叫 cmp 逐字不變；`--clear --yes` cleared total=14、禁詞殘留 0、
重生 4 條（coach seg1/seg3、supplement seg1/seg14）品質合格。全量 2326 passed／12 skipped、ruff 綠。

**使用須知**：單次 `--clear --yes` 只產出本輪候選（ch12 14→4）；恢復密度需 clear 後再跑
不帶 clear 的 run 累積。

**Follow-ups**：①**字形純化**（主上已選開新任務）：註記文字混入簡體（節奏／反复／接纳／于），
clear 前 13/14 條既有註記亦有 → 生成端問題，非 clear 造成；②全書重跑（~500k tok）；
③既有書 digest 重生（無 per-pair 進度）；④ch12 密度累積（再跑 1–2 輪）。


### Git Commits

| Hash | Message |
|------|---------|
| `fa16c1a` | feat(notes): editor-notes 新增 --clear／--yes 回爐閘（舊註記唯一 revisit 路徑） |

### Status

[OK] **Completed**


## Session 95: LLM 中文產出字形純化 (10-29-llm-zh-glyph-purity)
<!-- trellis-session: v=2 fp=d070f97b7d596d97 -->

**Date**: 2026-10-29
**Task**: LLM 中文產出字形純化 (10-29-llm-zh-glyph-purity)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: LLM 中文產出字形純化（10-29-llm-zh-glyph-purity）

**Commit**: `6e5855d` feat(postprocess): LLM 中文產出字形純化（zhconv s2t＋日文保護區，7 寫回點）

**病灶（實測該書 21 章）**：`editor_note.text` 污染 51%（92/177）、章梗概 21%（7/32）、
書級 analysis 1/1、定稿譯文 0.4%（含「徹彻底底」）。

**交付**：`postprocess/glyph.py::purify_zh_glyphs`（zhconv＝既有依賴、語言閘 is_tw_target、
含假名 CJK 連續段逐字保護、冪等、1:1 長度守恆、zhconv 異常原樣保留）。歧義字交
zhconv 片語字典（心里→心裡）。實測依據：zhconv 對發/経/実/範囲天然安全，但
`会うために会った`→`會う…`、`売却`→`売卻` 會改壞日文引文 → 必須整段保護。
掛點 7 處只在寫回層（RunStore 不收口）：譯文五點經 `PipelineRuntime.purify_target_text`
（標點規範化之後；標點關閉分支補純化；echo 守衛仍用純化前 raw target）、註記三閘後
只轉 text（quote 不動）、analyzer digest×2＋analyze()＋scope（源語字面鍵
source/reading/quote/evidence/literal 跳過）。範圍＝只管新產出（主上定案，不做既有
state 修復）。

**驗收**：純函式 9＋analyzer 4＋agent 1＋寫回點 1 測試綠；全量 2341 passed/12 skipped、
ruff 綠；ch12 `--clear --yes` 新生成 5 條真簡體污染 0（掃描字集假陽性 `奏` 已剔除）。
**已知殘留（如實）**：保護區外無假名相鄰日文漢詞仍轉（会社→會社）；zhconv 表外日本
新字（体）完全不轉——ch12 僅剩「体に入っている」一處。

**工程備註**：工作樹混入未提交的 **AC9（10-28 review-apply unresolved_issues 措辭，
review_apply.py＋test_review_apply.py 共 148 行）**——本 commit 用 `git apply --cached`
逐 hunk 只收純化 hunk，AC9 留待其所屬工作流提交（未提交原因不明，接手先查所屬任務）。

**Follow-ups**：①r18_supplement 沉浸化（主上已批新任務：純意識流/零旁白/三態加料/
術語禁入文/detect 升 strong，病灶實例 ch12 seg0「交感神經的驚嚇閾值」教科書體）；
②AC9 歸屬確認與提交；③全書重跑（~500k tok）；④既有書 digest 重生。


### Git Commits

| Hash | Message |
|------|---------|
| `6e5855d` | feat(postprocess): LLM 中文產出字形純化（zhconv s2t＋日文保護區，7 寫回點） |

### Status

[OK] **Completed**


## Session 96: r18_supplement 沉浸化＋編導 kind＋正交化＋detect strong (10-29-r18-supplement-immersion)
<!-- trellis-session: v=2 fp=abc124dfc34821b0 -->

**Date**: 2026-10-29
**Task**: r18_supplement 沉浸化＋編導 kind＋正交化＋detect strong (10-29-r18-supplement-immersion)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: r18_supplement 沉浸化＋編導 kind＋正交化＋detect strong（10-29-r18-supplement-immersion）

**Commit**: `ed107a3` feat(editor-notes): r18_supplement 沉浸化（第一人稱意識流）＋新 kind 編導拆解＋detect 升 strong

**病灶實證**：ch12 舊編補＝第三人稱生理課（「交感神經的驚嚇閾值」「不应期未完全啟動」
「【五感與身體即時接收】」段落標題＋「此處是…需補寫的是」編輯旁白）；機制分析類內容
（客观機制拆解）與女角主觀自述混在同一條＝結構根因。

**交付**：
- `preset_R18_female_master` 重寫：嚴格第一人稱意識流（代詞隨口癖）、零旁白、禁【】/編號、
  全文目標語言（禁假名/日文擬音，引台词照譯文逐字搬）、機制無痕（術語禁入文、只準體感
  語言＋≤1 半吊子詞）、三態加料契約（未插入只三軸想要/中途態只小動作/已插入加好加滿）、
  意淫三條＋力度兩段曲線（開關自開/超前伏筆/慕強想被強迫；溫柔啟動→開了被壓著強制高潮，
  順序不可逆）、原文五感線索優先、場面事實原文優先、單條 400→800→1200 字
- 新 `preset_R18_director_master`→`r18_director_supplement`（編導）：第三人稱編導拆解
  （這一拍幹活→逐拍應答儀表板→手法對位→下一拍指令照力度曲線），≤400 字
- kind 去互斥改正交（主上裁決）：各條獨立鏡頭、同段多條並存互不否決、各自證據門檻保留；
  detect 規則 3 正交語義、判準 5 新增 director、判準 3 補 coach↔director 對照句
- detect tier cheap→strong（實測 cheap 漏提 ch12 segs 15/21/74；strong 後 20 條全 strong）
- 統掃 digest 增逐角色衣著/道具狀態（防「已全裸卻寫裙子往上推」捏造），上限 300→400

**驗收**：全量 2343 passed/12 skipped、ruff 綠；ch12 四輪實書——round-4 收口：10 條註記、
術語/旁白/【】零命中、**假名 0**（round-3 有 19）、長度全 ≤1200、hint 軸（路人/怕被看見/
海報）貫穿、兩段曲線換檔可見、seg3 三 kind 正交並存。
**殘留（如實）**：seg≥24 原文已全裸，seg74 仍寫裙子布料——ch12 原文對幕間重新穿衣無字面
實據，待 digest 衣著欄重生釘死；strong 非決定論致候選 10-11 條波動。

**雙軸審查（code-review skill，Standards＋Spec）**：硬違反 2（舒适/行爲）已修；Spec 軸 5 項
已修（判準 3 對照句、analyzer docstring ≤300 殘留、意淫②病句、場面事實×意淫未調和、正交
裁決未入 PRD）。已知缺口記錄不修：detect 判準與 registry 雙份文案無測試互鎖；判準 3/5 證據
近重疊（正交下雙發＝成本非品質）。

**架構判斷（geju/goudi）**：Trap＝把品質問題一路往 action_clause 堆（單條已 700+ 字），
而長度/事實類約束在 prompt 是**不可執行契約**（llm-output-preservation 禁丟棄）。Clean
target 四刀＝①digest 結構化 state 欄位（衣著/道具成強制注入欄）②clause 拆契約條目清單
（每條 ≤40 字、可測試鎖）③長度改生成端分批而非截斷 ④detect 判準由 registry 生成（消雙
SSOT）。First proof＝條目化後 ch12 三指標不退步；Stop rule＝再兩輪 prompt 加碼不穩即停。

**範圍**：不含 config.yaml（本地無關 hunk）、不含 AC9 未提交改動（review_apply.py＋
test_review_apply.py 148 行，其所屬工作流另行提交）。

**Follow-ups**：①全書重跑（strong-detect＋director 後成本 +30–50%）②既有書 digest 重生
（衣著/道具欄才生效）③AC9 歸屬確認與提交 ④架構四刀（下一任務）。


### Git Commits

| Hash | Message |
|------|---------|
| `ed107a3` | feat(editor-notes): r18_supplement 沉浸化（第一人稱意識流）＋新 kind 編導拆解＋detect 升 strong |

### Status

[OK] **Completed**


## Session 97: 章節摘要單一 digest 契約 razor 重構 (10-29-chapter-digest-contract-razor)
<!-- trellis-session: v=2 fp=7e2246f417d7bc3f -->

**Date**: 2026-10-29
**Task**: 章節摘要單一 digest 契約 razor 重構 (10-29-chapter-digest-contract-razor)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: 章節摘要 prompt 收斂——單一 digest 契約（10-29-chapter-digest-contract-razor）

**Commit**: `95812bc` refactor(digest): 章節摘要單一契約——digest/state 各自 400 字、主備援同源、來源可觀測

**方法**：第一性原則＋對抗性審查＋`hai-razor`（razor 目標＝章節摘要 prompt 層）＋
`code-review` 雙軸（Standards/Spec）＋`geju`/`goudi`（開框→落地）。

**razor 判定與落地**：
- **B 備援吃同一份契約**（Merge）：實證漂移＝衣著/道具欄只進主產出，備援觸發時下游
  editor-notes 直接失去該欄。抽 `_DIGEST_PLOT_SPEC`/`_DIGEST_STATE_SPEC` 共用。
- **單一長度常數**（Replace）：`DIGEST_MAX_CHARS`(400)＝情節 summary；
  `DIGEST_STATE_MAX_CHARS`(400)＝**每個主要角色**的 state（逐項預算，整章不設總量）。
- **同名異義改名**（Replace）：`runstore.source_chapter_digest`→`source_content_hash`
  （內容雜湊 vs LLM 散文）；持久化 key 不動、零遷移。
- **條件句合併／刪儀式字**（Merge/Delete）：「首欄」刪、兩條件句併為狀態段。
- **來源可觀測**：`meta["source_digest_source"]`＝`analyzer`/`fallback`。
- **去魔數**：`DIGEST_SOURCE_WINDOW`(8000)／`NOTE_CONTEXT_WINDOW`(12000) 具名，值不變。

**主上裁決（本輪關鍵澄清）**：「400 不是整章上限」——情節 summary 一項 400；`state` 為
`{角色名: 狀態}`，**每角色各自** 400；路人、一次性登場者不記；只寫原文明寫，沒寫寫「未述」。
落盤 `meta["source_state"]`（dict），editor-notes 生成端新增【本章狀態】注入。

**實測（ch12 備援 fast tier，5 次迭代）**：首跑 400 字被清單吃掉且缺衣著欄（falsifier）→
純散文規則 → 情節篇幅預算 → 拆兩欄 → per-character：digest 295 字；
state `{駿馬:145, 菜實:181}`，路人/老嫗未成條目，衣著細節如實「原文未述」。
**殘留（如實）**：fast tier 對結構欄服從度不穩（首跑缺欄），靠同源契約＋純散文/篇幅規則＋
來源標記三層緩解；硬保證（editor-notes 不吃 fallback digest）留 follow-up。

**驗收**：全量 2347 passed/12 skipped、ruff 綠；`tests/test_scope_skip_consistency.py::
TestChapterDigestSingleContract` 4 條（同源契約、逐角色截斷吃常數、備援字形純化、
fallback/analyzer 標記）；`test_glimmer_zhtw_smoke` 曾在全量偶發失敗、單跑通過（外部 API）。

**範圍**：不含 config.yaml（本地無關 hunk）、不含 AC9 未提交改動（review_apply.py＋
test_review_apply.py 148 行）。

**Follow-ups**：①editor-notes 不吃 fallback digest（硬保證）②全書 digest 重生（新 state 欄
才生效）③`book_synopsis` 吃 400 字 digest 的成本觀察。


### Git Commits

| Hash | Message |
|------|---------|
| `95812bc` | refactor(digest): 章節摘要單一契約——digest/state 各自 400 字、主備援同源、來源可觀測 |

### Status

[OK] **Completed**


## Session 98: r18 P1 引台詞禁假名＋錨點保護 (10-29-r18-kana-and-glyph-p1)
<!-- trellis-session: v=2 fp=b61ffb616954212d -->

**Date**: 2026-10-29
**Task**: r18 P1 引台詞禁假名＋錨點保護 (10-29-r18-kana-and-glyph-p1)
**Branch**: `my-v0.5.1`

### Summary

Session summary was not supplied.

### Main Changes

## Session: r18 P1——引台詞禁假名＋殘留觀測＋glyph 保護區收斂（10-29-r18-kana-and-glyph-p1）

**Commit**: `454d5fc` fix(prompts,glyph): 引台詞禁假名硬句＋殘留只觀測＋保護區逐字收斂

**病灶（全書 39 章 210 條註記實測）**：①引台詞照譯文未生效 19/39 supplement 仍抄日文原形
（「ひああっ」「ばかばかばか、駿馬くんのばか」）；②purify 含假名保護區太寬，緊鄰日文的
中文簡體字被放過（グリグリ的拟态语双义层）；③director 1/45 用「此處是」編輯旁白。

**交付**：female/director 引台詞禁假名硬句；kana/旁白**只觀測**（`editor_note_kana_residue`
含半角片假名、`editor_note_narration_residue` **只掛 female**——director 規則 3 反而示範
「此處……」）；glyph 保護區改逐字（`_JP_AMBIGUOUS` 75 字由 zhconv 實測推導，其餘照 s2t）；
detect 規則 2 改「不要硬加」（主上否決每章硬加，seeding 全撤）。

**雙軸審查（Standards＋Spec）修 12 條**：P0 旁白掛錯 kind、digest 仍准出截斷（改
`digest_over_cap` 事件）；P1 detect 判準 3/4 漂移與自撞、空指向參照、曲線 vs 硬界、
進度貼合措辭；Spec HIGH 代詞示例 `あたし` 自撞禁假名、director 缺引台詞硬句；MED 想像層
下限、備援 state 鍵純化；LOW 條件閘、去重、臺詞/JSON 示例/半角/守衛清單。

**主上點名「razor 把 high-entropy term 抺成骨架」**：AST 還原 9 版真實 prompt 文字比對，
確認 **3 錨點在 95812bc 遺失**（「衣服已全部脫除」「裙子仍穿好」「已全裸卻寫裙子往上推」），
另 2 處決策語被稀釋（露骨言語、拿不準就不列）→ 全部補回。防再犯：`TestPromptAnchorLock`
（4 條逐字鎖錨點）＋錨點帳 `anchor-ledger.md`＋spec §28「prompt 重構的錨點保護」條。
撤回兩條會刪錨點的 razor 提案（五感→場面事實、反差弧→痴女基線）。

**驗收**：全量 2373 passed / 12 skipped（排除外部 API smoke）、ruff 綠。
**Follow-ups（P2/P3）**：detect 判準由 registry 派生（消雙 SSOT）、coach×director 重疊量測、
female clause 2531 字條目化。


### Git Commits

| Hash | Message |
|------|---------|
| `454d5fc` | fix(prompts,glyph): 引台詞禁假名硬句＋殘留只觀測＋保護區逐字收斂 |

### Status

[OK] **Completed**


## Session 99: r18 精簡版：DIRTY WORD＋禁文藝腔＋海明威式（ecd765）
<!-- trellis-session: v=2 fp=3026f4a8b22bdfaf -->

**Date**: 2026-10-30
**Task**: r18 精簡版：DIRTY WORD＋禁文藝腔＋海明威式（ecd765）
**Branch**: `my-v0.5.1`

### Summary

Session 99: r18 精簡版落地。證據：v2 融會重寫把 454d5fc dense canonical 句抺成摘要腔（輸出文藝化、男凝 6 處→1 處），主上叫停『從 head 精簡』；四檔還原 454d5fc 後最小編輯疊五點——DIRTY WORD 火力全開（動詞級：操/幹/被操壞）、兩張詞表（可用白話淫語＋禁文藝借代對照：兩坨肉→奶子/腿心→小穴）、禁文藝腔（髒多於美）、表恥裡無恥等 v2 錨擱置（負向斷言鎖）、海明威句一字不漏、保留兩段曲線＋春夢錨（溫柔愛撫/被壓著強迫）。female 2543→2957/coach→305/director→858；禁文藝腔只進 prompt 不做結構閘。全量 2375 passed/12 skipped、ruff 綠；commit eced765（9 檔）。待辦：ch12 --clear --yes 重跑驗證髒度與借代清零。教訓：razor/重寫不得把 canonical 高熵句抺成摘要——錨點鎖＋負向斷言雙防。

### Git Commits

(No commits - planning session)

### Status

[OK] **Completed**


## Session 100: EPUB 三層語意輸出：對話泡泡＋編注卡片（29ec35b）
<!-- trellis-session: v=2 fp=epub-dialog-bubble -->

**Date**: 2026-11-01
**Task**: `.trellis/tasks/11-01-epub-dialog-bubble-note-card`
**Branch**: `my-v0.5.1`

### Summary

Session 100：EPUB 產物從「全部 <p>」改三層顯性語意——①會話文 `<fieldset class="tn-dlg">` 泡泡（判定 = `meta.speaker` ∪ 原文 `「`/`『` 開頭；實測缺口 bookA 30/bookB 154；無 speaker 走 `tn-dlg--anon` 無 legend）；②編注腳註整套退役（noteref/aside/EPUB_NOTE_NAMESPACE 全刪），改行內內縮 `<blockquote class="tn-note">` 卡片，插在 `</p>` **之後**（blockquote 在 p 內非法巢狀）；③排版基線 1em 首行縮排（含負 text-indent 掛 `「`、邏輯屬性對直書軸、樣式只能靠寫盤後 zip 重寫——**實測 ebooklib 丟 `item.content` 的 `<style>`**）。主上追加：匿名泡泡也上框（R2b 引號補位）、三段縮排契約（會話文 `「` 自帶 1em；A 變體）。契約變更：byte-identical 不變量作廢（排版基線必改每章檔）、「全書零泡泡」非有效指標（bookB speaker 全 0 仍 2935 匿名泡）。commit 29ec35b（17 檔）；spec 新增 assemble-rendering.md。Session 續段（主上兩 directive）：speaker canonical 定案（不是缺口，不另做 surface）；譯文前導 `　` 輸出層剝除——真身是 **譯文==原文 identity 段不回填**，剝法分回填字串（`_strip_leading_indent`）與 identity 首文字節點（`_strip_leading_indent_node`），EPUB flag `strip_indent`、HTML 匯出不變，實測 bookA 4→0、G1 PASS、全量 2419 passed。教訓：identity 比較必須用 raw 值，先 trim 再比會銷毀原書 inline 結構；驗證基準數字一律由 `cli._runstore_for` 現算不寫死 state 目錄名。

### Git Commits

| Hash | Message |
|------|---------|
| `29ec35b` | feat(assemble): EPUB 三層語意輸出——對話泡泡、編注卡片、段落排版基線 |

### Review round（三 lane）

- **Designer [VISUAL] P0**：負 text-indent 無差別套用 → 18 個 speaker 命中但譯文行首非 `「` 的泡泡首字貼框線。修為 `tn-dlg--hang` 修飾子（`starts_with_quote(譯文)` 才掛邊），bookA 實測 hang 1128 / non-hang 18。
- **Standards**：抽 `is_dialogue()` 為閘門唯一實作；`_inject_chapter_styles(narration=)` 預設翻 False；`_build_epub_from_chapters` 加長度斷言 fail-loud；修 `prompts-conventions.md:1682` 過期 `note_aside_markup` 引用（hard violation）；docstring byte-identical 語句收斂。
- **Spec**：R1/R2b/卡片位置/腳註退役/不變量全部符合，僅上述 docstring 一處。
- **架構 [EVIDENCE]**：`strip_indent` 呼叫端漏傳曾真實發生（本次未提交修正補回）→ 已寫進 spec §7「呼叫端必須顯式傳的 flag」；fail-soft 注入與 id 判重風險同樣落 spec。
- 待決定（品味）：泡泡 `fit-content`、legend 去重、注記引文去重、dark mode 半透明、`--tn-*` 變數。
- 全量 pytest **2427 passed**；G1 PASS；前導 `　` 0。

### Status

[WIP] Review 三 lane 已 reconcile；視覺品味項待主上裁；改動未提交

### 第二輪（主上 5 條定案）

- **R18**：泡泡 ⟺ 整段引號（`is_bubble_text`）；`meta.speaker` 只決定 legend，行內說話人標記不參與判定；判定用顯示文字（合併後譯文）。`tn-dlg--hang` 移除（首字必為「）。
- **R19**：相鄰同非空說話人合併成一個 fieldset 多 `<p>`（`bubble_groups` / `merge_adjacent_bubbles`）。卡片段落可當最後組員、組在其後關閉——兩條路徑原本不一致（差 1 fieldset），已統一。
- **R20**：`_dedupe_by_quote`（同掛點同引文只留一條，跨段不去重，不改 state）＋連卡 `-0.2em`。
- **R21**：`:root` CSS 變數＋深色 rgba 殘色；負 text-indent 維持字面值（變數降級時掛邊仍成立）。
- **R22**：泡泡寬度不動（主上不在意 fit-content）。
- 重構：`_render_paragraph_html` 只出未包裹塊，分組／卡片由 `epub_writer` 決定。
- 驗證：pytest **2433 passed**、ruff clean、G1 PASS（1111 = 1081 + 30，逐檔 match、卡片 523、XML 0、巢狀 0）；fieldset 1146→1111、legend 1116→1081、supplement 577→534、前導　0。
- 教訓：同一條視覺規則用兩種機制實作（DOM 相鄰 vs 索引分組）必然漂移，要用逐檔對位驗證器釘住，不能只看總數。

## Session 101: HTML 匯出樣式注入＋呼叫端 flag 回歸（11-02）
<!-- trellis-session: v=2 fp=html-writer-styles -->

**Date**: 2026-11-02
**Branch**: `my-v0.5.1`

### Summary

Session 101：iBook 驗收後的收尾。修兩個實測缺陷。① **HTML 匯出裸泡泡**：`html_writer` 與 EPUB 共用 `_render_chapter_html`，泡泡/基線標記會進 HTML，但 `<head>` 只注入 `_BILINGUAL_CSS` → 無框線、首行不縮排的裸 `<fieldset>`。改用 `epub_writer._needed_render_styles(narration=True)`（唯一判定點，不另寫嗅探）注入樣式。② **`strip_indent` 三條分支不一致**：epub 來源走 `_render_epub_resources`（已是 True）→ 已剝；template 分支與無模板分支沒剝 → 同樣注入 1em 基線卻疊成 2em。三條全統一為剝。這是「呼叫端 flag 漂移」第二次實例（第一次是 strip/narration 整組漏傳），故補呼叫端層級回歸 `tests/test_html_writer_styles.py`（樣式注入／反向斷言／前導剝除／EPUB narration+strip）。實測 bookA：HTML 匯出 bubbles 1109 < EPUB 1111 —— 因為 HTML 不渲染注記卡片、少了卡片屏障 → 合併更多，非漏畫（已寫進 spec）。全量 pytest 2437 passed、ruff clean；spec §5/§7 修正錯誤宣稱（HTML 輸出不變 → 會出泡泡）。

### Git Commits

（見本次 commit）

### Status

[OK] **Completed**

### Spec 補強：assemble-rendering §8 可執行契約（11-02）

把散落在 §0–§7 的敘述收斂成可執行契約面：8.2 簽名（20 個，程式驗證全部存在）、
8.3 判定／合併／去重／注入的輸入輸出與**旗標表**（六個呼叫端 × strip_indent/narration）、
8.4 錯誤矩陣（長度不符 RuntimeError、空 kinds 零卡片、未註冊 kind 回空串、壞 markup fail-soft、
id 撞名）、8.5 Good/Base/Bad、8.6 必測斷言對應四支測試檔、8.7 兩組 Wrong-vs-Correct
（先 trim 再比 identity 會銷毀 inline 標記；只在 EPUB 傳旗標會讓 HTML 匯出裸框＋2em）。
順帶把 iBooks 實機（直排＋夜間）通過記入 §4 與 `dialog_render` docstring。
驗證命令：pytest 四檔 93 passed；index.md 已標註 §8。


## Session 102: EPUB 三層語意輸出：泡泡／注記卡片／排版基線
<!-- trellis-session: v=2 fp=7332045f87c6d776 -->

**Date**: 2026-11-02
**Task**: EPUB 三層語意輸出：泡泡／注記卡片／排版基線
**Branch**: `my-v0.5.1`

### Summary

EPUB 產物從全 <p> 改三層語意。①台詞＝整段引號（is_bubble_text，首末字元成對）才上 fieldset 泡泡，meta.speaker 降級成 legend；相鄰同非空說話人合併成一個框多個 <p>（bubble_groups／merge_adjacent_bubbles 兩條路徑同規則），bookA fieldset 1146→1111、legend 1116→1081。②編注腳註整套退役改行內 blockquote 卡片，插在 </p> 之後（解非法巢狀）；同掛點重複引文去重、連卡 -0.2em。③排版基線 1em 首行縮排、台詞負 text-indent 掛框線、注記不縮排；全部改邏輯屬性（直書軸正確）。關鍵陷阱：ebooklib 會丟 item.content 的 <style>→樣式只能寫盤後 _inject_chapter_styles 補；strip_indent/narration 兩旗標各漂移過一次（HTML 匯出曾產裸 fieldset＋2em），已補呼叫端層級回歸。iBooks 直排＋夜間實機 PASS。spec 新增 backend/assemble-rendering.md（含 §8 可執行契約：簽名／旗標表／錯誤矩陣／必測斷言／Wrong-vs-Correct）。全量 pytest 2437 passed、ruff clean、G1 逐檔對位 PASS。

### Git Commits

| Hash | Message |
|------|---------|
| `29ec35b` | feat(assemble): EPUB 三層語意輸出——對話泡泡、編注卡片、段落排版基線 |
| `120839e` | feat(assemble): 泡泡改「整段引號」判定＋同說話人合併＋注記去重與樣式變數 |
| `eadb43a` | fix(assemble): HTML 匯出注入泡泡樣式＋三條分支統一剝前導全角空格 |
| `4923eee` | docs(spec): assemble-rendering 補 §8 可執行契約；記錄 iBooks 實機驗證 |

### Status

[OK] **Completed**

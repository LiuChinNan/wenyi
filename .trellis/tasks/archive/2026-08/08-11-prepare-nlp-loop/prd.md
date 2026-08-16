# prepare-nlp 命令家族與資料清洗循環（meta task PRD）

> Meta task: `08-11-prepare-nlp-loop`。本檔是需求與決策的 SSOT（why + 定案軌跡）。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT（v12 CURRENT，局部被取代）/ v9, v3
> DEPRECATED**。
> 2026-08-13 主上多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進 translator +
> nlp_digest 失效重譯機制**」，部分 v12 契約被取代。**現行契約以本檔「REDESIGN 定稿
> （2026-08-13）」段為準**；被取代的 v12 聲明逐處標 `[DEPRECATED by REDESIGN
> （2026-08-13）]`（決策軌跡不刪）。v12 仍是基底——sidecar 只讀 raw、corrections 單檔、
> overlay 即時純函數、refined 綁 source_digest 等不衝突部分保持不變。
> 完整契約 SSOT = `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。
>
> **版本狀態（2026-08-12）：v12 CURRENT / v9, v3 DEPRECATED**。
> v12 由主上定案 A（2026-08-12）確立：**sidecar = 只讀 raw baseline**、
> **corrections.json 單檔合一（POS+NER 帶 kind）**、**overlay = 消費端即時
> 純函數不落盤**。v9 曾把修正載體定為 pos.json/ner.json 雙檔 + overlay 覆寫
> sidecar——v10 實作被 Oracle 裁 NO-GO（P0：overlay 覆寫唯一 raw baseline →
> 無法由 ledger 確定性重建 sidecar、from-match 失效），主上另否決「分太多
> json」，故 v12 改單檔 + sidecar 只讀。完整方向糾正軌跡、主上原話與決策
> 過程見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （**high-entropy 意圖原典，最優先閱讀**）；v9 舊方向全文保留於本檔
> **Appendix A（DEPRECATED）**、v3 於 **Appendix B（DEPRECATED）**，不刪決策軌跡。
>
> 命令架構與資料契約細節見 `design.md`（v12）；執行分解見 `implement.md`
> （v12）；流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`（v12）。
> 子任務：9 個（T01-T09，含 T07 DEPRECATED），見 §子任務分解（v12 映射 + REDESIGN
> 職責變化）。

## REDESIGN 定稿（2026-08-13 主上多輪裁示收斂，現行契約）

> **現行契約（HIGH-ENTROPY，禁止精減）**。2026-08-13 主上多輪 redesign 裁示收斂，
> T04 收斂為「per-stance 標注進 translator + nlp_digest 失效重譯機制」。SSOT =
> `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。**此段取代部分 v12 契約**
> （逐處標 `[DEPRECATED by REDESIGN（2026-08-13）]`）；**任何未來 AI session 讀本檔
> 時，REDESIGN 段優先於 v12 Goal/Requirements 中與其衝突的語**。

**引爆點（主上原話，一字不改）**：

> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何 apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」
> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance 一起餵給 LLM translator，以增進翻譯正確率」

**領悟（state 實錘）**：現有 segment 已是 stance 級翻譯單位（ch10 實測 218 段、
source 中位 31 字元、max 97 = 日文輕小說句長）`[INFERRED]`——2026-08-13 重跑
`state/` 130 章：中位 42 字元、max 355、ch10 總段 1410（含空段），**與 218/31/97
不符，此組數字無可定位 file:line**，僅為早期樣本印象，不作為設計決策依據；惟
「segment 已≈句、可作 stance 級翻譯單位」結論不變 → 不需重構 Document。缺的是：
① per-stance 標注進 translator（T09）；② 標注變更的失效重譯機制（nlp_digest）。

### 契約 1：翻譯單位 = 現有 chapter segments（= stance）
- 不動 Document、不動 segmenter、不動 translator 對齊（等長數組）、不動 manifest。

### 契約 2：per-stance 標注（T09 落地點）
- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。

### 契約 3：NER 修正通道 = HanLP dict_tags（全走；無 kind、無 from）
- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`）。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
  value = 與 key 等長 BMESO tuple（官方 ner_stl.ipynb 實錘：
  `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，tagger.py:185-191）。
- **失效觸發（主上裁示 A 案，2026-08-13）**：dict identity = hash(手動白名單 +
  corrections `ner_dict_tags` revision/內容)，由 T06 注入端計算，**併入
  `analyzer_id` 複合身分**（`"<mtl>|eos:<eos>|dict:<dict_identity>"`，空 dict →
  analyzer_id 與現況 byte 相同）——dict 變 → analyzer_id 變 → sidecar 重標註
  → NER 變 → nlp_digest 變 → 重譯窗口。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅 HanLP
  runner，sidecar 契約不破）。
- **無 NER overlay**（dict_tags 已落 sidecar）。

### 契約 4：POS 修正通道 = corrections（保持 v12）
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3——LLM 全書自動修正需現標注 == from
  才套用，防同詞異義誤改）。

### 契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind

> **主上原話（master-quotes §5，一字不改）**：
> 「1. 全走 HanLP dict_tags, （手動白名單 + corrections 自動生成 dict_tags 形式）=> yes,
> kind, from 移除 => yes
>  2. POS 修正：保持 corrections（LLM 自動，POS 無 dict_tags 手動通道） => yes
>  3. dict_tags 注入時機：prepare-nlp 重跑時注入（sidecar 直接落修正後標注） => yes」
> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」
>
> 決策鏈：kind 欄位 → 主上質疑「why kind 欄位? keep pos / ner key as hint?」→ 用頂層
> key 取代 kind；from → 主上「keep only one from」→ 只有 POS 保留 from（契約 4）、NER
> 無 from（契約 3）。[出處：HANDOFF_0813_1708 §1.7/§1.8]

```json
{"revision": 7, "refined": {"3": {"kinds": ["pos", "ner"], "revision": 7,
          "source_digest": "<sha256>", "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "專名（器官）"}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```
- **`refined[chapter]` 必帶 `kinds` 欄位**（現行必需，不可省略）——`mark_refined`
  記錄本章 refine 產出過哪些類別（`kinds` + `source_digest` 全匹配才視為已 refined，
  P1-2），shape 與 T05 `mark_refined`/`is_refined`（ledger.py）同構，回指 T05
  corrections 資料層契約。**缺 `kinds` 的舊 record → 視為未 refined → LLM refine
  重跑**（refined 綁 source_digest 硬契約）。
- **載體（on-disk JSON）**：`ner_dict_tags` 用 list-of-objects（`[{tokens, tags}]`），
  load 時轉 `dict[tuple[str,...], tuple[str,...]]` 供 HanLP 注入（T06 職責）。API 層
  tuple dict 表示（HanLP `dict_tags`）見契約 3——`{('前詞1','前詞2','秀一くん'):
  ('O','O','S-PERSON')}`；兩者互為表示，勿混淆。
- `pos` = POS 修正條目（overlay 消費）；`ner_dict_tags` = LLM 自動生成的 NER dict_tags
  （prepare-nlp 注入）；手動白名單另存（同 dict_tags 形狀）。
- **kind 欄位移除**（頂層 key 當 hint）。`[DEPRECATED by REDESIGN（2026-08-13）]`：
  v12 corrections 條目帶 `kind ∈ {pos, ner}` 的語意被「頂層 `pos` / `ner_dict_tags`
  兩個 key」取代；kind 欄位不再存在。

### 契約 5.1：Legacy migration（2026-08-13 主上裁示定案，摘要）

> **本段為全書共享 migration 決策的高熵摘要**；**完整共享決策表（P0-2 migration
> decision record，含主上反空想原話、否決自動猜、T05/T06 分工、代價）見
> `.trellis/spec/backend/flow-diagrams.md:145-180`**——T05/T06/meta design/本段
> 引用同一份，勿各自壓縮改寫（診斷報告「跨檔一致性錯誤 #3」）。

- **T05（fail-fast，禁止丟資料）**：load 舊 `entries`（含 `kind`）→ 報錯
  `invalid_corrections:legacy_entries_requires_manual_migration`，**不自動猜
  N-gram**（舊 NER entry 只存 target/from/to/occurrence，缺 N-gram context 無法
  安全轉換）+ **落遷移清單** `state/<book>/nlp/legacy_ner_migration.json`
  （每條含出處欄位：`occurrence`/`target`/`from`/`to`/原 `occurrences`）。
- **T06（sidecar-assisted）**：讀清單 → 依 sidecar token context 重建 N-gram 產
  候選 `ner_dict_tags` → **人工 review 後寫入**（不自動落盤）。
- **原子備份 + 可重跑 + 測試 fixtures**（migration 冪等，重跑不重複）。
- **禁止「或捨棄」**：舊 NER 修正不得被靜默丟棄（主上 2026-08-13 裁示；出處見
  flow-diagrams.md 共享表）。

### 契約 6：失效機制 = nlp_digest per stance（翻譯輸入戳記，N = 前文譯文窗口）[2026-08-13 主上裁示更新]

**N 值演進鏈（三階段裁示，勿只留最新版——這是全任務最高熵的單一決策）**：
主上對「digest 窗口蓋多大」先議、再改議、後定案，每一步的取捨都寫死在這裡，
未來 AI 不得只看「最終 = `pipeline.rolling_context_segments`」就跳過為何如此。

| 階段 | 主上裁示（一字不改） | 語意 / 代價 | 出處 |
|---|---|---|---|
| ① 初議 | 「yes  nlp_digest should include -N + target_stance + +N stances NLP output?」 | 窗口 = 前 N + 自身 + 後 N，雙向 | master-quotes §7（HANDOFF_0813_1708 §1.5）|
| ② 改議 | 「2. Yes, but I changed my mind, only +N, no -N.」 | **digest[i] 只蓋 [i-N..i]**（只前文 + 自身）；失效範圍 k..k+N——rolling context 語意：改句的新譯文進入**後文**的前文窗口，故後文受影響；**前文**的窗口不含改句，不受影響 | master-quotes §7 |
| ③ 定案 | 「2. No `retranslate_context_sentences` config, use `rolling_context_segments` config instead」 | N 直接用既有 `pipeline.rolling_context_segments`（預設 6），**不新增 key** | master-quotes §8 裁示 2 / §7 |

**③ 的完整因果（審查發現 → 主上裁示，防「語境不閉合」）**：
- 舊契約 N = 新增 `nlp.retranslate_context_sentences`（預設 2）——但審查發現
  **N=2 < 前文譯文窗口 6**（config.py:57 `rolling_context_segments: int = 6`，
  實錘 config.py:139 PipelineConfig）→ k+3..k+6 是「舊語境下的譯文」卻被保留 →
  前文譯文窗口與 digest 失效窗口**不同步** → 改句的新譯文沒覆蓋到它實際影響的
  後文範圍 → 語境不閉合。
- 主上裁示 2：**N 直接用 `pipeline.rolling_context_segments`**（既有 key，預設 6，
  非 nlp 區段）→ digest 失效窗口與 translator 前文譯文窗口**同一個 N** →
  **語境閉合**：改句的新譯文正好涵蓋其前文影響範圍。不需新增任何 config key。
- **nlp_digest = 翻譯輸入戳記（主上裁示 3）**：「3. Fix and make sure nlp_digest
  是「翻譯輸入戳記」 in upcoming tasks」（master-quotes §8 裁示 3）——digest 蓋的是
  「該句翻譯時 LLM 實際看到的輸入」（analyzer_id + overlay 後標注窗口 [i-N..i]
  的 hash）；輸入變 → 戳記變 → 該句失效重譯。

- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config **`pipeline.rolling_context_segments`**（既有 config，預設 6；
  **不新增 `nlp.retranslate_context_sentences`**，主上裁示 2026-08-13）。
  **nlp_digest = 翻譯輸入戳記**：digest 蓋「該句翻譯時 LLM 實際看到的輸入」
  （analyzer_id + overlay 後標注窗口），窗口 = 前文譯文窗口 → 語境閉合。
- 改 NER dict → **analyzer_id 的 dict 段變（契約 3）→ sidecar 重標註 → NER 變
  → digest 變**；改 POS corrections → overlay 變 → digest 變 → **失效範圍 =
  k..k+N**（自己 + 後 N 句；前文譯文含改句的新譯文，前面譯句不受影響）。
- skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
  （orchestrator:1452 現行判定擴展）。
- **避免全書重翻**（主上核心約束）：只重譯失效窗口，其餘原樣。

### 契約 7：EOS 降級 + 語義擴散不可得
- 段已≈句 → EOS 降為「長段細分」可選優化（非核心，不綁首版）。
- 語義擴散工具：HanLP 2.1.3 **無 ja 語義模型**（實測 introspect：SDP zh/en only、
  coref 模組不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散不可行，
  **N 窗口（`pipeline.rolling_context_segments`）取代**（主上接受）。

### REDESIGN 影響面（跨任務，所有權邊界表）

> **所有權邊界（勿越界）**：每個 child 只做自己的那一格；機制本體 vs 對接的分界
> 已由 P1 審查統一（見下方 P1 所有權矛盾）。未來 AI 加功能時先對表，不重複實作、
> 不寫進別人的格子。

| 任務 | 所有權（REDESIGN 後） | 邊界（勿越界） |
|---|---|---|
| T02 config | `pipeline.rolling_context_segments` 既有 key（預設 6）| **不新增** `nlp.retranslate_context_sentences`（主上裁示）|
| T03 glossary-llm-loop | corrections 資料層基底 + overlay 純函數（已落地）；結構遷移 kind → 頂層 pos/ner_dict_tags | 不實作 nlp_digest / skip 判定 |
| T04 nlp-sentence-split | ★ **nlp_digest 機制本體**：`nlp_digest_for` 計算 / skip 判定 / meta 寫入 / 測試 + runner `analyzer_id_for` 納入 dict identity | **不注入 dict_tags（T06）**；**不接 translator prompt（T09）** |
| T05 nlp-lexicon | corrections 資料層模組：支援頂層 `pos` 陣列 + `ner_dict_tags`（on-disk list-of-objects，load 轉 tuple dict）| 不實作注入 / digest |
| T06 prepare-nlp-cmd | NER dict_tags 注入端（手動白名單 + corrections ner_dict_tags → MTL ner task）+ **dict identity 計算**（hash，供 runner analyzer_id 併入）| 不實作 digest / skip |
| T07 prepare-nlp-set | ✗ DEPRECATED 不實作 | — |
| T08 prepare-nlp-review | review-nlp：修 POS → `pos` 條目；修 NER → `ner_dict_tags` | 不實作注入 / digest |
| T09 translator-nlp-consume | translator 吃 sidecar（NER 已 dict 修正）+ POS overlay → **對接** T04 nlp_digest 機制（窗口 N = `pipeline.rolling_context_segments`）| **不重複實作計算/寫入**（曾自建 `_compute_nlp_digest`，P1 已除名）|

> **P1 所有權矛盾（2026-08-13 審查發現，已統一）**：T04 prd:94、T09 prd:58-62、
> T09 design:56-63 曾宣稱 T09 做「skip 判定 + `_compute_nlp_digest`」；T04
> implement:31-32 + T09 implement:54-59 宣稱 **T04 owns 機制本體、T09 只對接**。
> 矛盾已統一為後者（上方表格）。**未來 AI 勿再把機制實作寫進 T09**——T09 只做
> 消費端對接（吃標注 + 用 digest 做 skip 判定），計算與寫入屬 T04。
> 出處：master-quotes 與各 child implement 的交界審查（實錘見 T04 prd 該段）。

### v12 三硬改脈絡（主上原話，動機地基——為何 sidecar 只讀 / corrections 單檔 / overlay 即時）

> 三硬改不是技術潔癖，是回應主上兩項核心批評：「raw 不是資產，貴的是 LLM」與
> 「why so many json」。主上原話（一字不改，master-quotes §11）：

> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他很快，還比較好。fuck you」 → raw 可重跑、可棄；**保護 raw 的設計（v10 overlay 覆寫 sidecar）是錯的**
> 「Why must splited to so many json? Keep source, final update state in one json?」 → **單檔合一動機**：pos.json/ner.json 雙檔過多，要少檔
> 「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」 → 設計要可迭代、可重跑，不是一次性
> 「不用實證，還沒寫的 code。所以你寫不出來不會蓋掉 source key 的 code 是不是?」 → 承諾「不蓋 source key」就要真的寫出保證，不能空口

**因果鏈（v9 缺陷 → Oracle P0 → 主上定 A → v12）**：
1. v9：correction ledger 雙檔（pos.json/ner.json）+ overlay **覆寫 sidecar** 重建。
2. Oracle 裁 P0：overlay 覆寫**唯一 raw baseline** → 無法由 ledger 確定性重建
   sidecar、from-match 失效 → 一錯全錯。
3. 主上否決「分太多 json」（上引原話）→ 雙檔併單檔。
4. v12 三硬改 = 同時解 2 + 3：**sidecar 只讀 raw（寫入者僅 HanLP runner）** +
   **corrections.json 單檔合一** + **overlay 消費端即時純函數不落盤**。
5. REDESIGN（契約 3）再收斂：NER 通道改全走 dict_tags，corrections 頂層 key 取代
   kind——單檔精神不變，欄位再精簡。

### 契約 7 完整因果（EOS 降級 + 語義擴散不可得）

- **EOS 降級**：段已≈句（§領悟實錘）→ EOS 從「句界投影」降為「長段細分」可選
  優化，不綁首版。`--sentence` 定位不依賴 EOS，用現有 segment_ref
  `ch{N}:text{M}:seg{K}`（主上 6 步規格第 5 步只要求 by chapter/stance）。
- **語義擴散不可得**：原欲用 SDP/coref/SRL/AMR/STS 把修正語義擴散到全書同句型。
  但 **HanLP 2.1.3 無 ja 語義模型**（實測 introspect：SDP zh/en only、coref 模組
  不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散不可行 → **N 窗口
  （`pipeline.rolling_context_segments`）取代**（主上接受）。代價：修正只影響
  失效窗口，同句型其他處需逐處修正——這是「避免全書重翻」的權衡（主上核心約束）。

### 契約 8：prepare-nlp 失敗語意 + refine_enabled 開關（2026-08-15 真書實錘）

> **SSOT = `.trellis/spec/backend/flow-diagrams.md`「2026-08-15 真書實錘」段**
> （完整根因鏈 + 主上原話 + 修復 + 代價）。本段是 meta 視角的契約摘要，
> 引用同一份，勿各自壓縮改寫。

**引爆點（主上真書實錘，2026-08-15）**：`prepare-nlp *ID119844961*.epub` →
「处理 0 章，套用 0 条，跳过 13 章」= **no output at all**，exit 0 假成功。

**主上原話（一字不改）**：

> 「It's doing `NLP 修正：` and cost run time. Can skip `NLP 修正` via config?」

**契約承諾**：

1. **prepare-nlp 是顯式 NLP 命令 → 零 sidecar 產出 = 標注層失敗，必須明確
   報錯（exit 1）**，不得「处理 0 章」假成功。實錘根因：`nlp` 是 optional
   extra（pyproject.toml:32-36）→ `uv sync` 不裝 hanlp → `_ensure_pipe`
   RuntimeError（runner.py:380）→ `_run_nlp_annotate` 靜默吞
   （orchestrator.py:782-788）→ refine 全 skip → exit 0。
2. **`nlp.refine_enabled: bool = True`（config.py）**：`false` → prepare-nlp
   只做 HanLP 標注（產 sidecar），跳過全書 LLM 修正（省 provider 用量）。
   **僅影響 prepare-nlp**；review-nlp 語義就是 LLM 審校，不受影響。
3. **語言錯值防護**：manifest `source_lang` 與 config 不一致時，prepare-nlp
   續跑分支（orchestrator.py:690）用 manifest 覆寫 config——主上真書實錘
   `source_lang: zh`（錯值，2026-08-13 寫入）vs config `ja`（作業區未 commit）
   vs `.old/` manifest `ja`（正確）。**書源語言以主上確認 + 源文實錘為準**。

**驗收（2026-08-15 已實測）**：
- `.venv`（無 hanlp）跑 prepare-nlp → 「错误：prepare-nlp 無法執行：未安裝
  hanlp/torch：先執行 `uv sync --extra nlp`」+ **exit 1**（修復前 exit 0）。
- conda（有 hanlp 2.1.3）跑同書 → 13 章 sidecar 產出、「標注完成
  （refine_enabled: false，跳過 LLM 修正）」、**無 corrections.json**、exit 0。
- `uv run pytest -q` = 761 passed；`ruff check trans_novel/ tests/` 全綠。

### 契約 9：架構 C 模型層（2026-08-15 主上裁示）— 每 phase 不同模型 + 各自 dict 串接

> **主上原話 verbatim（2026-08-15，一字不改，唯一依據）**：
>
> 「Differ phase use differ model and dict and one calling one after:
> ```
> tok.dict_force = {'和服', '服务行业'} # Force '和服' and '服务行业' by longest-prefix-matching
> tok("商品和服务行业")
>     ['商品', '和服', '务行业']
> tok.dict_force = {'和服务': ['和', '服务']} # Force '和服务' to be tokenized as ['和', '服务']
> tok("商品和服务行业")
>     ['商品', '和', '服务', '行业']
> ...
> er.dict_tags = {('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}
> ner(['他', '在', '浙江', '金华', '出生', '，', '他', '的', '名字', '叫', '金华', '。'])
> ```
> （zh 官方 API 範例——tok 用 `dict_force`、ner 用 `dict_tags`，輸入為已分詞
> token 列表：ner_stl.ipynb「命名实体识别任务的输入为已分词的句子」）」
>
> （2026-08-15 補充指示）：「You should call tok()/pos()/ner(), not pipeline」

**SSOT**：完整決策軌跡（模型可用性實錘表 + 被否決選項 + 落地規則 + analyzer_id
per-phase 格式）見 `.trellis/spec/backend/flow-diagrams.md`「架構 C 模型層」段 +
`research/master-quotes.md` §12（本段摘要，勿各自壓縮改寫）。

**契約承諾**：

1. **config `nlp.models` 兩形狀**（`NlpConfig.models: dict[str, str |
   dict[str, str | None]]`）：legacy 字串值 = MTL 整包覆寫（現況 byte 相容）；
   per-phase dict 值 = 架構 C 串接（`PhaseModels` tok/pos/ner 各 `str | None`，
   `extra="forbid"`）；**全 null dict = MTL 整包 fallback**（analyzer_id 與
   legacy 相同，byte 相容）。
2. **模型可用性實錘（2026-08-15 下載實測 + docs 官方）**：ja 只有 tok 單任務
   （UD_TOK_MMINILMV2L6），pos/ner 無官方 ja 模型 → **ja 全 null = 京都 MTL
   整包**（唯一對齊方案——京都 MTL 吃外部 token 列表內部重切、喂入 tok 被忽略，
   對齊死結實錘）；zh/en 全單任務（zh：COARSE_ELECTRA_SMALL_ZH F1 98.36% /
   CTB9_POS_ELECTRA_SMALL / MSRA_NER_ELECTRA_SMALL_ZH；en：UD_TOK_MMINILMV2L6 /
   PTB_POS_RNN_FASTTEXT_EN / CONLL03_NER_BERT_BASE_CASED_EN）。
3. **落地規則**：tok 單任務 → `dict_force`（執行時有效 ✅；MTL dict_force 推理
   無效實錘）；pos/ner 單任務 → 吃已分詞 token 列表 + `dict_tags`；ja MTL tok
   修正 = runner 後處理（`_apply_tok_dict`）；模型選擇讀
   `config.yaml nlp.models[source_lang]`，缺省 = 京都 MTL 整包（向後相容）。
4. **analyzer_id per-phase**：`phase:<tok>|<pos>|<ner>[|eos:][|dict:]`（缺省
   phase 以 `-` 表示）；全 null → 維持 MTL 格式。白名單三檔
   `_KNOWN_TOK/POS/NER_MODELS` + fail-fast `ValueError`。

**被否決選項（實錘依據，勿復辟）**：

| 選項 | 否決原因 |
|---|---|
| ja 全單任務 pipeline | pos/ner 無官方 ja 模型（實錘清單：C863/CTB5/CTB9/PKU 全 zh、PTB en；CONLL03 en、MSRA 三款 zh） |
| ja tok=UD + pos/ner=京都（餵 token 列表） | MTL 內部重切，喂入 tok 被忽略 → 對齊死結（實錘：pos/kyoto 22 個 vs UD tok 21 個） |
| ja 全 UD MTL 家族 | 品質實錘劣於京都（羽根田女史錯切「羽根/田/女史」、ner 用 GPE/LOC 體系、羽根田あやめ ner 錯標） |
| zh 選「最大」模型 | BERT base F1 94.86 < ELECTRA small 98.36（docs 官方——大 ≠ 準） |

**REDESIGN 修正通道契約（契約 3/4/6）不變**——本契約只改模型選擇層（模型層 vs
修正層並存，不衝突）。代價邊界：ja tok 修正通道是 runner 後處理（自研），非
HanLP dict_force；zh/en 用原生 dict_force（更省）。

### 契約 10：三通道白名單 + glossary set（2026-08-15/16 主上 Q1-Q9 裁示）

> **主上原話 verbatim（Q6/Q9，一字不改；Q1-Q5/Q7/Q8 為 2026-08-15 設計問答
> 收斂結論，非逐字原話——標記來源，不捏造）**：
>
> **Q6（glossary set，2026-08-16 增快捷 flag）**：
> 「Hey Hey, glossary --set term give it an gender aliases, like `--female` as
> `--gender 女` and other genders ?」
> （注意錯拼「an gender」不可修正——主上原話 verbatim；master-quotes §13）
>
> **Q9（舊檔直接刪，2026-08-16 裁示定案）**：
> 「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我沒有要 併讀/遷移 呀? 我不是叫
> 你直接刪嗎?」
> （**前半句是主上對 AI 自作主張的反駁**——AI 曾建議格式遷移併讀，被主上駁回；
> master-quotes §14）
>
> [出處：2026-08-16 本 session 主上原話；Q1-Q5/Q7 收斂結論見 design.md §1.7]

**契約承諾**：

1. **Q1-A（fix-nlp 修 NER 自動推導 tok/pos）**：一手動修正三通道連動。
   [決策收斂，非逐字原話——2026-08-15 設計問答定案]
2. **Q2-B（dict identity 失效窗口重標注）**：白名單變 → analyzer_id dict 段變
   → sidecar 重標註 → nlp_digest 變 → 只重譯失效窗口 k..k+N（契約 6 沿用）。
   [決策收斂]
3. **Q3-A（reuse sidecar keep latest）**：prepare-nlp 重跑注入覆寫 sidecar，
   只留最新產出。 [決策收斂]
4. **Q4-B（獨立 tok 白名單）**：tok 修正不只來自 NER 推導——`fix-nlp --tok`
   直接寫 tok 白名單（如「羽根田ゼミ」tok 錯切但 NER 未標）。 [決策收斂]
5. **Q5 A+B（CLI 單一入口 + 獨立白名單）**：`fix-nlp` 單一命令，`--tok`/`--pos`/
   `--ner` 各自白名單。 [決策收斂]
6. **Q6（glossary set）**：`glossary set TERM --field value`；gender 值域
   男/女/未知；**2026-08-16 主上增快捷 flag**（原話見上）：`--female`/`--male`/
   `--unknown`（= `--field gender --value 女/男/未知`，三者互斥不可與
   --field/--value 并存）。set 後手動重跑受影響章節（glossary 不在 nlp_digest
   內，不自動觸發重譯，主上接受手動）。
7. **Q7-B（單檔 `nlp_dict.manual.json`）**：頂層三 key
   `{"ner": [...], "tok": [...], "pos": [...]}`（tok 條目 = 錯切 N-gram →
   期望切分；pos/ner 沿 dict_tags 語意等長 tuple）。注入端
   `resolve_dict_state(corrections_path, nlp_dir)` 回 4-tuple
   （ner_dict_tags, tok_dict, pos_dict_tags, dict_identity；identity = 三通道
   canonical sort sha256，全空 → `""`）。
8. **Q9（直接刪，2026-08-16 主上裁示定案）**：舊 `ner_dict_tags.manual.json`
   不讀不遷移，直接刪（真書舊檔已刪；測試鎖定 `test_legacy_manual_ner_file_ignored`）。
   **否決軌跡**：AI 曾建議「格式遷移併讀」（實錘：代碼 4 處引用 +
   真書 140B 檔存在）→ **主上駁回**（原話見上：「我沒有要 併讀/遷移 呀? 我不是
   叫你直接刪嗎?」）——**主上說刪就是刪，AI 不得自作主張把「刪」改成「遷移」**。
   **代價**：真書舊檔含「小熙/的/白领男 → S-PERSON」一筆，隨刪除丟失（如需保留
   可手動寫入新檔 ner 段）；舊檔殘留必忽略（僅 `nlp_dict.manual.json` 生效）。

**驗收**：627 passed（排除環境缺件）+ ruff 全綠；真模型驗證（zh per-phase 串接
對齊、ja MTL + tok_dict 後處理、dict_force/dict_tags 執行時有效）。

## Goal（v12，2026-08-12 定稿）

為無 NLP 背景的主上建立「**源文 NLP 標注修正閉環**」：`prepare-nlp`（HanLP
標注 + LLM 全書自動修正 POS 寫 corrections.json）→ `translate`（translator
直接吃 overlay 後標注）→ 主上讀 ZH 譯文發現錯 → `review-nlp`（by
chapter/sentence/paragraph 範圍 refine POS/NER、可覆蓋 confidence 門檻）→
`translate` 重譯 → 收斂。

**Why（第一性）**：源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。
主上不懂 JA、只看最終 ZH 譯文（C3）→ 唯一人工回饋通道是譯文。因此需要一條
「**譯文錯誤 → 源文標注修正 → 重譯**」的回饋迴路。**目標不是更好的模型，
而是把「人工審譯文發現的錯誤」轉成「源文標注的確定性修正」**，全自動套用
（C5：fixer 全自動），低 confidence 留 corrections 供主上檢視（C6：COMMENT
機制）。

**主上親寫 6 步規格（一字不改，v8/v9/v12 骨架，意圖原典 §0.3）**：

> 「對不起，這不我要的。我要的是這個:
> 1. `prepare-nlp` command
> 2. Use HanLP to token / POS / NER.
> 3. use LLM to 修正/回寫 POS 標注（POS.json 可能是 nlp JSON 的側車檔，或
>    HanLP 的 POS 詞典）by all book。with default confidence level upper
>    (should be in config.yaml)
> 4. following `translate` command. and I review final ZH translation and
>    I found error:
> 5. Use `review-nlp` command to review/refine POS /NER by chapter or by
>    stance with arg to override confidence level upper.
> 6. Use `translate` command to translate again」

## 價值排序（v12 新增，主上 2026-08-12 原話，設計的北極星）

> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。以
> nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才
> 80 分，我還能續修才重要，才 100 分。」
> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
> nlp，就是他很快，還比較好。」
> 「Why must splited to so many json? Keep source, final update state in
> one json?」
> 「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」
> 「我高估了機器的品質」

**NLP(60) < LLM auto-fix(80) < 主上續修(100)**。HanLP 快、便宜、本地、可
隨時重跑——**raw 不是資產，貴的是 LLM（cloud）**。設計核心 = 讓主上續修
順暢：`--show-low` 列低信心 corrections 項 → 主上手改 corrections.json
（同 glossary conflicts → resolve 模式）。

## 核心模型（v12，主上定案 A + Oracle 審查定案）

**單一 SSOT：corrections.json**（`state/<book>/nlp/corrections.json`，
POS+NER 合一，entries 帶 `kind`）`[DEPRECATED by REDESIGN（2026-08-13）]`：
v12 的「POS+NER 合一靠 `kind` 區分」已被 REDESIGN 契約 5「頂層 `pos` +
`ner_dict_tags` 兩個 key 取代 `kind`」取代——NER 修正移出 corrections entries、
改走 dict_tags（契約 3）。POS 修正仍走 corrections（overlay 消費），底層單檔
corrections.json 載體不變；僅結構由「entries 帶 kind」改「頂層 pos 陣列 +
ner_dict_tags 對映」。nlp sidecar（`nlp/ch{N}.nlp.json`，
**V1 schema 不遷移**）是**只讀 raw baseline**——寫入者**僅 HanLP runner**；
任何修正路徑（apply_fixes / overlay / review-nlp）**不得寫 sidecar**。
overlay = **消費端（translate）即時純函數** `apply_pos_ner_overlay(sidecar,
corrections, threshold=...)`，結果只在記憶體、不落盤。三份可寫真相
（sidecar / POS.json / NER.json）與 overlay 覆寫 sidecar 的問題在 Oracle
審查被否決（見 §Oracle 審查），**正確目標 = per-book corrections.json
驅動 + sidecar 只讀 raw**。

```
 ① prepare-nlp <input> [--confidence X]
      HanLP tok/pos/ner → sidecar（V1，只讀 raw，不覆寫）
      LLM 全書自動修正 POS（filter kind=pos）→ corrections.json
      （conf ≥ 門檻自動寫；低 conf 留 corrections 帶 key 不套用）
      （不 overlay 寫回 sidecar）
 ② translate <input> → orchestrator 載入 sidecar + corrections →
      overlay 即時純函數套用 → translator 直接吃標注   # T09 接線
 ③ 主上讀 ZH 譯文，發現錯（源文 POS/NER 標注錯 → 譯錯）
 ④ review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
      [--confidence X] [--show-low]
      範圍內 LLM refine POS+NER，X 覆蓋 config 門檻 → 只寫 corrections.json
      （不碰 sidecar、不碰 chapters）
 ⑤ translate <input> 重譯 → 主上再看
 ⑥ 收斂：譯文對 / 無新修正
```

**三個定案（2026-08-12，主上明確回答，意圖原典 §0.4）**：

1. **by stance = by sentence + by paragraph 都要**（1A + 1B）：`--sentence S`
   （segment 級，segment_ref `ch{N}:text{M}:seg{K}`，沿 review_evidence.py
   SegmentRef.ref）+ `--paragraph P`（章內 text_segments 連續塊，沿
   `_pack_contiguous` L2929 包裝；CLI 顯示「第 P 塊」）都要，可與
   `--chapter` 組合。**注意：`--paragraph P` 是字數驅動的連續塊（batch），
   不是源文自然段**——Oracle review 2026-08-12 修正，防使用者/AI 誤把
   batch 當自然段。
2. **translator 直接吃 nlp 標注**（定案 B）：勘察發現「translator 不吃 nlp」
   後，主上回：「Yes, I want translator to reference or 直接吃 nlp」——不走
   glossary 間接通道，overlay 後標注進 translator prompt。**> 實作移交 T09**
   （08-12-translator-nlp-consume，2026-08-12 定案 A 拆分）。
3. **low-confidence 出口**：主上原提「maybe confidence is nlp/ch*.json's key.
   with `review-nlp --show-low`」——Oracle 審查後修正為 confidence 帶 key 留
   **corrections.json**（sidecar 維持 V1 schema 不遷移），`--show-low` 掃
   corrections。**精神不變：低 confidence 可查、可轉人工**。

## Oracle 審查（2026-08-12，v8 NO-GO → v9 修正 → v12 三硬改）

> Oracle 用第一性原則 + 對抗性審查 + geju/goudi。**方向不推翻**（主上規格
> 不動）。v9 修正六項落地契約；v12 因 Oracle P0（overlay 覆寫 raw baseline）
> + 主上「why so many json」再改三處硬合約。完整表見 T03 research 意圖原典
> §2（v8→v9）與 §8（v12）+ HANDOFF_0812_2351 §2（P1/P2 裁定）。

### v8→v9 六項（意圖原典 §2，已在 v9 落地）

| # | Oracle 缺陷 | v9 修正 |
|---|---|---|
| 1 | confidence 寫 sidecar 需 V2 schema/遷移 | confidence 不進 sidecar；留 corrections（帶 provenance）；sidecar V1 不遷移 |
| 2 | metadata word→{pos,...} 不能直接作 HanLP dict_tags | corrections = 唯一 SSOT；sidecar 是 raw；T06 從 corrections 生成 dict_tags 投影 |
| 3 | 按 target 全書覆寫 → 同詞異義/未切詞必誤覆寫 | fix 必帶 occurrence（chapter/text_index/segment_index/token + from-match 驗證）；僅 scope=global 升全域條目 |
| 4 | prepare 僅修 POS（prd）design 卻修 NER → 不一致 | prepare-nlp 只 filter kind=pos；review-nlp 修 pos+ner |
| 5 | sidecar、POS/NER.json 都可寫，優先序未定；LLM 重跑隨機 | corrections revision + overlay 確定性重建（v12：改即時純函數，見下）|
| 6 | implement 全 mock；--paragraph 編號/映射未定 | 補真 HanLP + 真 provider smoke；--paragraph = 章內 text_segments 連續塊 |

### v12 三硬改（主上定案 A + Oracle P0，HANDOFF_0812_2151 §2）

| # | v10/v9（被推翻） | v12（主上定 A） |
|---|---|---|
| ① | sidecar 可被 `apply_pos_ner_overlay` 覆寫為「baseline+修正」 | **sidecar = 只讀 raw baseline**（HanLP runner 唯一寫入者；apply_fixes/overlay/review-nlp 不得寫）|
| ② | pos.json + ner.json 雙檔 SSOT | **corrections.json 單檔合一**（`state/<book>/nlp/corrections.json`，POS+NER 靠 `kind` 區分）|
| ③ | overlay 落盤重建 sidecar | **overlay = 消費端（translate）即時純函數** `apply_pos_ner_overlay(sidecar, corrections, threshold=...)`，不寫檔 |

**Oracle 2026-08-12 裁定表（HANDOFF_0812_2351 §2，勿再重開）**：

| # | Oracle finding | 裁定 | 處理 |
|---|---|---|---|
| P1-1 | NER schema 混合（prompt 強制 BIO token tag、sidecar 是 msra span label）+ from:null 假支援 | **接受** | prompt 改 span label space（PERSON/ORGANIZATION 等，禁 B-ORG/I-ORG）；ner from 必填、from:null 由 RefineOutputError 拒絕 |
| P1-2 | `refined[chapter]` 未綁 sidecar identity；源文變更後 LLM refine 被跳過 | **接受（最小版）** | `refined[chapter]` 加 `source_digest`；kinds+digest 全匹配才視為已 refined；缺 digest 舊 record 視為未 refined |
| P1-3 | `--force` 名實不符（只繞 cloud gate，不重跑 refine） | **接受** | `skip_refined=not force`（prepare-nlp --force 強制重跑 refine）|
| P1-4 | `to_dict_tags_projection` 丟失 kind（POS/NER 全域修正不可無歧義投影）| **降級 P2** | 不擋 commit；kind 語意等 T06 定義注入端再落 |
| P1-5 | `load_corrections` 無嚴格載入驗證（手改可延遲崩潰）| **接受** | 一次驗 schema_version/revision/refined/entries；`ValueError("invalid_corrections:<reason>")`；**保留**缺檔→empty；**移除**對已存在檔的 setdefault 寬容 |
| P1-6 | backend spec 仍寫 v10/v9 契約 | **接受** | Phase 3.3 同步（已完成）|
| P2-7 | CLI 擁有 NLP workflow + 反向依賴 Orchestrator 私有 helper | **拒絕（太 edge）** | 真實壞味道但屬機械重構，移 T09/獨立清理任務，不擋 commit |
| P2-8 | 衝突部分裁掉時回報原始 entry（報告與持久化不一致）| **拒絕（太 edge）** | 資料正確、僅報告不精確；upsert 改回傳 persisted entry 是簽名級變更，收益低 |
| P2-9 | LLM/人工內容直接送 Rich markup（終端偽造）+ 未限長 | **接受（P2，順手）** | `_print_low_confidence` cli.py:652、review-nlp diff cli.py:798 用 `Text()` 物件 |

## corrections.json 契約（v12，[定]）

`state/<book>/nlp/corrections.json`（單檔合一；完整契約見 flow-diagrams.md
圖 2 + glossary-guidelines.md §6）：

- `{schema_version:1, revision:N, refined:{chapter:{kinds, revision,
  source_digest, updated_at}}, entries:[{kind, target, from, to, occurrences
  [{chapter, text_index, segment_index, token}], scope(global|local),
  confidence, comment, source, updated_at}]}`
  `[DEPRECATED by REDESIGN（2026-08-13）]`：v12 的 `entries:[{kind,...}]`
  結構被契約 5「頂層 `pos:[...]` + `ner_dict_tags`（**on-disk list-of-objects
  `[{"tokens":[...],"tags":[...]}]`；load 轉 HanLP API 層 tuple dict**）取代
  `kind`」取代；
  NER 修正移出 corrections 條目、改走 dict_tags（契約 3）。POS 條目保留
  `{target, from, to, occurrences, scope, confidence, comment, source,
  updated_at}`，去掉 `kind`。
- **kind** ∈ `{pos, ner}`；**occurrences 雙 key**（text_index = text_segments
  過濾後序、segment_index = chapter JSON 原始 index，與 SegmentRef 同構）；
  **from-match 驗證**（現標注 == from 才套用，防錯位，Oracle #3）
  `[DEPRECATED by REDESIGN（2026-08-13）]`：`kind` 欄位被頂層 key 取代；NER
  走 dict_tags 無 from（契約 3），POS 仍保留 from（契約 4）。
- **refined 綁 source_digest（P1-2）**：kinds+digest 全匹配才視為已 refined；
  源文變更 → digest 變 → 重跑；缺 digest 舊 record → 未 refined
- **NER from 必填（P1-1）**：NER 只能改既有 span 型別；from:null 由
  RefineOutputError 拒絕；label space = msra span label（PERSON/ORGANIZATION
  等），**禁 BIO token tag（B-ORG/I-ORG）**
  `[DEPRECATED by REDESIGN（2026-08-13）]`：NER 修正通道改全走 HanLP dict_tags
  （契約 3）——**無 kind、無 from**，NER 不再經 corrections/overlay；「NER from
  必填 / msra span label」此 v12 語只適用於 POS 條目（POS 仍保留 from，契約 4）。
  NER label space 改為 dict_tags 的 BMESO（S-TYPE），見契約 3。
- **load_corrections 嚴格校驗（P1-5）**：對已存在檔一次驗 schema_version/
  revision/refined/entries，不符 `ValueError("invalid_corrections:<reason>")`，
  **不做 setdefault 寬容**（此檔是主上人工續修入口）

**套用規則**（prepare-nlp 與 review-nlp 共用，全自動 C5）：
- confidence ≥ 門檻（config `confidence_upper` 0.9 或 `--confidence` 覆蓋）
  → 寫 corrections（upsert，revision+1；同 target+kind+occurrence 衝突 →
  高 confidence 勝，低者記 comment）
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 可掃，C6）
- scope=global 且無歧義 → 全域條目（T06 生成 dict_tags 投影）；scope=local
  → 僅列舉 occurrence 套用

**T06 dict_tags 投影契約（主上 2026-08-12 定案：NER 用 BMESO + N-gram key）**：

> 主上原話：「I want NER's dict_tags with BMESO 標注集……dict_tags is N-gram
> to target NER. better **2 prefix + target NER** 或 **target NER + 2 suffix**。」

- **key** = N-gram tuple（分詞後 token 序列，連續相鄰才命中；單 token 可
  str）：`{('前詞1','前詞2','實體詞'): ('O','O','S-TYPE')}` 或
  `{('實體詞','後詞1','後詞2'): ('S-TYPE','O','O')}`——帶前後文避免同詞異義
  全書誤覆寫。
- **value = BMESO 標注集**（Begin/Middle/End/Single/Outside；HanLP 內部稱
  IOBES，等價）：單 token 實體 `S-{TYPE}`、多 token `B/I/E` 拆分、非實體
  `O`。**不是** corrections 的 msra span label，T06 投影時要轉。
- **投影不需要 `from`**：from-match 驗證只在 apply_fixes/overlay 消費端；
  dict_tags 是注入建議，HanLP 按 n-gram 匹配覆蓋。POS 投影 value 直接用
  pos tag（無 BMESO）。
- **來源**：scope=global 且 confidence ≥ threshold（同 overlay 門檻語意）；
  local 不入投影；同 target 多條保留首見（確定性）。
- 證據：HanLP `Tagger.dict_tags` setter（tagger.py:205-225）、
  `TupleTrieDict.parse_longest`（dictionary.py）、demo_ner_dict.py /
  ner_stl.ipynb cell 9。
- `[DEPRECATED by REDESIGN（2026-08-13）]`：**此 v12 段「NER dict_tags 投影」已
  由 REDESIGN 契約 3 升級為 NER 修正主通道（全走，無 kind/from，prepare-nlp 注入
  sidecar）**——不再只是「從 corrections 生成投影的輔助通道」。注入端職責、key/value
  形狀（BMESO + N-gram）不變（契約 3 沿用）；來源改為「手動白名單 + corrections
  `ner_dict_tags`」合流，而非 v12 的「scope=global corrections 條目投影」。POS
  dict_tags 投影若需亦按契約 3 精神；POS 修正主通道仍是 corrections overlay（契約 4）。

## 底層約束（C1-C6，主上反覆強調，不可違背，意圖原典 §0.2）

| # | 約束 | 原文/來源 | 設計含義 |
|---|---|---|---|
| C1 | 不信任 LLM or NLP | 「我不信任 LLM or NLP」（主上 2026-08-14 修正，原「不信任本地 LLM」為語病）| 信任不綁 provider，綁機制：LLM/NLP 產出皆為草稿，須經 confidence 門檻 + 低 confidence 轉人工 + 主上續修閉環（100 分）把關 |
| C1′ | tier ≠ provider（Oracle 2026-08-12）| `refine_tier: strong` 是品質等級 | [DEPRECATED by 2026-08-14 主上定案 A] cloud allowlist 原為 C1 保證之操作前提；主上連 cloud 亦不信任 → **不 gate、不警告**，任何 provider 皆可跑 refine；信任綁機制（confidence 門檻 + 主上續修閉環）|
| C2 | 不信任 HanLP 的 POS/NER 標注 | 「不信任 HanLP」 | HanLP 標注只是「初始值」，必須被 LLM 覆核 |
| C3 | 主上不懂 JA，只能看最終 ZH 譯文 | 「不懂 JA，只能看最終 ZH 譯文」 | 主上的審核介面 = ZH 譯文；唯一人工回饋通道 |
| C4 | 不要 LLM 審 ZH 譯文 | 「你錯了。不需要 LLM agent 去審 ZH 譯文。我會自己看 ZH 譯文來判斷 POS / NER 標注對不對。」 | LLM 只修源文標注（POS/NER），不審譯文 |
| C5 | fixer 全自動 | 「任何 fixer 都是自動的」 | 修正動作不逐步問主上 |
| C6 | 半自動 = 自動修正留 comment + confidence，低 confidence 透過 COMMENT 機制轉主上 review | 「repo 已有 review/qa pipeline。人家會留下 comment, confidence level. level 不高的會透過特定的 COMMENT 讓我 review」 | 沿 repo 既有 review/qa 模式（glossary conflicts → resolve）|

## Background（已確認事實，file:line 證據）

### 現況：命令面
- CLI 為 Typer（`trans_novel/cli.py:98`）：translate / prepare / review / polish / qa / status / report / assemble / glossary(list|conflicts|resolve|refine)
- 唯一 NLP 入口：`prepare --nlp`（cli.py:565-569）；**translate 目前不觸發 nlp**（v12 要改，T09）
- `prepare-nlp` / `review-nlp` 命令已由 T03 v12 落地（2026-08-12 實作，575+ tests）

### 現況：NLP 管線
- HanLP 2.1.x + torch（zh/ja 各一 MTL 模型，`nlp/runner.py:19-22`）；lazy load + 進程內單例 `_PIPE_CACHE`（runner.py:35,66-79）；模型授權 CC BY-NC-SA 4.0（僅研究用途，runner.py:6-7）
- 呼叫鏈：`prepare --nlp` → `_run_nlp_annotate`（orchestrator.py:608-641）→ `HanLPRunner.run_document`（runner.py:141-178）→ `parse_segment`（tok/pos/ner）→ `aggregate_chapter`
- 產物：`state/<book>/nlp/ch{N}.nlp.json`——**sidecar 契約已定型 [定]（r18-resume-nlp 落地；T05 2026-08-13 簡化）**：`{chapter, analyzer_id, source_digest, segments:[{index, tok[], pos[], ner[]}], lexical_evidence}`——**T05 移除 schema_version/source_lang**（零讀者，主上裁示「不要 json schema version」；校驗 = source_digest + analyzer_id 兩項，含舊欄位檔仍判有效不重跑）；**segments 與 chapter JSON 同構**（全量含空段、index 值一一對應，消費端以 index 值配對）。**v12：sidecar = 只讀 raw baseline，寫入者僅 HanLP runner，V1 schema 不遷移**（見 flow-diagrams.md 附錄）
- 句子切分目前是 regex（`ingest/segmenter.py:25`）+ 字數上限 max_chars_per_segment（1200），非 HanLP EOS；v12 的 `--sentence` 定位用 segment_ref（`ch{N}:text{M}:seg{K}`），**不綁 EOS**

### 真實資料考古（state/ 實檔，2026-08-11 初版；2026-08-13 實測修正）
- **實測（2026-08-13）**：`rtk ls state/` = **7 書目錄**（含 `.bad1` / `.old`
  備份）；`rtk find state -maxdepth 2 -name nlp -type d` = **空**；**無
  `sample_ja/`**——先前「sample_ja/nlp/ch0.nlp.json 是真實 state 檔」**主張漂移，
  刪除**；補跑需求（T01）由「4 本真實書皆無 nlp/」改為「**7 本皆無 nlp/**」實錘。
- 舊 key `aggregate`（vs code 讀 `lexical_evidence`）的「真實 nlp json 樣本」**無
  state/ 實檔可定位**；改以 tests fixtures 定位（`tests/test_nlp_real.py` 構造
  aggregate dict、`tests/test_nlp.py` 序列化含 `aggregate` key）`[INFERRED]`。
  此類舊檔（若存在）缺 source_digest/analyzer_id 校驗項 → 視為缺失重跑（T05 後
  schema_version 已非校驗項，不再以欄位缺失判定；不靜默注入、不主動刪）。
- 已知 bug（規劃期確認，T01 已收）：舊檔 key `aggregate` vs code 讀
  `lexical_evidence`；已初始化書重跑 `prepare --nlp` 直接 return

### glossary.db 真實範圍（**per-book，主上已確認 + 考古實錘**）
- `glossary.db` 位於書根 `state/<book>/glossary.db`（runstore.py:150-191）——**每書一本，非全域**
- extractor：翻譯流程中從原文抽詞、target 來自 LLM 建議，寫入 glossary.db + term_conflicts（extractor.py:119-169,252-314；store.py:380-449）
- **治理規則**：NLP/LLM 猜測不得直接寫 glossary SSOT；glossary.db 的 target mapping 只由人工確認/seed 詞表/人工 refine 寫入。**v12：corrections.json 也不觸 glossary store**（§不變契約）

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

本 task 引入 NLP 的根本目的（主上原話，2026-08-13 14:08:57，一字不改）：

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。
> 很明顯，\u3000 是小段落的分隔，可以視為以後重新排版的 `<br/>`
> 幫我以"以後要做zh-tw全書重新排" 來思考，盡量保留排版線索呢?」

**意圖鏈**：NLP（tok/pos/ner + EOS 句界）不是只為翻譯服務——主上引入它的根本
目的是為**全書重排**儲備語義結構與排版線索。因此本 task 的每一項 NLP 產物
（sidecar 標注、句界投影、修正迴路）都是**重排資產**，不是翻譯的中間物。

**價值排序（主上原話，HANDOFF_0812_1738）**：「nlp，就是很快，還比較好，但又
沒有那麼好 60 分而已。重新設計一次。以 nlp 為主，LLM auto fix 為輔。NLP 初稿
一點都不重要。LLM REVIEW 修過才 80 分，我還能續修才重要，才 100 分。」

**第一動機（data-cleaning loop，早期計畫，ses_0118a34cb）**：NLP 管線最初是為
「prepare-nlp → review-nlp 修正 → set 覆寫 → 再 review」的資料清理閉環而生
（LLM 修正 POS/NER + glossary.db 迭代）——後被重排願景覆蓋為更上層目的，但
修正迴路仍是 L5 標注品質的保證機制，兩者並存不衝突。

**對本 task 的落地意義**：
- 任何 NLP 產物（sidecar、corrections、句界投影）都不得丟失排版線索（\u3000/…/
  空行/空段）——契約見 `layout-clues-reflow.md` §2-§3。
- `--paragraph P` 是字數驅動連續塊（批處理語意），**不是源文自然段**——重排
  願景下「真自然段（空行分隔）」是 L1 段落層的升級點（設計已列為 T04 EOS 之後
  的候選，見 design.md paragraph 節）。
- 源文不可改（`source_digest` 逐 byte 不變硬契約）——重排是「讀線索 → 投射產出」，
  不是改源文。

## 子任務分解（9 個 child tasks，v12 映射 2026-08-12 + REDESIGN 職責變化 2026-08-13）

> **v12 對任務樹的影響（2026-08-12，定案 A 後重新映射）**：v9 的
> 「correction ledger（pos.json/ner.json 雙檔）+ overlay 重建 sidecar」已由
> v12「corrections.json 單檔 + sidecar 只讀 + overlay 即時純函數」取代；
> translator 吃標注拆分移交 T09（定案 A）。對應 child 任務映射如下；各
> child prd.md 已同步 v12（舊版標 DEPRECATED appendix，不刪）。
>
> **REDESIGN 對任務樹的影響（2026-08-13，主上多輪裁示）**：T04 收斂為
> 「per-stance 標注進 translator + nlp_digest 失效重譯」，NER 修正全走 dict_tags。
> 各 child 職責變化見下列逐行註記（標 `[REDESIGN]`）；**v12 基底不變**（sidecar
> 只讀 raw、corrections 單檔、overlay 純函數、refined 綁 digest）。

```
T01 08-10-r18-resume-nlp      [定] sidecar 契約（digest/analyzer id 校驗兩項；T05 2026-08-13 移除 schema_version/source_lang）+ 補跑 —— 已落地，v12 不動（sidecar 仍 V1，只讀 raw）
T02 08-10-nlp-config-params   config.yaml nlp: 區段 —— 已落地（2026-08-12）；v12 另需 confidence_upper/refine_tier/refine_batch_size 三 key（T03 擴充，已落地）；[REDESIGN] **不新增** retranslate_context_sentences（主上裁示 2026-08-13：digest 窗口沿用既有 `pipeline.rolling_context_segments`，預設 6）
T03 08-10-glossary-llm-loop   ★ v12 主體（已落地，575+ tests）：corrections.json + LLM 修正 POS/NER + overlay 純函數（translator 吃標注移交 T09，2026-08-12 定案 A）；[REDESIGN] corrections 結構 kind → 頂層 pos/ner_dict_tags 兩 key；NER 移出 overlay（契約 5/3）
T04 08-10-nlp-sentence-split  [REDESIGN] ★ 收斂：per-stance 標注進 translator + nlp_digest 失效重譯機制（契約 1-7）；EOS 句界降為「長段細分」可選優化，不綁首版（契約 7）；--sentence 用 segment_ref
T05 08-11-nlp-lexicon         ★ RE-SCOPE v12：corrections.json 資料層模組（load/write/upsert/revision/low-conf/投影）；原 source-lexicon.tsv 職責作廢（v3 專屬）；[REDESIGN] corrections 結構支援頂層 pos 陣列 + ner_dict_tags 對映（契約 5）；ner_dict_tags 序列化（tuple key 需 list 化 JSON）
T06 08-11-prepare-nlp-cmd     ★ RE-SCOPE v12：prepare-nlp 命令（HanLP + LLM pos 修正 + corrections 寫入 + dict_tags 投影 BMESO 注入端）；原 glossary.db 錨點同步作廢（v3 專屬）；[REDESIGN] NER dict_tags 注入端實作（手動白名單 + corrections ner_dict_tags → MTL ner task `pipe.tasks["ner/..."].dict_tags`；契約 3）；注入時機 = prepare-nlp 重跑（sidecar 落 dict 修正後標注）
T07 08-11-prepare-nlp-set     ✗ DEPRECATED：TSV set 命令整個作廢（v12 無人工 set 流程；低 confidence 走 review-nlp --show-low + COMMENT 機制）；[REDESIGN] 不變（不實作）
T08 08-11-prepare-nlp-review  ★ RE-SCOPE v12：review-nlp 命令（pos+ner refine + 範圍 --chapter/--sentence/--paragraph + --confidence 覆蓋 + --show-low；只寫 corrections，不碰 sidecar/chapters）；[REDESIGN] 修 NER → 產 ner_dict_tags（dict_tags 形式，契約 3）；修 POS → pos 條目（契約 4）
T09 08-12-translator-nlp-consume ★ NEW：translator 直接吃 overlay 後 nlp 標注（$nlp_annotations 區塊 + system 規則動態加入 + orchestrator 接線 `apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)`；無 sidecar 退化）；[REDESIGN] translator 吃 sidecar（NER 已 dict 修正，不需 overlay NER）+ POS overlay → nlp_digest 接線（契約 6）+ skip 判定（orchestrator:1452 擴展，target 非空 AND digest==重算 → 保留，不符 → 重譯窗口 k..k+N）
```

- **依賴順序（DAG）**：T01/T02/T03 已落地（v12 主體）；T05 可並行（corrections
  資料層）；T06 必等 T01/T02/T03/T05；T08 必等 T05 + T01；T04 可延後；T07
  不實作（DEPRECATED）；**T09 依賴 T03 的 `apply_pos_ner_overlay` 契約
  （含 threshold kwarg，已落地）+ REDESIGN nlp_digest 機制（契約 6）**。
- 既有 08-10 弱相關任務：`08-10-glossary-honorific-support`（敬稱資料治理）、
  `08-10-honorific-keepstyle-fix`（prompt/agent 層）、`08-10-r18-seed-glossary`
  （seed 詞表 → glossary.db，間接資料上下游）——正交，不受 v12 影響。

## Requirements（v12，2026-08-12 定稿）

- **a. 命令拆分**：獨立命令 `prepare-nlp` / `review-nlp`（現 `prepare --nlp`
  保留並存）
- **b. `prepare-nlp` 職責**：HanLP tok/pos/ner per chapter（現有 runner 邏輯
  不改）→ **sidecar raw（只讀，不覆寫）** → LLM 全書自動修正 POS（**filter
  kind=pos**，Oracle #4）→ 套用規則寫入 **corrections.json**（conf ≥ 門檻
  自動寫、低 conf 留 key）→ **不 overlay 寫回 sidecar**（cli.py 原
  608-610 已刪）。冪等（兩層）：HanLP 層 digest 未變 → 跳過重標註；
  **LLM refine 層以 corrections `refined[chapter]`（kinds + source_digest
  全匹配，P1-2）判斷——既有有效 sidecar 未跑過 refine 仍須完成全書 LLM
  pass**；`--force` 強制重跑 refine（P1-3）。
  - **不做（v3 舊職責作廢）**：glossary.db 錨點同步、source-lexicon.tsv、
    freeze、HanLP dict 注入重標註、清空 nlp/ 全量重建——這些屬 v3 方向，
    見 Appendix B。dict_tags 投影（word→tag 純映射，**NER 用 BMESO +
    N-gram key**）仍由 T06 從 corrections 生成（Oracle #2），但那是給 HanLP
    的**輔助投影**，不是修正主通道。
    `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER dict_tags 已升級為
    **修正主通道（全走，prepare-nlp 注入 sidecar）**，不再是「輔助投影」；
    來源改為「手動白名單 + corrections `ner_dict_tags`」合流，非 v12 的
    「corrections 條目投影」。
- **c. `review-nlp`（逐章/逐句/逐段，LLM 修 pos+ner）**：範圍 `--chapter N` /
  `--sentence S`（segment_ref `ch{N}:text{M}:seg{K}`）/ `--paragraph P`
  （章內 text_segments 連續塊，沿 _pack_contiguous 包裝）可組合，缺省全書；
  `--confidence X` 覆蓋 config 門檻；`--show-low` 掃 corrections 列低
  confidence 條目（COMMENT 機制轉主上 review）；流程：載入範圍 chapters →
  refine → apply_fixes → 印 diff（from→to + confidence + comment +
  occurrence，用 `Text()` 物件防 Rich markup 偽造，P2-9）。**只寫
  corrections.json，不碰 sidecar、不碰 chapters**。
- **d. translator 直接吃 nlp 標注**（定案 B）：**> T09 owns**
  （08-12-translator-nlp-consume）——`_call_batch` 加 `nlp_annotations:
  str | None`（**render 後字串**，T09 design §2.2 定案，非 list[dict]）；
  user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文譯文】
  前）；system 規則**僅有標注時動態加入**（None → byte 相同承諾）；orchestrator
  翻譯步驟載入 sidecar + corrections → `apply_pos_ner_overlay(sidecar,
  corrections, threshold=config.nlp.confidence_upper)` → render →
  translator（無 sidecar → None 原路退化）。細節以 T09 prd/design/implement
  為準。**[REDESIGN（2026-08-13，契約 2/6）]**：T09 吃 sidecar 時 NER 已是
  dict 修正後標注（不需 overlay NER，契約 3）；並接線 nlp_digest per stance
  （`sha256(analyzer_id + overlay後標注[i-N..i])`，N = config
  `pipeline.rolling_context_segments` 預設 6）+ skip 判定擴展（orchestrator:1452：
  target 非空 AND digest==重算 → 保留，不符 → 重譯窗口 k..k+N；**避免全書重翻**）。
- **e. 閉環收斂**：主上確認譯文正確 → 停；一輪 review-nlp 後無新修正
  （corrections revision 無變化）→ 停；同 target+occurrence 連續 2 輪修正
  建議相同但主上仍不滿意 → 停，主上人工裁定。
- **f. config.yaml**：nlp 區段 `confidence_upper: 0.9`（default 門檻，
  review-nlp 可 `--confidence` 覆蓋）/ `refine_tier: strong` /
  `refine_batch_size: 20`（T03 已落地 [定]）。

## Constraints（v12）

- 不引進新 NLP 引擎、不訓練/微調模型（授權 + 成本）——**HanLP 模型授權 CC
  BY-NC-SA 4.0（僅研究用途），不得引入訓練/微調**
- **C1-C6（見上表）**：cloud LLM、HanLP 標注僅初始值、主上只看 ZH 譯文、
  LLM 不審譯文、fixer 全自動、低 confidence 走 COMMENT 機制
  - **Oracle review 2026-08-12 修正（C1 保證方式）**：`refine_tier: strong`
    是 **tier（品質等級），不是 provider**——tier 不等於「一定是 cloud
    LLM」。C1（cloud LLM）的保證是**操作前提**：`config.yaml` 的
    `llm.provider` 須為 cloud provider（deepseek/openai/openrouter/gemini
    等），**非** ollama/vllm/fake 本地；smoke 驗證實跑真實 provider 確認。
    文件不得再以 `refine_tier` 隱含 cloud 保證。
- 治理合規：**corrections.json 是修正 SSOT**；sidecar = 只讀 raw（寫入者僅
  HanLP runner）；overlay 是消費端即時純函數不落盤；**corrections 不觸
  glossary store**（glossary.db 仍 SSOT，只由 extractor/refine/resolve/seed
  寫入）
- sidecar **V1 schema 不遷移**：confidence/provenance 留 corrections，不寫
  sidecar（Oracle #1）
- fix 必帶 **occurrence**（chapter/text_index/segment_index/token +
  from-match 驗證）；僅 scope=global 升 dict_tags 投影（Oracle #3）
- **NER from 必填（P1-1）**：NER 只能改既有 span 型別；from:null 由
  RefineOutputError 拒絕；label space = msra span label，禁 BIO token tag
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER 修正全走 dict_tags
  （無 kind、無 from、BMESO label）；此語僅適用 POS 條目（POS 仍保留 from，
  契約 4）。
- **refined 綁 source_digest（P1-2）**：kinds + source_digest 全匹配才視為
  已 refined；缺 digest 舊 record → 未 refined
- LLM 輸出契約：JSON schema 化（fixes[]）；`_ask_json` parse 失敗回退預設值
  不中斷（Agent 契約）
- translator 對齊保證不破（等長數組 + 逐段兜底，translator.py:61-64,107-123）；
  無 sidecar → nlp_annotations=None 原路退化
- 字典 key 正規化與 glossary matcher 同（NFKC + casefold）

## Acceptance Criteria（v12）

- [ ] `prepare-nlp` 命令存在（T03 已落地）：HanLP 標注 → **sidecar raw（不覆寫）**
      → LLM 修正 POS（kind=pos）→ corrections.json 寫入（revision+1、
      occurrence 定位、from-match 驗證）
- [ ] confidence ≥ 門檻（config 或 `--confidence`）→ 自動寫 corrections + overlay
      套用；< 門檻 → 留 corrections 帶 key 不套用
- [ ] `review-nlp` 支援 `--chapter N` / `--sentence S`（segment_ref）/ `--paragraph P`
      （連續塊）範圍組合 + `--confidence X` 覆蓋 + `--show-low` 掃 corrections；
      **只寫 corrections，不碰 sidecar/chapters**
- [ ] `translate` 後譯文與 nlp 標注掛鉤：translator prompt 含標注區塊；無 sidecar
      書向後相容不破（**> 由 T09 驗收**）；**[REDESIGN]** nlp_digest per stance
      接線 + skip 判定（target 非空 AND digest==重算 → 保留，不符 → 重譯窗口
      k..k+N；只重譯失效窗口，避免全書重翻）
- [ ] sidecar V1 schema 不遷移（無 confidence 欄位）；corrections 帶完整
      provenance（from/confidence/comment/source/updated_at）+ refined 綁
      source_digest
- [ ] 重跑冪等（兩層）：HanLP digest 未變跳過重標註；LLM refine 層
      refined[chapter]（kinds+digest 全匹配）判斷；`--force` 強制重跑 refine；
      overlay 純函數同標注同輸出
- [ ] glossary.db 零變動（corrections 不觸 store；extractor/refine/seed 行為不變）
- [ ] **P1-4 integration acceptance（頂層 `pos` 完成後，legacy `entries/kind` 依賴
      徹底移除）**：POS 路徑完成頂層 `pos` 結構後——① overlay 只讀 `corrections["pos"]`
      （`apply_pos_overlay` 內建篩選，caller 不得自行篩 `entries`）；② nlp_digest
      計算的 overlay 輸入只用 `pos`（不篩 `kind`）；③ CLI `--show-low` 只掃 `pos`
      條目。**三者皆不得再讀 `entries/kind`**；**NER entry（legacy `kind=ner`）不得
      再由 overlay 消費**（NER 全走 dict_tags，契約 3）。驗證：`rg "entries"` /
      `grep "kind"` 於 overlay/digest/CLI low-confidence 路徑無殘留讀取。
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章、單一 span POS 修正 →
      overlay → 捕獲 prompt → live smoke
- [ ] T06 dict_tags 投影：NER 用 BMESO + N-gram key（2 prefix + target 或
      target + 2 suffix）；投影不需 from；來源 scope=global + conf ≥ 門檻
      **[REDESIGN（2026-08-13，契約 3）]**：NER dict_tags 為修正主通道——手動
      白名單 + corrections `ner_dict_tags` 合流注入 MTL ner task（prepare-nlp
      重跑，sidecar 落 dict 修正後標注，寫入者仍僅 HanLP runner）；無 kind、無
      from；**無 NER overlay**
- [ ] meta 連結：9 個 child tasks 掛接完成，依賴順序寫入 child artifacts
      （T06 必等 T01/T02/T03/T05；T08 必等 T05+T01；T07 DEPRECATED；T09 依賴
      T03 overlay 契約）；EOS 句界可延後
- [ ] 既有 08-10 任務的 prd 決策不被違背（尤其 r18-seed-glossary 的 SSOT 治理、
      honorific-keepstyle-fix 的 prompt 契約）

## Out of Scope（v12）

- POS 模型訓練/微調、更換 NLP 引擎
- LLM 審 ZH 譯文（C4，主上自己看）
- corrections.json 直接寫 glossary.db（全域禁止；glossary 仍只由既有通道寫入）
- source-lexicon.tsv / prepare-nlp-set / freeze / HanLP dict 注入重標註
  （v3 方向，作廢，見 Appendix B）
- 敬稱治理（屬 08-10-honorific-keepstyle-fix / glossary-honorific-support）
- 全書翻譯審校（現行 review 命令）不改動
- EOS 句界整合（→ T04，可延後；`--sentence` 用 segment_ref）

## Open Questions

- 無進行中開放題（Q1-Q6 已 v3 定案與 v9/v12 方向不符者已於 Appendix 標記
  作廢；v12 三定案見 §核心模型）。殘餘設計細節見 design.md、T03 research
  意圖原典與 `.trellis/spec/backend/flow-diagrams.md`。

---

## Appendix A（DEPRECATED，2026-08-12）：v9 舊方向全文

> **本附錄為 v9 方向完整保留（決策軌跡，不刪）**。v9 已於 2026-08-12 主上
> 定案 A 時作廢，被 v12（§核心模型）取代。**任何未來 AI session 讀到本附錄
> 時必須知道：這是歷史方向，不是現行設計**；現行設計見本文檔主體與
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`。
>
> v9 作廢原因（一句話）：Oracle P0——**overlay 覆寫唯一 raw baseline →
> 無法由 ledger 確定性重建 sidecar、from-match 失效**；主上另否決「分太多
> json」（pos.json/ner.json 雙檔 → corrections.json 單檔）。v12 = v9 的
> 最小修正（只改三處硬合約，其餘繼承 v9 已驗證契約）。

### v9 Goal

為無 NLP 背景的主上建立「**源文 NLP 標注修正閉環**」：`prepare-nlp`（HanLP
標注 + LLM 全書自動修正 POS 寫 correction ledger）→ `translate`（translator
直接吃 overlay 後標注）→ 主上讀 ZH 譯文發現錯 → `review-nlp`（by
chapter/sentence/paragraph 範圍 refine POS/NER、可覆蓋 confidence 門檻）→
`translate` 重譯 → 收斂。

### v9 核心模型（Oracle 審查定案）

**單一 SSOT：correction ledger**（`state/<book>/nlp/pos.json` + `ner.json`）。
nlp sidecar（`nlp/ch{N}.nlp.json`，**V1 schema 不遷移**）是**衍生投影
（只讀）**，由 ledger 確定性 overlay 重建。三份可寫真相（sidecar /
POS.json / NER.json）的問題在 Oracle 審查被否決，**正確目標 = per-book
correction ledger 驅動衍生 sidecar**。

```
 ① prepare-nlp <input> [--confidence X]
      HanLP tok/pos/ner → sidecar（V1，不變）
      LLM 全書自動修正 POS（filter kind=pos）→ correction ledger pos.json
      （conf ≥ 門檻自動寫；低 conf 留 ledger 帶 key 不套用）
      overlay 重建 sidecar（從 ledger 確定性重建，消 LLM 重跑隨機）
 ② translate <input> → orchestrator 讀 overlay 後標注 → translator 直接吃
 ③ 主上讀 ZH 譯文，發現錯（源文 POS/NER 標注錯 → 譯錯）
 ④ review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
      [--confidence X] [--show-low]
      範圍內 LLM review/refine POS+NER，X 覆蓋 config 門檻
 ⑤ translate <input> 重譯 → 主上再看
 ⑥ 收斂：譯文對 / 無新修正
```

### v9 三個定案（2026-08-12）

1. by stance = by sentence + by paragraph 都要（1A + 1B）
2. translator 直接吃 nlp 標注（選項 B）
3. low-confidence 出口：confidence 帶 key 留 correction ledger，
   `--show-low` 掃 ledger（sidecar V1 不遷移）

### v9 vs v12 關鍵分歧（對照表，防止誤讀）

| 面向 | v9（DEPRECATED） | v12（CURRENT） |
|---|---|---|
| 修正載體 | pos.json + ner.json 雙檔 | **corrections.json 單檔**（POS+NER 帶 kind）|
| sidecar 角色 | 衍生投影，overlay 覆寫重建 | **只讀 raw baseline**（寫入者僅 HanLP runner）|
| overlay | 落盤重建 sidecar | **消費端（translate）即時純函數不落盤** |
| refined | per-chapter provenance（kinds/revision）| **+ source_digest**（kinds+digest 全匹配才視為已 refined，P1-2）|
| NER from | 可 null | **必填**（from:null 由 RefineOutputError 拒絕，P1-1）|
| translator | 同（直接吃）| 同（> T09 owns）|
| dict_tags | word→tag（未定 BMESO）| **NER 用 BMESO + N-gram key**（主上 2026-08-12 定案）|

### v9 Requirements / Constraints / Acceptance

> 與 v12 重疊者已併入本文檔主體（Requirements / Constraints / Acceptance
> Criteria / Out of Scope 均為 v12 版）。v9 專屬差異僅在「雙檔 vs 單檔、
> overlay 落盤 vs 純函數」——已由上表覆蓋。v9 完整的 Oracle 六項修正表見
> 意圖原典 §2，v9 子任務映射見意圖原典 §1 版本軌跡。

---

## Appendix B（DEPRECATED，2026-08-12）：v3 舊方向全文

> **本附錄為 v3 方向完整保留（決策軌跡，不刪）**。v3 已於 2026-08-12 主上
> 第三次方向糾正時作廢，被 v9 取代、再由 v12 定型。**任何未來 AI session
> 讀到本附錄時必須知道：這是歷史方向，不是現行設計**；現行設計見本文檔
> 主體與 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`。
>
> v3 作廢原因（一句話）：主上要的是「**LLM 自動修正標注 + translator 直接
> 吃**」，不是「人工 review → set → freeze → dict 注入重標註」的資料清理
> 循環（見 research 意圖原典 §0.3 第三次糾正）。

### v3 Goal

為無 NLP 背景的使用者建立「NLP 標註 → LLM 候選 → 人工覆寫（set）→ freeze →
錨點增量同步 → dict 注入全量重標註」的資料清洗循環。命令家族：`prepare-nlp`
/ `prepare-nlp-review` / `prepare-nlp-set`，取代現行 `prepare --nlp` 單一入口。

### v3 核心模型（主上 + Oracle 審查定案）

**兩個不可互相 materialize 的 SSOT：**
- **SSOT #1 source lexicon**（`state/<book>/source-lexicon.tsv`，僅原文側）
- **SSOT #2 glossary.db**（source→target 翻譯對照，**不可重建**）

**HanLP dictionary 是兩者的唯讀投影**；nlp/ch*.json sidecar 才是可丟棄
派生產物，每輪全量重建。

### v3 子任務分解（8 個 child tasks）

```
T01 08-10-r18-resume-nlp      [定] sidecar 契約 + 補跑 —— 已落地（v12 仍有效）
T02 08-10-nlp-config-params   config.yaml nlp: 區段 —— 已落地（v12 仍有效，另擴三 key）
T03 08-10-glossary-llm-loop   每書 glossary dump → assets/{lang}.json → HanLP dictionary C 通道（v12：re-scope 為 corrections 主體）
T04 08-10-nlp-sentence-split  HanLP EOS 句界（可延後）（v12 仍有效）
T05 08-11-nlp-lexicon         source-lexicon.tsv 讀寫模組 + upsert_term 契約小改（v12：re-scope 為 corrections 資料層）
T06 08-11-prepare-nlp-cmd     prepare-nlp 命令：重建標註 + dict 組裝 + 錨點同步（v12：re-scope，去掉錨點同步）
T07 08-11-prepare-nlp-set     prepare-nlp-set 命令：TSV list/confirm/freeze/unfreeze（v12：DEPRECATED 不實作）
T08 08-11-prepare-nlp-review  prepare-nlp-review 命令：LLM 候選 → lexicon pending（v12：re-scope 為 review-nlp）
```

### v3 Requirements（主上計畫 a–f + 已定案決策，全部 DEPRECATED）

- **a. 命令拆分**：fork 現行 `prepare` / `prepare --nlp` 為獨立命令
  `prepare-nlp`
- **b. `prepare-nlp` 職責**：句子切分 + 產出 tok/pos/NER json；接受 HanLP
  dictionary 注入重標註；**全量重建語意**（清空 nlp.json；glossary.db 只做
  錨點增量同步，**不清庫**）
- **c. `prepare-nlp-review`（逐章，LLM 只讀不寫 json，source-side only）**：
  逐章讀 nlp.json 產出候選覆寫清單；候選導向 `prepare-nlp-set`
- **d. `prepare-nlp-set`**：主上覆寫/確認候選詞條；**永不直接寫 glossary.db**；
  可 freeze
- **e. 閉環**：review → set confirm → freeze → 重跑 `prepare-nlp`（全量重建
  + 錨點增量同步）→ 回 review
- **f. 資料清洗循環**：循環只改進 **NLP 斷詞品質**（source lexicon）；翻譯
  對照（glossary.db）不在此循環內重建
- **Q1 已決**（LLM 只讀不寫 json，修正 = dict 注入重標註）
- **Q2 已決**（分型別歸宿）：名詞/人名/敬稱 → glossary.db（source 錨定）
  **且**進 HanLP dict；動詞/形容詞 → 僅進 dict
- **Q3 已決**（C：TSV 純文字檔 + 薄 CLI）：`source-lexicon.tsv`
- **Q4 已決**（覆寫作用層 = HanLP dictionary C 通道，無 post-hoc patch）
- **Q5 已決**（A：候選直接進 set 檔）：候選直接寫入 TSV 標 pending
- **Q6 已決**（C：兩層作用域）：global 資產 + per-book 覆寫層

### v3 vs v12 關鍵分歧（對照表，防止誤讀）

| 面向 | v3（DEPRECATED） | v12（CURRENT） |
|---|---|---|
| 修正主通道 | HanLP dict 注入重標註 | corrections.json + overlay 即時純函數 |
| 人工介面 | prepare-nlp-set（TSV confirm/freeze）| review-nlp --show-low（COMMENT 機制）|
| LLM 角色 | 產候選（只讀 nlp json）| 自動修正寫 corrections（pos）+ refine（pos/ner）|
| translator | 不觸發 nlp | 直接吃 overlay 後標注（> T09）|
| SSOT | 雙源（TSV lexicon + glossary.db）| 單一 corrections.json（sidecar = raw 只讀）|
| glossary.db | 錨點增量同步（唯一例外）| 完全不觸 |
| config | token_mtl/token_eos | + confidence_upper/refine_tier/refine_batch_size |

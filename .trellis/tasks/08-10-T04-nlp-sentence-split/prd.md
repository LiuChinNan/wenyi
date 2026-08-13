# PRD — 用 HanLP 句/段分割替代字數分段

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT**。本任務經主上多輪 redesign
> 裁示（2026-08-13）收斂為「**per-stance 標注進 translator + nlp_digest 失效重譯
> 機制**」，取代 v1「EOS 句界投影」定位。v1 全文保留（DEPRECATED 標記，決策軌跡
> 不刪）；**現行契約以本檔「REDESIGN 定稿」段為準**。
>
> **⚠️ 本檔是 high-entropy 契約**：每條契約附主上原話（一字不改，含錯拼）、
> 決策演進鏈、被否決選項、實錘出處。**禁止精減成結論式摘要**——先前把主上意圖
> 壓成 low-entropy 結論，導致其他 AI session 誤判決策因果（主上 2026-08-13 批判：
> 「You always summary my context into low entropy text. you bad always.」）。
> 改寫/引用本檔時保留因果鏈，勿只抄結論。

## REDESIGN 定稿（2026-08-13 主上多輪裁示收斂，現行契約）

> **本段是 T04 現行契約 SSOT（HIGH-ENTROPY，禁止精減）**。2026-08-13 主上多輪
> redesign 裁示收斂，本任務從「EOS 句界投影」轉型為「**per-stance 標注進 translator
> + nlp_digest 失效重譯機制**」。下方 v1（Goal/Requirements/Background/AC）語意被
> 本段取代；**任何未來 AI session 讀本檔，以本段為準**，v1 段僅是決策軌跡。

---

### 0. 價值排序根（所有設計決策的地基，主上原話，勿違背）

> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他
> 很快，還比較好。fuck you」
> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。以 nlp 為主，
> LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才 80 分，我還能續修才
> 重要，才 100 分。」
> 「我高估了機器的品質」

**推導（每一條設計決策都要通過這個排序檢驗）**：

| 資源/成果 | 價值 | 設計含義 |
|---|---|---|
| HanLP（NLP raw 標注） | 便宜、本地、快、可隨時重跑 | **raw 不是資產**；重標註零心疼；所有「保護 raw」的設計都是錯的（v10 overlay 覆寫 sidecar 因此被否決） |
| LLM 自動修正（corrections/review） | 80 分 | 可自動、但信任有限（from-match 防錯位；confidence 門檻） |
| **主上續修** | **100 分** | **設計核心目標 = 讓主上能續修**：低信心項可查（--show-low）、修正可持久（corrections.json）、修正後能正確觸發重譯（本任務 nlp_digest） |

**本任務的定位**：主上修正 NER（dict）後，系統要**正確、最小成本**地把修正帶進
譯文——這就是「讓主上續修順暢」在 NER 通道的落地。做不好 = 主上修了等於沒修
（P0：dict 變更不觸發重譯），主上對機器的信任崩塌。

---

### 1. 引爆點（主上原話，一字不改——本輪 redesign 的起因）

> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。
> 所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何
> apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」

**拆解（主上意圖的完整語義，勿精減）**：
1. 主上不懂 ja → 唯一判斷依據是「zh_TW 譯文 vs 上下文對照」→ 發現譯錯 → 回去
   修正 NER。
2. 修正 NER 後**必然要重譯**（「改了斷句，不重譯，如何 apply new NER & new zh_TW
   OUTPUT?」）——沒有「修正 NER 但不重譯」的選項，那是假閉環（見 P0 審查發現：
   舊契約下改 dict 後 prepare-nlp 把章節 skip 掉，重譯永不觸發，主上的修正做無用功）。
3. **硬約束 = 避免全書重翻**——只重譯「受影響」的 chapter/窗口。這條約束定義了
   本任務的全部設計空間：**「受影響」如何精確界定 → 界定得越準，重譯成本越低，
   主上續修體驗越好。**

### 2. 方法論教訓（主上原話，本 redesign 全過程的作業紀律）

> 「You should dig into repo code first, these are suck questions」
> 「1. 你還是沒看懂 existing redo implement。Read `state/**/ch*.json` first. The redesign again」
> 「2. FUCK! existing repo are already stance level tranlating」
> 「Why from? I don't need `from`」
> 「Why `["O","O","O","O","S-PERSON","O","O","O","O","O","O","O","O"]`?
>    Maybe -2, target or target +2」
> 「FUCK, can you reference HanLP usage, don't guess and adding suck keys usless.
> `https://github.com/hankcs/HanLP/blob/doc-zh/plugins/hanlp_demo/hanlp_demo/zh/ner_stl.ipynb`
> It's only `ner.dict_tags = {('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`」
> 「You are ai, 你看不懂人寫的 code? 不能先看懂 code 再問嗎? YOU SUCK!」

**教訓（寫進本契約，未來 AI 勿重犯）**：
- **先 dig repo code + state 資料，再設計**：design 前先讀 `state/**/ch*.json`、
  既有 redo 機制（清 target → translate 重跑 → skip）、既有標注結構。
- **Reference 真實 API，勿猜格式**：HanLP dict_tags 的正確用法是
  `{N-gram tuple: 等長 BMESO tuple}`（ner_stl.ipynb），不是 self-invented 的
  `from` 欄位、不是 13 個元素的全句陣列——「猜 key」= 無用鍵。
- **先讀 code 找答案，再問**：能自己查到的（repo 既有 code、HanLP 官方 demo）
  不要問主上。

### 3. per-sentence 標注需求（主上重申，一字不改）

> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
> 一起餵給 LLM translator，以增進翻譯正確率」

**語意**：per-stance 標注（tok/pos/ner）必須**與 source 一起進 translator prompt**
（T09 落地點：`$nlp_annotations`）——標注不是拿來看的，是拿來喂 LLM 增進翻譯
正確率的。任何「標注產出但 translator 不消費」的設計都是沒用的。

### 4. 領悟（state 實錘，主上糾正後）

> 「FUCK! existing repo are already stance level tranlating」

**實錘**：**現有 segment 已是 stance 級翻譯單位**（ch10 實測 218 段、source 中位
31 字元、max 97 = 日文輕小說句長）——「每句翻」= 現有翻譯機制，**不需重構
Document**。缺的是：① per-stance 標注進 translator（T09）；② 標注變更的
失效重譯機制（nlp_digest，本任務）。**「斷句」問題在本任務語境下 = 「改 NER 後
哪些譯句要重譯」的窗口問題，不是把 Document 切成更小單位的問題。**

---

### 契約 1：翻譯單位 = 現有 chapter segments（= stance）

- **Why**：主上領悟 existing repo 已是 stance 級翻譯（§4 實錘）。翻譯單位
  已對齊，任何「另建句子層翻譯單位」都是重構 Document → 引爆全書重譯 +
  corrections 靜默失效（occurrences 四元定位依賴現有 segments 結構）。
- 不動 Document、不動 segmenter、不動 translator 對齊（等長數組）。
- **被否決**：v1「EOS 句界投影進 translator 網格」路線——REDESIGN 後降為
  契約 7 可選優化，不綁首版。

### 契約 2：per-stance 標注（T09 落地點）

- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。
- **Why（主上 §3 原話）**：標注要跟 source 一起喂 LLM 增進翻譯正確率——
  不是為了存檔，是為了消費。

### 契約 3：NER 修正通道 = HanLP dict_tags（全走，無 kind/from）[2026-08-13 主上三點裁示 1]

**主上三點裁示（一字不改，2026-08-13 雙通道修正定案）**：

> 「1. 全走 HanLP dict_tags, （手動白名單 + corrections 自動生成 dict_tags 形式）
> => yes, kind, from 移除 => yes
>  2. POS 修正：保持 corrections（LLM 自動，POS 無 dict_tags 手動通道） => yes
>  3. dict_tags 注入時機：prepare-nlp 重跑時注入（sidecar 直接落修正後標注） => yes」

**Why 全走 dict_tags（而非 LLM overlay）**：
- HanLP dict_tags 是**官方原生機制**（Tagger.dict_tags setter，tagger.py:205-225；
  TupleTrieDict.parse_longest trie 連續 n-gram 最長前綴匹配，tagger.py:185-191
  純覆寫）——不是自造格式，**不會被 HanLP 內部邏輯踩掉**。
- 主上 1.6 原話：dict_tags 用法極簡 `{('名字','叫','金华'): ('O','O','S-PERSON')}`，
  不需要 `from`、不需要全句陣列。
- **kind/from 移除**：dict_tags 純覆寫語意自帶「修正後標注」，不需要 kind
  （區分 POS/NER 通道——NER 全走 dict_tags，頂層 key 當 hint）也不需要 from
  （dict_tags 是 N-gram 覆寫，無「現標注 == from」防錯位需求；防錯位是 POS
  LLM 全書自動修正才需要的，見契約 4）。

**形式（官方 ner_stl.ipynb 實錘，勿猜）**：
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案：
  「dict_tags is N-gram to target NER. better 2 prefix + target NER or target
  NER + 2 suffix」）；value = 與 key 等長 BMESO tuple
  （`{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- 來源：手動白名單 + corrections 自動生成，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`；本地 source 實錘：
  `multi_task_learning.py:111` tasks dict、`tag_ner.py:110` dict_tags）。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅
  HanLP runner，sidecar 契約不破）。NER 修正不需 overlay（dict_tags 已落 sidecar）。

**失效觸發（主上裁示 A 案，2026-08-13）——本任務與 T06 的關鍵接縫**：

> 「1. A：dict identity（手動白名單 + corrections ner_dict_tags 的 revision/hash）
>    併入 analyzer_id_for 複合身分」

- dict identity = hash(手動白名單 + corrections `ner_dict_tags` revision/內容)
  **併入 `analyzer_id` 複合身分**（`"<mtl>|eos:<eos>|dict:<dict_identity>"`，
  格式見 design R3）——dict 變 → analyzer_id 變 → `nlp_chapter_is_valid` 判無效
  → sidecar 重標註 → NER 變 → nlp_digest 變 → 重譯窗口。
- **空 dict（無修正）→ analyzer_id 與現況 byte 相同**（向後相容，既有 sidecar
  不失效）。
- dict identity 由 T06 注入端計算（職責見 T06 prd 契約 3），runner
  `analyzer_id_for` 納入（本任務實作）。
- **A 案的歷史脈絡（勿當新機制看待）**：v9 曾有
  `rebuild_fingerprint = hash(source_digest + analyzer_id + dict_identity)`
  （T06 prd:464）但被 v12 作廢時一起丟掉——**A 案 = 把這個被丟掉的失效鏈起點
  找回來**，不是新發明。P0 審查發現：改 NER dict → prepare-nlp → 
  `nlp_chapter_is_valid`（source_digest + analyzer_id 不變）→ 章節被 skip
  （runner.py:363-366）→ sidecar NER 原樣 → digest 不變 → 重譯永不觸發
  （**主上引爆點場景在舊契約下做無用功**）。

### 契約 4：POS 修正通道 = corrections（保持 v12）

- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3——LLM 全書自動修正需現標注
  == from 才套用，防同詞異義誤改）。
- **Why POS 不走 dict_tags**（主上三點裁示 2）：POS 無手動通道需求，LLM 自動
  修正 + from-match 已足夠；dict_tags 是 NER 專用（target N-gram 覆寫）。

### 契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind

**主上原話（一字不改，結構精簡的動機）**：

> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

**決策**：頂層 `pos` + `ner_dict_tags` 兩個 key 取代 `kind` 欄位。

```json
{"revision": 7, "refined": {"3": {"revision": 7, "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "專名（器官）"}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```

- **載體（on-disk JSON）**：`ner_dict_tags` 用 list-of-objects（`[{tokens, tags}]`），
  load 時轉 `dict[tuple[str,...], tuple[str,...]]` 供 HanLP 注入（T06 職責）。API 層
  tuple dict 表示（HanLP `dict_tags`）見契約 3——`{('前詞1','前詞2','秀一くん'):
  ('O','O','S-PERSON')}`；兩者互為表示，勿混淆。
- `pos` = POS 修正條目（overlay 消費）；`ner_dict_tags` = LLM 自動生成的 NER
  dict_tags（prepare-nlp 注入）；手動白名單另存（同 dict_tags 形狀）。
- **kind 欄位移除**（頂層 key 當 hint）。
- **Why 精簡**（主上 §1.8 + 0812 教訓「Why must splited to so many json?」）：
  修正載體要**少欄位、少檔案**——keep source + final update state in one json 的
  精神；欄位越少，人工續修越容易。

### 契約 6：失效機制 = nlp_digest per stance（翻譯輸入戳記）

**N 值演進鏈（三階段裁示，勿只留最新版——這是本契約最高熵決策）**：

| 階段 | 裁示 | 出處 |
|---|---|---|
| ① 初議 | 「yes nlp_digest should include -N + target_stance + +N stances NLP output?」 | 1708 §1.5 |
| ② 改議 | 「2. Yes, but I changed my mind, only +N, no -N.」——**digest[i] 只蓋 [i-N..i]，失效範圍 k..k+N**（rolling context 語意：前文含改句新譯文 → 後面譯句受影響；前面不受影響） | 1708 §1.5 |
| ③ 定案 | 「2. No `retranslate_context_sentences` config, use `rolling_context_segments` config instead」——**N 直接用既有 `pipeline.rolling_context_segments`（預設 6），不新增 key** | 1808 §1 裁示 2 |

**③ 的完整因果（審查發現 → 裁示）**：
- 舊契約 N = 新增 `nlp.retranslate_context_sentences`（預設 2）——但審查發現
  **N=2 < 前文譯文窗口 6**（config.py:57 `rolling_context_segments: int = 6`，
  實錘 config.py:139 PipelineConfig）→ k+3..k+6 是「舊語境下的譯文」卻被保留 →
  語境不閉合。
- 主上裁示 2：**N 直接用 `pipeline.rolling_context_segments`**（既有 key，預設 6，
  非 nlp 區段）→ digest 窗口與 translator 前文譯文窗口**同一個 N** →
  **語境閉合**：改句的新譯文正好涵蓋其前文影響範圍。不需新增任何 config key。
- **nlp_digest = 翻譯輸入戳記**（主上裁示 3）：「3. Fix and make sure nlp_digest
  是「翻譯輸入戳記」 in upcoming tasks」——digest 蓋的是「該句翻譯時 LLM 實際
  看到的輸入」（analyzer_id + overlay 後標注窗口 [i-N..i] 的 hash）；輸入變 →
  戳記變 → 該句失效重譯。

**契約本文**：
- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config **`pipeline.rolling_context_segments`**（既有 config，預設 6）。
- 改 NER dict → **analyzer_id 的 dict 段變（契約 3）→ sidecar 重標註 → NER 變
  → digest 變**；改 POS corrections → overlay 變 → digest 變 → **失效範圍 =
  k..k+N**（自己 + 後 N 句；前文譯文含改句的新譯文，前面譯句不受影響）。
- skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
  （orchestrator:1452 現行判定擴展）。
- **避免全書重翻**（主上核心約束，§1 引爆點第 3 點）：只重譯失效窗口，其餘原樣。

### 契約 7：EOS（本任務原名）降級 + 語義擴散不可得

- 段已≈句（§4 實錘）→ EOS 降為「長段細分」可選優化（非核心，不綁首版）。
- 語義擴散工具：HanLP 2.1.3 **無 ja 語義模型**（實測 introspect：SDP zh/en only、
  coref 模組不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散不可行，
  **N 窗口（`pipeline.rolling_context_segments`）取代**（主上接受）。
- **v1 EOS 資產仍有效**（勿重做）：analyzer_id 複合（v1 §2.3）、u3000 佔位保護
  C'（主上 2026-08-13 裁示：`\u3000` 是排版線索非垃圾，predict 前佔位保護、
  還原後保留；實測 324 → 0 join-fail）、EOS 載入（V2 spike 通過：ja 標點
  missing NONE）。**EOS v1 程式碼已完整落地**（runner.py 40-69/213-286：
  `_EOS_MODELS`、`_ensure_eos_pipe`、`_sentence_projection`、analyzer_id 複合
  98-123；test_nlp.py:664-669 已更名
  `test_token_eos_yes_ja_uses_multilingual_eos_model`）。

---

### REDESIGN 影響面（跨任務，所有權邊界）

| 任務 | 職責 | 所有權邊界（勿越界） |
|---|---|---|
| T04（本任務） | **nlp_digest 機制本體**：config（不新增 key，沿用 rolling_context_segments）/ `nlp_digest_for` 計算 / skip 判定 / meta 寫入 / 測試 + runner `analyzer_id_for` 納入 dict identity 參數 | 不注入 dict_tags（T06）；不接 translator prompt（T09） |
| T06 | NER dict_tags 注入端（手動白名單 + corrections ner_dict_tags → MTL ner task） + **dict identity 計算**（hash(白名單 + ner_dict_tags revision)，供 runner analyzer_id 併入） | 不實作 digest/skip |
| T08 | review-nlp 修 NER → 產 `ner_dict_tags`（dict_tags 形式） | — |
| T09 | translator 吃 sidecar（NER 已 dict 修正）+ POS overlay → **對接** T04 的 nlp_digest 機制（digest 窗口 N = `pipeline.rolling_context_segments`）| **不重複實作計算/寫入**（所有權矛盾曾導致 T09 design 自建 `_compute_nlp_digest`，已除名——見 P1 審查發現） |
| T03/T05 | corrections 結構 `kind` → `pos`/`ner_dict_tags` 頂層 key；NER 移出 overlay | — |

> **P1 所有權矛盾（2026-08-13 審查發現，已統一）**：T04 prd:94、T09 prd:58-62、
> T09 design:56-63 曾宣稱 T09 做「skip 判定 + `_compute_nlp_digest`」；T04
> implement:31-32 + T09 implement:54-59 宣稱 **T04 owns 機制本體、T09 只對接**。
> 矛盾已統一為後者（上方表格）。**未來 AI 勿再把機制實作寫進 T09。**

---

### 實作完成 + Oracle 審查裁定（2026-08-13，決策軌跡落檔）

> 本段是**執行結果與審查裁定 SSOT**。bf5cc4b commit 只落契約（上方 REDESIGN
> 定稿段），執行結果與審查裁定曾只留在 session 對話——**導致其他 AI session
> 讀檔後誤判本任務未實作**（主上 2026-08-13 痛批：「previous update are useless
> and let other AI session always misleaded. you bad always.」）。本段補齊
> 因果鏈，未來 AI 讀本檔即知：做了什麼、偏離什麼、誰裁定、為什麼。

**執行狀態**：機制本體已實作完成（`nlp/digest.py` + orchestrator skip 判定 +
meta 寫入 + runner dict_identity + 19 tests，全綠）。完整執行結果與偏離軌跡見
`implement.md`「實作完成摘要（2026-08-13）」段。

**四條決策軌跡（勿精減，讀 implement.md 同段取得完整因果）**：

1. **不另做 +N 擴展**（tre-1 裁定，ora-1/orchestrator 接受）：digest 窗口重疊
   已自帶「標注第 k 段變 → digest[k..k+N] 全變」語意，與主上「only +N, no -N」
   裁示一致；再顯式擴展會在斷點續跑缺譯段誤重譯已譯內容。
2. **dict 失效鏈端到端留接縫給 T06**（tre-1 裁定，ora-1 接受）：runner 收
   `dict_identity`（T04 職責）落地並單測；consumer wiring 屬 T06（T06
   prd:81-96），以測試名明示接縫未閉合——**勿誤判整鏈已閉合**。
3. **corrections 損壞 fail-fast**（tre-1 裁定，ora-1 接受）：`_nlp_digest_map`
   傳播 ValueError（沿 ledger 嚴格校驗），不靜默降級——靜默會保留忽略
   corrections 的舊譯文。
4. **ORA-1 P1 降級裁定（orchestrator 複核，2026-08-13 主上授權 senior 複核）**：
   T04 消費 v12 `entries/kind`（ledger.py:16-42 現行 SSOT）**不是 bug**——結構 B
   （`pos`/`ner_dict_tags`）是 T03/T05 設計目標未落地；無真實語料案例（4 本真書
   全無 nlp/）；所有權邊界明文排除 corrections 遷移。**未來 AI 讀到 T04 用
   `entries/kind` 不得當 bug 修，不得在 T04 加新舊格式 adapter**；T03/T05 落地
   結構 B 時改 `_nlp_digest_map` 讀取（orchestrator.py:440-442）即可。

---

> **v1（下方）DEPRECATED**：EOS 句界投影定位、analyzer_id 複合失效、u3000 佔位保護
> （C'）仍有效技術資產；但「句子=sidecar 投影、消費端選用」語意被 REDESIGN 取代——
> 翻譯單位已是 stance，句子細分僅為可選優化。
>
> **版本狀態（2026-08-12）：v12 CURRENT**。本任務是 **EOS 句界能力**任務，**與
> v12 三硬改正交**——v12 只改 corrections 載體（pos.json/ner.json → corrections
> .json 單檔）、sidecar 寫入者（只讀 raw，僅 HanLP runner）、overlay 形式（消費
> 端即時純函數不落盤），**不影響「句界切分」能力本體**。但本任務引用 sidecar /
> T03 契約時**需對齊 v12**（sidecar 只讀 raw、寫入者僅 HanLP runner、overlay
> 消費端即時純函數不落盤、corrections.json 單檔合一；見 Background 因果段）。
> EOS 句界能力**不綁首版**：`--sentence` 定位用現有 segment_ref，無需 EOS
> （見下方主上原話 + 決策軌跡）。

## 主上原話（--sentence 定位需求 + EOS 延後依據，勿轉述）[DEPRECATED by REDESIGN（2026-08-13）]

> **[v1 語，僅決策軌跡]**。REDESIGN 後本任務核心 = nlp_digest 失效機制（見上方
> REDESIGN 定稿段）；「--sentence 用 segment_ref」屬 T08 review-nlp 定位契約
> （不變），「EOS 句界」降為長段細分可選優化（契約 7）。本段保留原 v1 決策軌跡。

> **主上 6 步規格第 5 步**（意圖原典 §0.3，一字不改）：「Use `review-nlp`
> command to review/refine POS /NER by chapter or by stance with arg to
> override confidence level upper.」——主上規格只要求 **by chapter or by
> stance** 定位，**未要求語言學句界（EOS）**。這是本任務「`--sentence` 用
> 現有 segment_ref 即可定位」的上游需求。

> **主上定案 1A+1B**（意圖原典 §0.4，meta prd 定案）：「by stance = by
> sentence + by paragraph 都要」：`--sentence S` 用**現有 segment_ref**
> `ch{N}:text{M}:seg{K}`（現有標注即有，沿 review_evidence.py:40-57
> SegmentRef.ref）；`--paragraph P` 用章內 text_segments 連續塊。

> **EOS 延後定案（主上定案，meta prd/design 2026-08-12）**：EOS 句界**不綁
> 首版**。現行句子切分是 regex（`ingest/segmenter.py:25`）+ 字數上限
> `max_chars_per_segment`（1200），`--sentence` 用 SegmentRef 即可定位，無需
> 語言學句界。本任務（EOS 句界能力）**可延後**，不阻塞 meta 命令層交付。

## 決策軌跡（EOS 句界為何可延後）

- **選了什麼**：`--sentence` 定位用**現有 segment_ref**（`ch{N}:text{M}:seg{K}`，
  現有標注即有，不綁 EOS）；EOS 句界能力（本任務）**降為可延後的進階優化**，
  非 review-nlp 定位的前置依賴。
- **否決了什麼**：否決「`--sentence` 需先有語言學句界才能用」的假設——主上
  6 步規格第 5 步（by stance）本就可用既有 segment 定位，不必等 EOS。
- **為什麼**（主上定案）：現行句子切分（regex + 字數上限）已足以支撐
  `--sentence` 定位；EOS 是「翻譯網格下探到語言學句子」的進階目標，不綁首版
  即不阻塞 meta 命令層交付。
- **代價**：翻譯網格暫時維持「字數段」粒度，batch 對齊 / glossary 抽取享受
  不到語言學句邊界；本任務完成後 `--sentence` 可選用 EOS 細分，但非首版必要。
- **版本演進**：v9 `--sentence ch{N}-text{M}`（review_loop.py:751）→ **v12
  `ch{N}:text{M}:seg{K}`**（SegmentRef 同構；v9 格式為 Oracle 對抗性修正，
  見 T08 prd Background 定案 1A+1B）。

## Goal [DEPRECATED by REDESIGN（2026-08-13）]

> **[v1 Goal，僅決策軌跡]**。REDESIGN 後本任務核心交付 = **nlp_digest per-stance
> 失效重譯機制**（見上方 REDESIGN 定稿段契約 6）；「翻譯粒度下探到句子」的 v1 目標
> 由契約 1 取代——翻譯單位已是現有 segment（= stance，實錘段≈句），不需句子層。
> EOS 句界僅為契約 7「長段細分」可選優化。

將翻譯粒度（翻譯網格）下探到「句子（stance）」層級，以 HanLP 句子分割（EOS 模型）做源文切分，取代/補強現有的「字數閾值 + 標點 regex」分段。目的：翻譯/對齊的原子單位從「字數塊」變為「語言學句子」——batch 對齊、review 對齊、glossary 抽取都因更精準的邊界而受益。

## Background（證據）

- 現有切分三層（explorer 報告）：
  1. reader 按標題/空行分章分段（`text_reader.py:40-84`）
  2. 超長段按句末標點 regex `_SENT_SPLIT = re.compile(r"(?<=[。．.!！？?…\n])")` 拆（`segmenter.py:25,47-66`）
  3. 批內按 `max_chars_per_batch` 字數貪心打包（`segmenter.py:147-166`）
- 切分依據是**字數 + 標點啟發式**，非語言學句邊界。
- HanLP runner（`runner.py:19-22`）只載 MTL 模型、只出 tok/pos/ner，**無 SENT/EOS 組件**，故目前無法直接拿句界切分。
- HanLP EOS 模型（`eos.html`）：zh 有 `UD_CTB_EOS_MUL`（UD2.3+CTB9）；ja EOS 模型待確認（eos 頁截斷未見，設計階段需補抓）。
- **T01 落地後的契約關係（2026-08-11，Oracle review 釐清因果）** **[DONE — T05 前狀態，歷史決策軌跡，非現行契約]**：sidecar 曾定型 `[定]`（schema_version/source_digest/analyzer_id + segments + lexical_evidence）。**T05（2026-08-13）已移除 schema_version 欄位**——現行契約 = `source_digest` + `analyzer_id` 兩項（見 flow-diagrams.md T05 段、glossary-guidelines.md §Common Mistakes，勿把 schema_version 寫成現行 sidecar 欄位）。**`source_digest` 只 hash 章節 index/segment source（runstore.py:37-52），不涵蓋 EOS 模型、EOS 開關或句界演算法**——所以：
  - **源文變動** → `source_digest` 變 → 觸發 analysis 重建（既有機制）。
  - **EOS 設定/模型變動** → `source_digest` **不變** → 需由 **composite `analyzer_id`**（模型身分含 EOS 組件）或本 task 的 **analysis/rebuild fingerprint** 失效舊句界。
  - ~~**sentence-boundary 欄位首次加入 sidecar 時 → 遞增 `NLP_SCHEMA_VERSION`（runstore.py:34），舊檔視為過期重跑**~~ **[DEPRECATED，被 T05（2026-08-13）取代]**：T05 移除 schema_version 欄位本身（主上裁示「不要 json schema version」）；v1 改以 `sentences` **可選欄位** + analyzer_id 複合身分承擔失效語意（見下 v1 設計修正）——「可選欄位零破壞」精神不變。
  - 此因果必須寫死在設計中，避免「換 EOS 模型後舊句界被當有效」的靜默誤用（與 T01 契約同源的精神：校驗不符即重跑）。
  - **v1 設計修正（2026-08-13，design.md §3.1 契約決策取代本段舊提議）**：`sentences` 採**可選欄位**——可選欄位對舊檔零破壞（缺欄位 ≠ 無效），失效語意完全由 **analyzer_id 複合身分**（`"<mtl>|eos:<eos_model>"`）承擔，**不靠版本遞增**。**現行契約語**：T05（2026-08-13）已移除 schema_version 欄位（主上裁示「不要 json schema version」），sidecar 現行欄位 = `source_digest` + `analyzer_id`（+ segments/lexical_evidence），**無 schema_version**；「零破壞」精神由可選欄位延續。見 design.md §2.3/§3.1。
   - **v12 注意（2026-08-12，主上定案 A 後）** **[DONE — T05 前版本語，現行以下段為準]**：v12 曾言「`NLP_SCHEMA_VERSION` 維持 V1 **不遷移**」（confidence/provenance 留 **corrections.json**，sidecar = **只讀 raw baseline**，寫入者**僅 HanLP runner**；overlay = 消費端即時純函數**不落盤**——見 flow-diagrams.md v12、glossary-guidelines.md §6、meta design）。**現行契約語**：本任務新增 sentence-boundary 欄位採 **`sentences` 可選欄位**（§3.1），**不涉及版本遞增**——T05（2026-08-13）已移除 schema_version 欄位，無版本可 bump；失效語意由 **analyzer_id 複合身分**承擔，overlay 維持消費端即時純函數**不落盤**，避免與 v12「sidecar 只讀 raw，寫入者僅 HanLP runner，overlay 消費端純函數不落盤」契約衝突。

## Requirements [DEPRECATED by REDESIGN（2026-08-13）——v1 EOS 投影語，僅決策軌跡]

> **[v1 Requirements，僅決策軌跡]**。REDESIGN 後現行需求 = 上方 REDESIGN 定稿段
> 契約 1-7（核心 = nlp_digest 失效機制 + corrections 結構 B + NER dict_tags 通道）。
> 下方 v1 條目（EOS 模型載入、sentences 投影、消費端選用）僅剩「長段細分可選優化」
> （契約 7）價值，非首版核心。

（[DONE — 設計已閉合（design v1），語意以 design.md 為準]）

1. 提供 config 開關啟用 HanLP 句子分割（見 `nlp-config-params` 任務的 `token_eos`）。**[已落地 T02，2026-08-12]**
2. 加載 EOS 模型（**zh/ja 共用 `UD_CTB_EOS_MUL` 多語模型**，Gate 1 閉合，design §2.1），從 HanLP 輸出取得句子邊界。**[DONE]**
3. ~~源文切分優先使用語言學句界；模型不可用/失敗時 fallback 到現有 regex。~~ **[DEPRECATED by design v1 §2.2]**：實際語意 = **EOS 是 sidecar 投影，不是重切 Document segments**——句界寫入 `segments[].sentences` 可選欄位；EOS 不可用/失敗 → 不寫欄位、消費端走原路（fallback 由「欄位缺省」語意承擔）。重切會引爆全書重譯 + corrections 失效（design §2.2 因果，警示 §10）。
4. ~~翻譯網格以句子為最小單位（「stance」），而非字數塊。~~ **[DEPRECATED by design v1 §6.2]**：降級為「**提供句子級細分能力（句界投影），消費端選用**」——translator batch packing（`_pack_contiguous`）不改，句子級翻譯網格列後續。

## Open Questions（[全部 DONE — design v1 §2/§3 閉合，2026-08-13]）

- ~~ja 用哪個 EOS 模型？~~ **[閉合：design §2.1 Gate 1]** — ja 與 zh 共用 `UD_CTB_EOS_MUL` 多語模型（本地 `hanlp/pretrained/eos.py:6` 唯一 EOS 常量 + librarian 外部查證 UD 2.3 涵蓋日文；V2 spike 實測 ja 標點（。！？）全在 eos_chars，missing NONE）
- ~~句分割與現有 `max_chars_per_segment` 如何共存？~~ **[閉合：design §2.2 Gate 2]** — EOS 是投影不是重切；Document segments 維持 regex + 字數貪心完全不動，EOS 只在 sidecar 投影層記錄句子細分
- ~~是否影響 glossary 抽取 / review 對齊（句級 vs 段級）？~~ **[閉合：design §3.2]** — segments 結構不變 → occurrences 四元定位不變 → corrections 零影響；EOS 變更 → analyzer_id 變 → sidecar 重標註，refined 綁 source_digest（不變）→ refine 記錄仍匹配（正確語意）

## Acceptance Criteria [DEPRECATED by REDESIGN（2026-08-13）——v1 EOS 投影語，僅決策軌跡]

> **[v1 AC，僅決策軌跡]**。REDESIGN 後現行驗收 = implement.md「執行 Checklist
> （REDESIGN）」Step 1-7（config N → digest 計算 → skip 判定 → 寫入 → 測試 →
> 驗證 → spec）+ 上方契約 1-7。下方 v1 AC（sentences 投影、EOS fallback）僅
> 契約 7 可選優化殘餘。

（草案；#1/#3 語意已由 design v1 §2.2/§6.2 修正為投影語意——勿按字面重切 segments）

- [ ] config 啟用後，EOS 產生句子邊界投影寫入 sidecar `segments[].sentences`（**可選欄位**）。~~源文按 HanLP 句子邊界切分（非字數）~~ **[DEPRECATED by design v1 §2.2：投影不重切，Document segments 結構/字數切分不變]**
- [ ] 模型不可用/失敗時**不寫 `sentences` 欄位**、消費端走原路，行為不退化（等價「fallback 現有 regex」，由欄位缺省語意承擔）。
- [ ] ~~翻譯輸出網格粒度為句子級~~ **[DEPRECATED by design v1 §6.2：降級為「提供句子級細分能力，消費端選用」]**；對齊保證（等長/批內）不破壞。
- [ ] 新增離線/單元測試覆蓋句分割路徑 + fallback（mock 不跑真模型）。
- [ ] **v12/T05 相容**：`sentences` 可選欄位加入不破壞 sidecar 契約（只讀 raw、
      寫入者僅 HanLP runner）與 overlay 即時套用（消費端純函數不落盤）；**無版本
      遞增**——T05 已移除 schema_version 欄位，缺 sentences ≠ 無效，失效語意由
      analyzer_id 複合身分承擔（EOS 變更 → analyzer_id 變 → 重標註）

## 依賴

- 父任務：`08-11-prepare-nlp-loop`（meta；可延後，不阻塞命令層首版）。
- **必等**：`nlp-config-params`（T02）先提供 `token_eos` 開關 + EOS 模型名選擇與白名單校驗
  （**已落地 2026-08-12**；T02 只做選擇/校驗，**EOS 模型載入、句界切分、fallback 屬本 task**——
  所有權邊界見 T02 prd.md 高熵上下文 §EOS 所有權重疊裁決）。
- 契約上游：`r18-resume-nlp`（T01）sidecar 契約 [定]——句界作為第二投影寫入/擴展 sidecar，digest 驅動重建。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）

- **D6 — sentence boundary 作為 source analysis 的第二投影**：句界是同一源文分析的第二個投影，不是新狀態。本 task 擴展 sidecar record 的 sentence-boundary capability（~~加入時遞增 `NLP_SCHEMA_VERSION`~~ **[DONE — 被 v1 設計/T05 取代]**，現行採 `sentences` **可選欄位**、無版本遞增、schema_version 已移除）；消費與失效遵循 T01 digest 契約（源文變 → digest 變 → 重建；EOS 設定變 → `analyzer_id`/fingerprint 失效）；保持 `Document→Chapter→Segment` 對齊。
- 依賴：`r18-resume-nlp`（sidecar 契約 owner）先定型 record + digest——**已落地 [定]（2026-08-11）**，本 task 在契約之上擴展 sentence boundary 欄位（~~契約版本遞增 `NLP_SCHEMA_VERSION`，runstore.py:34~~ **[DEPRECATED，被 T05（2026-08-13）取代]**：schema_version 已移除，現行以 `sentences` **可選欄位**擴展，無版本遞增）。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

---

## Appendix A — DEPRECATED v9 對照（2026-08-12，meta 方向糾正 + v12 對齊後）

> Deprecated by v12（2026-08-12，主上定案 A 後）。保留決策軌跡，不刪。

- **v9 `--sentence` 格式**：`ch{N}-text{M}`（review_loop.py:751）。**v12 修正為
  `ch{N}:text{M}:seg{K}`**（SegmentRef.ref 同構，review_evidence.py:40-57；
  v9 格式為 Oracle 對抗性修正，見 T08 prd Background 定案 1A+1B）。本任務若
  EOS 完成後讓 `--sentence` 可選用語言學句界細分，仍沿用 SegmentRef 定位格式。
- **v9 「overlay 重建 sidecar」語意**：本任務早期版本曾以「overlay 重建」描述
  消費端套用。**v12 改為「overlay 消費端即時純函數不落盤」**——sidecar 只讀
  raw，寫入者僅 HanLP runner；不得把 overlay 誤讀為落盤重建 sidecar
  （違者 = v9 復辟，見 T03 research 意圖原典 §8 警示）。
- **v9 「V1 相容」AC 措辭**：早期 AC 寫「v9 相容」。v12 對齊後改為「v12 相容」
  （見 Acceptance Criteria），指 sidecar V1 契約不遷移 + overlay 即時套用語意，
  非 v9 載體。

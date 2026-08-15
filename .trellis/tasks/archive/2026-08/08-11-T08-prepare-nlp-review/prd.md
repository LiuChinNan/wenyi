# PRD — review-nlp 命令：範圍 refine POS/NER + confidence 覆蓋 + --show-low（CURRENT implementation: POS-only）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-13）— 雙層**：
> - **CURRENT implementation：POS-only**（cli.py:784 `kinds=["pos"]`，2026-08-13
>   審查收斂，防 NER fix 資料黑洞）。
> - **TARGET：POS + NER dict_tags（T08 交付後）**——現行 review-nlp **只審 POS**；
>   NER dict_tags 產出 pipeline（LLM response parser / prompt N-gram 選取 /
>   sidecar token 序 derivation / integration tests）**未落地**。
> - 歷史：v12 CURRENT（2026-08-12）已收斂為 POS-only；v9, v3 DEPRECATED（見下）。
> - v3（prepare-nlp-review：LLM 候選 → source-lexicon.tsv pending）已作廢
>   （v3 方向整條被 v9 取代），全文保留於 **Appendix A（DEPRECATED）**。
> - v9（review-nlp 以 correction ledger 雙檔 + overlay 覆寫 sidecar）已作廢
>   （**v12 主上定案 A + Oracle P0**），全文保留於 **Appendix B（DEPRECATED）**。
> - 現行（CURRENT implementation）為 **POS-only review-nlp 命令**：範圍
>   （chapter/sentence/paragraph）內 LLM refine POS → 套用規則**只寫
>   corrections.json**（不碰 sidecar、不碰 chapters）→ 印 diff；
>   `--confidence` 覆蓋門檻、`--show-low` 掃低 confidence。**overlay 是消費端
>   （translate）即時純函數，本命令不 overlay 寫回、不落盤**。NER 部分為
>   **TARGET**（T08 交付後），現行不處理 NER fix。
>
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （意圖原典 §8 v12 + §3.3 命令面）+ `flow-diagrams.md` 圖 4（review-nlp 內部，
> v12）+ `glossary-guidelines.md` §6（corrections 迴路）+ HANDOFF_0812_2351.md
> §2（Oracle 裁定表）與 §3（tre-1 修復記錄）。

---

## REDESIGN 影響（2026-08-13）

> 主上 2026-08-13 多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進
> translator + nlp_digest 失效重譯機制**」。本任務（review-nlp 命令）契約
> 同步更新。**SSOT = `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段**。
> 本段為現行契約；下方 v12 語（`kind ∈ {pos, ner}`、NER 走 corrections ner
> entry、NER from 必填 / msra span label）標 `[DEPRECATED by REDESIGN
> （2026-08-13）]`，保留軌跡不刪。

### 本任務對應契約（照抄 SSOT，HIGH-ENTROPY 不精減）

**契約 3：NER 修正通道 = HanLP dict_tags（全走）**
- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`；本地 source 實錘：
  `multi_task_learning.py:111` tasks dict、`tag_ner.py:110` dict_tags）。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
  value = 與 key 等長 BMESO tuple（官方 ner_stl.ipynb 實錘：
  `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，
  tagger.py:185-191）。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅
  HanLP runner，sidecar 契約不破）。
- NER 修正不需 overlay（dict_tags 已落 sidecar）。

**契約 4：POS 修正通道 = corrections（保持 v12）**
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3）。

**契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind**

**主上原話（一字不改，結構精簡的動機）**：

> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

[出處：master-quotes.md §5（HANDOFF_0813_1708 §1.7/§1.8）]

**因果拆解（勿精減為「移除 kind」結論）**：載體**少欄位、少檔案**（keep one
from / keep only digest，呼應「why so many json」keep source + final update
state in one json 精神）；top-level `pos` + `ner_dict_tags` 語意自明，**頂層
key 本身就是 hint**，`kind` 欄位因此多餘被移除（v12 單檔合一殘留）。POS 條目
保留 from（from-match 防錯位，Oracle #3，見契約 4）。

```json
{"revision": 7, "refined": {"3": {"revision": 7, "source_digest": "...", "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "專名（器官）"}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```

> **`refined[chapter].source_digest`（不可省略）**：refined 記錄綁 sidecar identity
> （Oracle P1-2——源文變更後 LLM refine 被跳過；kinds + source_digest 全匹配才視為
> 已 refined）。完整欄位見 flow-diagrams.md:112-129。

- **載體（on-disk JSON）**：`ner_dict_tags` 用 list-of-objects（`[{tokens, tags}]`），
  load 時轉 `dict[tuple[str,...], tuple[str,...]]` 供 HanLP 注入（T06 職責）。API 層
  tuple dict 表示（HanLP `dict_tags`）見契約 3——`{('前詞1','前詞2','秀一くん'):
  ('O','O','S-PERSON')}`；兩者互為表示，勿混淆。
- `pos` = POS 修正條目（overlay 消費）；`ner_dict_tags` = LLM 自動生成的 NER
  dict_tags（prepare-nlp 注入）；手動白名單另存（同 dict_tags 形狀）。
- **kind 欄位移除**（頂層 key 當 hint）。

### 本任務職責變化（REDESIGN）

- **review-nlp 修 NER → 產 `ner_dict_tags`（dict_tags 形式，非 corrections
  ner entry）**：NER 修正語意由「改既有 span 型別（corrections ner entry、
  from 必填、msra span label）」改為「**產 N-gram → BMESO dict_tags 映射**」
  ——等長 tuple（2 prefix + target / target + 2 suffix），無 kind、無 from，
  重跑 prepare-nlp 注入（T06）。
- **POS 維持 corrections**：`kind=pos` 語意 → 改為頂層 `pos` key（條目不帶
  kind，保留 from / occurrences / scope / confidence / comment）。
- **套用規則分流**：NER 修正寫 `ner_dict_tags`（映射，全注入無門檻）；POS
  修正寫 `pos` 條目（conf ≥ 門檻才套用、< 門檻留 key——原套用規則僅適用 POS）。
- **NLP 標注仍是主上續修入口**：`--show-low` 只掃 `pos`（confidence 語意）；
  NER 續修 = 編輯 `ner_dict_tags` + 重跑 prepare-nlp。

### 衝突舊語標記（v12 → REDESIGN）

- **[DEPRECATED by REDESIGN（2026-08-13）]** 「review-nlp 修 pos+ner（kinds
  兩者皆修、corrections 帶 `kind`）」→ POS 走 `pos` 頂層 key；NER 產
  `ner_dict_tags`（dict_tags 形式）。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「NER from 必填 / NER label
  space = msra span label（P1-1）、NER 只能改既有 span 型別」→ NER 改走
  `ner_dict_tags` 通道（無 kind/from、BMESO N-gram）；「改既有 span 型別」
  語意被「產 dict_tags 覆寫」取代。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「scope=global 升 T06 dict_tags
  投影」之 NER 部分 → `ner_dict_tags` 直接是投影來源（映射本身），不經
  corrections ner entry + confidence 門檻。

### NER LLM 輸出契約（REDESIGN 定稿，P1-5 凍結）`[TARGET，非現行 code]`

> **本段是 T08 NER 修正通道唯一 target contract（T08 交付目標，非現行可執行
> code）**。NER 修正 = 產可序列化、可注入的 HanLP N-gram → BMESO 映射
> （dict_tags），**不是** corrections ner entry（無 kind/from/occurrence/scope/
> confidence）。下方 v12 NER 語（`kind=ner`、NER `from` 必填、msra span label、
> 只能改既有 span 型別）均作廢，見上方衝突舊語標記。
>
> **落地缺口（未完成前 review-nlp 不收 NER fix）**：
> - **NER response parser**：`_ask_json` 的 `ner_dict_tags` 分支未實作（現行
>   `_refine_nlp_flow` 只收 POS fixes）；
> - **prompt N-gram 選取**：prompt 未指示 LLM 只給 target + 正確 tags、由 T08
>   依 sidecar 補 N-gram 前後文（見下「N-gram 上下文取法」）；
> - **sidecar token 序 derivation**：依 target 錨點從 sidecar `tok` 取
>   2 prefix/target 或 target/2 suffix 的邏輯未落地；
> - **integration tests**：NER dict_tags 產出 → T06 注入 → 重跑 prepare-nlp
>   落 sidecar 的端到端驗證未建立。
> 以上缺口補齊（T08 交付）前，`kinds=["pos"]` 維持，review-nlp **不收 NER fix**。

**LLM response 格式（與 POS 分流，勿混）**：

```json
{"ner_dict_tags":[{"target":"アヌス","tags":["O","O","S-PERSON"],"comment":"人名，漏標（可省略）"}]}
```

- **NER**：頂層 `ner_dict_tags` 陣列（`[{target, tags, comment?}]`）；**LLM 給的是
  target + tags，不是 tokens 陣列**——N-gram 前後文由 T08 依 sidecar 補齊（見
  「N-gram 上下文取法」）。`comment` 可省略、**不落盤**（ora-1 A-2 定案：prompt
  標可選、不強制驗證/傳遞；on-disk 只存 `{tokens, tags}`，見
  `derive_ner_dict_tag_entries`）。
- **POS 獨立**：`{"pos_fixes":[...]}`（維持 corrections `pos` 條目語意，帶
  occurrence/from/to/scope/confidence/comment）。兩通道同次 refine 各自回傳，
  由 T08 分流套用（NER → `ner_dict_tags`；POS → `pos` 條目）。
- `_ask_json` parse 失敗 → 回退預設值（Agent 契約，不中斷管線）。

**驗證分兩層（LLM payload 與 on-disk entry 形狀不同，勿混；任一違反 → 整批捨棄，回退空清單）**：

**① LLM payload 驗證（`validate_ner_dict_tag_items`）**——LLM 給 `{target, tags,
comment?}`，**此時無 tokens 可驗**（N-gram 尚未由 sidecar 補齊；target-slot
檢查不在此層）：
- `target` 非空字串（該段 tok 陣列中實際存在的 token，實體命中由 derive 驗）；
- `tags` 非空字串陣列；
- 每個 tag ∈ `O | [BMESI]-TYPE`（合法 BMESO/IOBES；TYPE 為實體型別，如
  `S-PERSON` / `B-PERSON` / `I-PERSON` / `E-PERSON`），至少一個 tag 非 `O`。

**② derive 後 on-disk entry 驗證（`derive_ner_dict_tag_entries`）**——sidecar
補齊 N-gram 後才可比對：
- `len(tokens) == len(tags)`（等長，與 key/value 等長 tuple 一致；LLM payload
  層不查等長，因 target 單 token vs tags 多元素本就不同長）；
- **非 O tag 必須落在 target token slot**（2026-08-15 ora-1 二輪 P1-a；slot 需
  依 derive 的 prefix/suffix 語境側才知，故在此層）：prefix 形（2 prefix +
  target）= 末位、suffix 形（target + 2 suffix）= 首位；該 slot tag `== "O"` →
  `RefineOutputError("ner_target_tag_missing")` 整批捨棄——LLM tags 錯位在頭/尾、
  target 本身標 O 時不得寫入 dict_tags（實錘：窗口 `["前","詞","目標"]` +
  `tags=["S-PERSON","O","O"]` 錯位在頭，實測產出錯位 entry）；
- 產出 `{tokens, tags}` on-disk 形狀（不帶 comment）。

**target slot 的原話與否決鏈（為何「任一 tag 非 O」不夠）**：

> **主上原話（master-quotes §6，一字不改）**：「I want NER's dict_tags with
> BMESO 標注集……dict_tags is N-gram to target NER. better **2 prefix + target
> NER** or **target NER + 2 suffix**」

[出處：master-quotes.md §6（HANDOFF_0812_2351 §5）——dict_tags 是「N-gram → target
NER」映射，**非 O tag 語義上必指 target**]

**否決鏈**：曾考慮「任一 tag 非 O 即接受」（validate 層 `ner_tags_all_o` 只查至少
一個非 O）——被否決：錯位 payload 會把實體標記寫到**非 target 的語境 token**上
（HanLP longest-prefix-matching 覆寫），全書誤標。**代價**：整批捨棄（Agent 契約：
呼叫方捕獲後只棄該批 NER、POS 不受影響），避免錯誤標注落入 dict_tags。
**測試**：`test_prefix_form_tag_on_wrong_slot_rejected` /
`test_suffix_form_tag_on_wrong_slot_rejected`（test_nlp_ner_dict_tags.py）。

**N-gram 上下文取法**：以 target 為錨，從 sidecar 該段 `tok` token 序取
`2 prefix + target`（target 前有 ≥2 token）或 `target + 2 suffix`（target
為段首 / 前文不足）。prefix/suffix 由 sidecar token 序（只讀 raw）供應，**不
由 LLM 自造**——LLM 只給 target + 正確 tags，T08 依 sidecar 補 N-gram 前後文。

**錨定消歧（2026-08-15 P1-2 落地；high-entropy，含主上決策脈絡）**：

**主上三點確認（2026-08-15 本 session，依 HANDOFF_0815_0041.md §2 轉錄；HANDOFF 為 session 轉錄檔，非逐字原話語料庫）**：

> 1. **命令名 `fix-nlp`**，人工修正命令，屬 T06 手動白名單通道
>    （`state/<book>/nlp/ner_dict_tags.manual.json`）的 CLI 入口。
> 2. **`--type` 用 IOBES**（`[BMESI]-TYPE` 含 I，如 `S-PERSON`）；或依 HanLP
>    white_dict 設計（主上：看 HanLP 實際設計再定）。
> 3. **LLM 自動通道（review-nlp）也應同機制**（全書共享語境擴散，非取首個）。

**第 2 點落地決策（為何採 IOBES、否決 white_dict）**：主上原話留「或依 HanLP
white_dict 設計（看實際設計再定）」——落地時查證 HanLP 實際設計後**採 IOBES**：
主上 §6 原話「I want NER's dict_tags with BMESO 標注集」（master-quotes §6，
HANDOFF_0812_2351 §5）+ 官方 ner_stl.ipynb 實錘 `{('名字','叫','金华'):
('O','O','S-PERSON')}`（S-PERSON = IOBES S 型）+ `Tagger.dict_tags` setter
接受 BMESO tuple（tagger.py:205-231）——IOBES/BMESO 等價（HanLP 內部稱 IOBES），
官方 demo 即此型。white_dict 為另一注入通道（dictionary 檔），主上要的 dict_tags
用 N-gram tuple → BMESO tuple，兩者語意不同——**採 IOBES 非 white_dict**
（實作 `[BMESI]` 含 I 相容 IOBES；S-2 曾標 `[BMES]` 為 prd 文字錯、實作 `[BMESI]`
正確，已收斂）。

**設計關鍵（主上原話脈絡）**：segment index 是**消歧錨**，不可省略——混淆詞案例
人名「未來」vs 語義「未來（將來）」：**無錨點 = 全書掃描全部出現都標 = 混淆詞必誤標**；
**有錨點 = 只標與錨共享相同 N-gram 語境的出現**。P1-2 再升一維：錨 = `segment_index +
token_index + term`——同段重複 token（實錘 ZH《那些年》ch4 seg3「杨辰」同段 2 次）
需 `--token-index` 精確定位；未指定 → 明確錯誤（Exit 2），**不靜默取首個**（避免
混淆詞全書誤標）。

**真書實錘（JA《美人課長》ch4，主上要求亂猜不參與決策）**：「美佳」全章 13 次、
13 種 N-gram 全 unique（助詞多樣：は/が/の/を/に…）；錨 seg1「美佳は服」→ 共享
「美佳は」→ **5 處標**（は服/は彼女/は幸せ/は病ん/は、）、**8 處不標**（が生理/の爪/
を眺め/に話しかけ…）→ **LCS 語境匹配正確消歧**；「クリトリス」2 次、「アヌス」2 次
語境各異。[出處：HANDOFF_0815_0041.md §2]

**LLM 通道（`derive_ner_dict_tag_entries`）同語意**：target 在批內（全部 tok 序）
出現 >1 次 → 拋 `RefineOutputError("ner_target_ambiguous")` 整批 NER 捨棄
（Agent 契約：呼叫方捕獲後只棄該批 NER，POS 不受影響）——LLM 未給 token 序號
無法消歧，**拒絕而非猜首個**（ora-1 SP-1 抓出：`_first_ngram_for_target` 取首個
已被主上推翻——LLM 給 target 無法表達段位，兩段同 token 時 N-gram 錨錯）。prompt
（`NER_REFINE_INSTRUCTION`）指示 LLM 勿對批內多次出現的 target 提建議；人工精確
消歧用 `fix-nlp --token-index`（同段多次未指定 → 明確錯誤）。共用掃描函式
`scan_shared_context_ngrams(sidecars, anchor_segment, term, *,
anchor_token_index=None)`：提供 → 只用該位置（越界/不符 → 拋錯）；未提供且
單次 → 用該次；未提供且多次 → 拋錯。**門檻不可降到 1-token**（共享「美佳は」5
處若門檻 1 → 「美佳が/の/を/に」全誤標；門檻要共享 N-gram 全長等長才安全）。
契約細節見 `.trellis/spec/backend/flow-diagrams.md` 契約 3「fix-nlp 命令 +
錨定消歧契約」。

**manual 白名單 JSON 收斂（2026-08-15 ora-1 二輪 P1-b）**：手動檔
（`ner_dict_tags.manual.json`）read/write 收斂至 ledger：
`load_manual_ner_dict_tags(path) -> list[dict]`（缺檔 → `[]`；逐條
`_validate_ner_tag_item` 驗證）+ `write_manual_ner_dict_tags(path, entries)`
（寫入前逐條驗證 + `write_json_atomic`）。CLI `_fix_nlp_impl` 在 `store.lock()`
內呼叫此兩函式。

**因果鏈（原 CLI 缺陷 → 收斂）**：原 `_fix_nlp_impl` 只驗證 manual 檔頂層是 list
（cli.py:954），`existing = loaded` 原樣保留——`[{}]` 等畸形 item 通過頂層檢查後
被**原子寫回**（by_key 的 `isinstance(item, dict) and isinstance(item.get("tokens"),
list)` 過濾只影響衝突查詢、不影響寫回），`fix-nlp` 回報成功；直到 T06 注入端
`_validate_ner_tag_item`（ledger.py）才炸 `invalid_ner_dict_tags:tokens`——錯誤延遲、
命令卻已說成功。

**否決的替代方案**：① 靜默過濾畸形 item → 否決（沿用 legacy migration 的「資料
不靜默丟失」政策 [INFERRED]——出處：P0-2 共享表 flow-diagrams.md:145-180「禁止
『或捨棄』」為審查定案 + 主上反空想裁示脈絡，非 master-quotes 中某句 verbatim
原話；資料不得無聲丟棄）；② 保留到注入端再炸 → 否決（延遲失敗 + fix-nlp 假成功，
主上續修入口須當下可知）。採 **fail-fast 當下驗證**：畸形檔在 fix-nlp 當下
ValueError 中文訊息 + Exit(1)（不再成功回報）。**測試**：`test_fix_nlp_malformed_manual_rejected`
（test_cli.py）+ `TestManualNerDictTags`（test_corrections.py，含 ora-1 `[{}]`
案例 `test_load_empty_object_item_raises`）。
[出處：ora-1 二輪高階審查發現（2026-08-15），**非主上裁示**——agent 發現不得偽裝
成主上原話；修補已由 tre-1 落地並測試鎖定]

**重複 token-key 衝突規則**：同 `tuple(tokens)` 不同 `tags` → **保留既有**、
回傳 conflict（不覆寫，不靜默併入）；同 tokens 同 tags → 冪等視為無變更。
衝突處理沿 T05 `upsert_ner_dict_tag`（identity = `tuple(tokens)`）語意
（T05 prd.md:170-183）。

**移除 NER 的 occurrence/from/confidence/scope**：NER dict_tags 全注入無門檻
（映射本身），不帶 confidence、不走 `--show-low`；`--show-low` **只讀 POS**
（confidence 語意僅存於 POS 條目）。NER 續修 = 編輯 `ner_dict_tags` + 重跑
prepare-nlp（T06 注入）。

**T08 不得沿用 `PosNerRefiner._validate_fixes()` 的 NER 分支**：refine.py
`_validate_fixes`（refine.py:190-252）只處理舊 `kind=ner` 形狀（target/from/to/
occurrences，MSRA span），**不得作為 NER dict_tags 的驗證/parse 基底**；NER
驗證走本段最小規則，獨立實作。

---

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是
> 小段落的分隔，可以視為以後重新排版的 `<br/>`。」（主上原話，一字不改）
>
> NLP 產物是**全書重排資產**：tok/pos/ner（L5）在重排時作語義輔助。契約 SSOT：
> `.trellis/spec/backend/layout-clues-reflow.md`（排版線索分層 L0-L5）。

**對本 task 的意義**：LLM 修正/回寫 POS/NER 的評審迴路。主上 6 步規格第 5 步 + 定案
1A+1B（by stance = sentence + paragraph 都要）原話全文（master-quotes §10，一字不改）：

> 「Use `review-nlp` command to review/refine POS /NER by chapter or by stance with
> arg to override confidence level upper.」
> 「by stance = by sentence + by paragraph 都要」

[出處：master-quotes.md §10（T04 prd 主上原話段 / meta prd 定案，144-151 行）]

**by stance 連接**：`--sentence S`（segment 級，`ch{N}:text{M}:seg{K}`）+ `--paragraph
P`（章內連續塊）——**sentence 與 paragraph 都要**，見下方 Requirements 範圍解析。

——這是 data-cleaning loop（prepare → review
→ set → 再 review）的關鍵環節，也是 L5 標注品質保證（LLM auto-fix 80 分）。修正走
corrections.json，**不得寫 sidecar**（sidecar = 只讀 raw baseline，寫入者僅 HanLP
runner）。決策方法論：主上原話「空想的 error 沒資格參與決策」——所有修正建議需先有
實測/真實語料案例，缺出處的錯誤論述不參與決策。

## Goal（v12）`[DEPRECATED by REDESIGN（2026-08-13）]`

> **本段與下方 Requirements / Acceptance Criteria（v12）為舊契約**，因仍要求
> `kinds=["pos","ner"]`、NER `from`、`kind` entries 而作廢；現行契約見上方
> **REDESIGN 影響（2026-08-13）**段（含「NER LLM 輸出契約」）。保留軌跡不刪。
> v12 中**未作廢的基底**（sidecar 只讀、POS overlay、`--show-low` COMMENT
> 機制、範圍解析、`--confidence` 覆蓋、P1-5 嚴格校驗）沿用，見 REDESIGN 段
> 「不衝突的 v12 基底」（meta design.md:165-168）。

提供 `trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`：
範圍（可組合，缺省 = 全書）內 LLM refine 源文 **POS + NER** 標注（主上規格
第 5 步：review/refine POS/NER by chapter or by stance with arg to override
confidence level upper）→ apply_fixes（同 prepare-nlp 套用規則）→ **只寫
corrections.json** → 印 diff（from → to + confidence + comment + occurrence）。
**不審譯文（C4）**、無翻譯 gate、無 shadow overlay（不產 changes/patch）。
**不 overlay 寫回 sidecar**（sidecar 只讀 raw；overlay 由 translate 消費端
即時純函數套用，非本命令職責）。

## 主上原話（v12 決策依據，勿再犯）

> **主上 6 步規格第 5 步**（意圖原典 §0.3，一字不改）：「Use `review-nlp`
> command to review/refine POS /NER by chapter or by stance with arg to
> override confidence level upper.」

[出處：master-quotes.md §10（T04 prd 主上原話段，原語 corpus）]

> **主上定案 A 的根因**（意圖原典 §8.1）：「HanLP 跑一次很貴（模型推斷）=>
> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他很快，還比較好。fuck you」
> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。
> 以 nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過
> 才 80 分，我還能續修才重要，才 100 分。」
> 「Why must splited to so many json? Keep source, final update state in
> one json?」
> 「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」
> 「我高估了機器的品質」

[出處：前兩條 master-quotes.md §1（HANDOFF_0812_1738 §1.1-1.2, §1.7）——逐字全文
含錯拼「fuck you」；後三條 master-quotes.md §11/§1]

**推導（非原話，價值排序）**：**NLP(60) < LLM auto-fix(80) < 主上續修(100)**。
HanLP 快、便宜、本地、可隨時重跑——**raw 不是資產，貴的是 LLM（cloud）**。
**設計核心 = 讓主上續修順暢**：`--show-low` 列低信心 corrections 項 → 主上手
改 corrections.json（同 glossary conflicts → `glossary resolve` 人工裁決介面，
意圖原典 §8.1 第 4 句）。

## Background（證據）

- **主上 6 步規格第 5 步**（意圖原典 §0.3）：`review-nlp` 修 POS/NER by
  chapter or by stance with arg to override confidence level upper。
- **定案 1A+1B（by stance = sentence + paragraph 都要）**（意圖原典 §0.4，
  meta prd 定案）：

  > 「Use `review-nlp` command to review/refine POS /NER by chapter or by
  > stance with arg to override confidence level upper.」
  > 「by stance = by sentence + by paragraph 都要」

  [出處：master-quotes.md §10（T04 prd 主上原話段 / meta prd 定案）]

  - `--sentence S`：segment 級，segment_ref **`ch{N}:text{M}:seg{K}`**（沿
    review_evidence.py:40-57 SegmentRef.ref；現有標注即有，**不綁 EOS**；
    v9 曾寫 `ch{N}-text{M}`，v12 修正為 SegmentRef 同構格式——見 Oracle 對抗
    性 §2 row 2）
  - `--paragraph P`：章內 text_segments 連續塊（沿 _pack_contiguous
    L2929 包裝；CLI 顯示段落序）
  - 可與 `--chapter` 組合
- **Oracle 審查**（意圖原典 §2；v9 落地，v12 沿用不推翻）：③ fix 必帶
  occurrence + from-match 驗證（**v12 occurrence 雙 key**：chapter/text_index/
  segment_index/token，與 SegmentRef 同構）；④ **review-nlp 修 pos+ner**
  （prepare-nlp 只修 pos）；⑤ revision 消 LLM 重跑隨機；⑥ 真 HanLP + 真
  provider smoke。
- **定案 3（low-confidence 出口）**（意圖原典 §0.4）：主上原提「maybe
  confidence is nlp/ch*.json's key. with `review-nlp --show-low`」——Oracle
  修正為 confidence 帶 key 留 **corrections.json**（sidecar V1 不遷移），
  `--show-low` 掃 corrections。**精神不變：低 confidence 可查、可轉人工**（C6：
  COMMENT 機制，同 glossary conflicts → resolve）。
- **套用規則**（同 prepare-nlp，意圖原典 §3.3 + flow-diagrams 圖 2）：conf ≥
  門檻（config `confidence_upper` 或 `--confidence` 覆蓋）→ 寫 corrections
  （upsert，revision+1）；< 門檻 → 留 corrections 帶 key 不套用；scope=global
  升 T06 dict_tags 投影；scope=local 僅列舉 occurrence。
- **LLM 輸出契約**：同 prepare-nlp 的 fixes[]（JSON schema，entries 帶
  `kind ∈ {pos, ner}`）；`_ask_json` parse 失敗回退預設值（Agent 契約，不中斷
  管線）。

## 對抗性論證（Oracle 裁定 → v12 處理，勿再重開）

| # | Oracle finding / 主上質疑 | 裁定 | v12 處理 |
|---|---|---|---|
| P1-1 | NER schema 混合（prompt 強制 BIO token tag、sidecar 是 msra span label）+ from:null 假支援 | **接受（HANDOFF §2）** | prompt 改 span label space（PERSON/ORGANIZATION 等，禁 B-ORG/I-ORG）；**ner from 必填**、from:null 由 RefineOutputError 拒絕；NER 只能改既有 span 型別，不新增/刪除 span |
| P1-2 | `refined[chapter]` 未綁 sidecar identity；源文變更後 LLM refine 被跳過 | **接受（最小版）** | `refined[chapter]` 加 `source_digest`；`is_refined` **kinds + source_digest 全匹配**；缺 digest 舊 record 視為未 refined |
| P1-3 | `--force` 名實不符（只繞 cloud gate，不重跑 refine） | **接受（主上 A 案）** | cli.py:712 `skip_refined=not force`（review-nlp / prepare-nlp `--force` 強制重跑 refine） |
| P1-5 | `load_corrections` 無嚴格載入驗證（手改可延遲崩潰） | **接受** | ledger.py:86-97 一次驗 schema_version/revision/refined/entries 型別；`ValueError("invalid_corrections:<reason>")`；**不做 setdefault 寬容補值**（corrections 是主上人工續修入口） |
| P2-9 | LLM/人工內容直接送 Rich markup（終端偽造）+ 未限長 | **接受（P2，順手）** | review-nlp diff（cli.py:798）與 `_print_low_confidence`（cli.py:652）用 **`Text()` 物件**（Rich markup 防偽造 + 限長） |
| P2-7 / P2-8 | CLI 擁有 NLP workflow / 衝突回報原始 entry | **拒絕（太 edge，HANDOFF §2）** | 不擋 commit；P2-7 屬機械重構，排獨立清理任務 |
| 主上「why so many json」 | pos.json/ner.json 雙檔 SSOT | **主上定案 A ②** | **corrections.json 單檔合一**（POS+NER 靠 `kind` 區分） |
| Oracle P0（v10 裁 NO-GO） | overlay 覆寫唯一 raw baseline → 無法確定性重建 + from-match 失效 | **主上定案 A ①③** | sidecar = 只讀 raw（HanLP runner 唯一寫入者）；overlay = 消費端即時純函數不落盤 |

## 契約細節（v12，不可違背）

- **修正載體 = corrections.json 單檔**（`state/<book>/nlp/corrections.json`，
  POS+NER 靠 `kind ∈ {pos, ner}` 區分；取代 v9 pos.json/ner.json 雙檔）：
  `{schema_version:1, revision:N, refined:{chapter:{kinds, revision,
  source_digest, updated_at}}, entries:[{kind, target, from, to, occurrences
  [{chapter, text_index, segment_index, token}], scope(global|local),
  confidence, comment, source, updated_at}]}`。完整契約見 flow-diagrams 圖 2。
- **sidecar = 只讀 raw baseline**（`state/<book>/nlp/ch{N}.nlp.json`，V1，
  [定]）：寫入者**僅 HanLP runner**；`apply_fixes` / overlay / review-nlp
  **不得寫**。confidence/provenance 永不寫 sidecar（Oracle #1，V1 不遷移）。
- **overlay = 消費端即時純函數** `apply_pos_ner_overlay(sidecar, corrections,
  threshold=config.nlp.confidence_upper)`（T03 已落地，含 threshold kwarg）；
  **本命令不 overlay 寫回**。
- **冪等兩層**：HanLP digest 未變 → 跳過重標註；**refine 層以 corrections
  `refined[chapter]`（kinds + source_digest 全匹配）判斷**（P1-2）；源文變更 →
  digest 變 → 重跑；缺 digest 舊 record → 重跑；`--force` 強制重跑 refine。
- **NER from 必填（P1-1）**：NER 修正只能改**既有 span 的型別**；from:null 由
  `RefineOutputError` 拒絕。NER label space = sidecar 現有 **msra span 標籤**
  （PERSON/LOCATION/ORGANIZATION/DATE/TIME/GPE），**禁 BIO token tag**
  （B-ORG/I-ORG 不得使用）。
- **occurrence 雙 key**：text_index（text_segments 過濾後序）+ segment_index
  （chapter JSON 原始 index），與 SegmentRef.ref `ch{N}:text{M}:seg{K}` 同構；
  from-match 驗證（現標注 == from 才套用，防錯位，Oracle #3）。
- **P2-9 diff 輸出**：用 `Text()` 物件（cli.py:798，Rich markup 防偽造 + 限長）。

## Requirements（v12）`[DEPRECATED by REDESIGN（2026-08-13）]`

> **作廢**（見 Goal 段說明）：本段仍要求 `kinds=["pos","ner"]`、NER `from`
> 必填、`kind` entries——與 REDESIGN「NER 全走 dict_tags / 頂層 pos+ner_dict_tags」
> 衝突。現行契約見 REDESIGN 影響段（含 NER LLM 輸出契約）。

1. CLI：`trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
2. **範圍解析**（可組合，缺省全書）：
   - `--chapter N` 單章
   - `--sentence S` 單句（segment_ref **`ch{N}:text{M}:seg{K}`**，沿
     review_evidence.py:40-57 SegmentRef.ref / :140 segment_ref）
   - `--paragraph P` 段落（章內 text_segments 連續塊，沿 _pack_contiguous
     L2929 包裝；CLI 顯示段落序）
3. **LLM refine**（**kinds=["pos"]**——現行實作 POS-only，2026-08-13 審查收斂；
   NER dict_tags pipeline 未落地前 review-nlp 不收 NER fix，防資料黑洞；T08 落地
   `ner_dict_tags` 產出後恢復 POS+NER）：
   範圍內 chapters + sidecar（只讀）→ fixes[]（entries 帶 kind，必帶
   occurrence/from/to/scope/confidence/comment；**ner from 必填**）
   `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER 修正改走 dict_tags
   （無 kind/from/occurrence）；`kind=ner` fixes 語僅屬舊 v12，現行實作只收 POS。
4. **套用規則**（同 prepare-nlp，flow-diagrams 圖 2）：conf ≥ 門檻寫
   corrections（T05 模組 upsert，revision+1；同 target+kind+occurrence 衝突 →
   高 confidence 勝，低者記 comment）；< 門檻留 corrections 帶 key 不套用；
   scope=global 升 T06 dict_tags 投影
5. **只寫 corrections.json**：review-nlp **不 overlay 寫回 sidecar、不碰
   sidecar、不碰 chapters**（overlay 是 translate 消費端即時純函數）
6. **印 diff**：from → to + confidence + comment + occurrence（主上可視化
   檢視修正；**用 `Text()` 物件**，P2-9）
7. **`--confidence X`**：覆蓋 config `confidence_upper` 門檻（主上規格 arg to
   override）
8. **`--show-low`**：掃 **corrections.json** 中 confidence < 門檻條目列出
   （不寫 sidecar，COMMENT 機制，C6；`Text()` 物件，P2-9）
9. **不審譯文**（C4）、無「全書翻譯完成」gate、無 shadow overlay（不產
   changes/patch）
10. 並行寫入安全：寫 corrections 用原子寫 + `.run.lock`（與 T06 共用）

## Acceptance Criteria（v12）`[DEPRECATED by REDESIGN（2026-08-13）]`

> **作廢**（見 Goal 段說明）：NER 部分（kinds 兩者皆修、ner from 必填）已由
> REDESIGN「NER 全走 dict_tags」取代；現行 AC 見 REDESIGN 影響段（含 NER LLM
> 輸出契約的驗證最小規則）。

- [ ] 範圍組合生效：`--chapter N` / `--sentence S`（segment_ref
      `ch{N}:text{M}:seg{K}`）/ `--paragraph P`（連續塊）單獨與組合皆只處理
      指定範圍
- [ ] 修 POS + NER（kinds 兩者皆修；ner from 必填，from:null 由
      RefineOutputError 拒絕）
- [ ] 套用規則正確：conf ≥ 門檻 → 寫 corrections；< 門檻 → 留 corrections 帶
      key 不套用（不 overlay 寫回 sidecar）
- [ ] `--confidence X` 覆蓋 config 門檻（門檻規則：`confidence ≥ threshold`
      才套用——提高 threshold → **更少**修正套用；降低 → 更多）
- [ ] `--show-low` 列出 corrections 中 confidence < 門檻條目（含
      target/from/to/confidence/comment/occurrence）
- [ ] diff 輸出格式正確（from → to + confidence + comment + occurrence；用
      `Text()` 物件，Rich markup 防偽造）
- [ ] **不寫 sidecar**（nlp/ch*.nlp.json 寫入者僅 HanLP runner；review-nlp
      只寫 corrections.json）；**不 overlay 落盤**；**不產翻譯 target**；
      **不寫 glossary.db**
- [ ] refined[chapter] 綁 source_digest：kinds + source_digest 全匹配才視為
      已 refined（P1-2）；`--force` 強制重跑 refine（P1-3）
- [ ] 無翻譯 gate：未翻譯完成的書也可 review-nlp
- [ ] `_ask_json` 失敗 → 回退預設值不中斷管線（fake LLM 測試）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章 → 單一 span POS/NER
      修正 → corrections → 捕獲 prompt → live 驗證
- [ ] 新增測試（fake LLM / 契約 parse 失敗 / 範圍解析 / ner from-match 負面
      測試）；全套件測試綠

## 依賴 / 關係（v12 + REDESIGN 對齊）

- **必等**：T05（corrections 資料層模組，load_corrections/upsert_entry/
  mark_refined/is_refined + `upsert_ner_dict_tag`）；T01（sidecar 契約，讀取
  nlp json 輸入格式，供應 N-gram prefix/suffix 上下文）
- 實務輸入：T06 產出（或現行 `prepare --nlp` 產出）的 sidecar + T03
  corrections.json
- **[REDESIGN] 被 T06 消費**：T08 產 `ner_dict_tags`（list-of-objects 形狀資料，
  契約 3）→ T06 合流手動白名單（`state/<book>/nlp/ner_dict_tags.manual.json`）
  後注入 MTL pipe 的 ner task（`pipe.tasks["ner/..."].dict_tags`），重跑
  prepare-nlp 落 sidecar；NER dict_tags 不經 overlay、無 NER overlay。
- **[REDESIGN] T05 寫入 API**：T08 寫 `ner_dict_tags` 用 T05
  `upsert_ner_dict_tag(tokens, tags)`（identity = `tuple(tokens)`；同 tokens
  不同 tags → 保留既有、回傳 conflict，見 REDESIGN「NER LLM 輸出契約」）。
- 與 T06 共用 corrections 資料層與 lock 協定
- 可延後：T04（EOS 句界，`--sentence` 用現有 segment_ref）

## 執行狀態（2026-08-13）

- **現行 POS-only 已落地**：cli.py:784 `_refine_nlp_flow(..., kinds=["pos"], ...)`
  ——review-nlp 實作只收 POS fixes；`--sentence`/`--paragraph`/`--confidence`/
  `--show-low` 範圍與 confidence 覆蓋已可用。NER 為 TARGET，現行不處理。
- **NER target 待 T08**：NER dict_tags 產出 pipeline（response parser / prompt
  N-gram 選取 / sidecar token 序 derivation / integration tests）未落地，見
  「NER LLM 輸出契約」段的落地缺口。
- **跨任務接縫**：
  - **T05 寫入 API 已就緒**：`upsert_ner_dict_tag(tokens, tags)`（ledger.py，
    identity = `tuple(tokens)`；同 tokens 不同 tags → 保留既有、回傳 conflict、
    revision 不變）——T08 寫 `ner_dict_tags` 直接調用，無需另建資料層。
  - **T06 注入端待落地**：`ner_dict_tags`（list-of-objects）→ 合流手動白名單 →
    注入 MTL pipe ner task `dict_tags` → 重跑 prepare-nlp 落 sidecar，此消費端
    尚未實作，T08 交付 NER 產出後需 T06 對接。

## 代價與風險

- **LLM 修正品質不穩** → 高 confidence 門檻保守（0.9）；低 confidence 留
  corrections 不套用，主上 `--show-low` 檢視；失敗回退不中斷。
- **同詞異義誤覆寫** → occurrence 雙 key 定位 + from-match 驗證；僅
  scope=global 才升 T06 dict_tags 投影。
- **corrections 手改延遲崩潰** → `load_corrections` 嚴格校驗（P1-5），手改
  錯誤立即 `ValueError`，不延遲到 overlay。

## 警示（給未來 AI）

- **不設計 overlay 覆寫 sidecar**：sidecar 只讀 raw，寫入者僅 HanLP runner；
  review-nlp 只寫 corrections.json；overlay 是消費端即時純函數不落盤。任何
  「overlay 覆寫 sidecar」都是 v9/v10 復辟。
- **不拆回 pos.json/ner.json 雙檔**：corrections.json 單檔合一，POS+NER 靠
  kind 區分（主上「why so many json」）。
- **`--sentence` 用 `ch{N}:text{M}:seg{K}`**（SegmentRef 同構），不是
  `ch{N}-text{M}`。
- **diff 用 `Text()` 物件**（cli.py:798，Rich markup 防偽造 + 限長）。
- **先讀 code 再問**：corrections 資料層在 ledger.py、overlay/refine 在
  refine.py；glossary conflicts/resolve loop 是人工裁決介面的參考範本。
- **主上續修（100 分）是核心**：`--show-low` 列低信心項 → 主上手改
  corrections.json。

### 警示（historical，NER v12 語）`[DEPRECATED by REDESIGN（2026-08-13）]`

> **以下 NER 專屬警示屬舊 v12 語（from 必填 / kind / MSRA span label），已被
> REDESIGN「NER 全走 dict_tags」取代。保留決策軌跡，不得以現行警示語氣解讀。**
> 現行 review-nlp 只審 POS（`kinds=["pos"]`，cli.py:784），以下不適用現行。

- **NER from:null 假支援** → from 必填 + RefineOutputError 拒絕（P1-1），
  不聲稱可修 false negative。`[DEPRECATED]`：NER dict_tags 無 from、無
  occurrence，此 v12 防護已不適用。
- **NER 不用 BIO token tag**：corrections 用 msra span label；dict_tags 注入
  才轉 BMESO（S-TYPE），兩層別混。`[DEPRECATED]`：現行/target 皆走 dict_tags
  BMESO 映射，無「corrections 存 msra span label」這一層。

---

## Appendix A（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢，本任務
> re-scope 為 v12 review-nlp 命令。**任何未來 AI session 讀到本附錄時必須
> 知道：這是歷史方向，不是現行設計。**

### v3 Goal

提供 `trans-novel prepare-nlp-review <book> [--chapter N]`：LLM（cheap tier）
逐章讀原文 + `nlp/ch{N}.nlp.json`（tok/pos/ner），判斷分詞/實體錯誤，產出
候選 `{source, type, reason}` 合併入 `source-lexicon.tsv` 標記 `pending`；
取證（reason/章節/fingerprint）另存可丟棄 `nlp/review-<ts>/`。**不寫回
nlp json、不產翻譯 target、不寫 glossary.db**（source-side only）。

### v3 Background（證據）

- 現行 review 有「全書翻譯完成」gate + shadow overlay（changes/patch）→
  本命令是**輕量版**：無 gate、無 overlay（meta design.md §2.2）。
- Q5 已決（A：候選直接進 set 檔）：review 候選直接寫入 source-lexicon.tsv
  標記 `pending`，`prepare-nlp-set` 只做過濾確認。
- Oracle P2：TSV 保持三欄 SSOT——reason 不進 TSV；取證是 review 元資料，
  存可丟棄 `nlp/review-<ts>/`。
- LLM 輸出契約：JSON schema `{candidates:[{source,type,reason}]}`；
  `_ask_json` parse 失敗回退預設值。
- 典型候選：被切散的詞（「クリトリ|ス」→ クリトリス）、人名（NER 漏抓）、
  敬稱附著、動詞/形容詞複合形。
- freeze 期間合併被拒（提示先解凍）——freeze 狀態由 T05 模組讀取。

### v3 Requirements

1. CLI：`trans-novel prepare-nlp-review <book> [--chapter N]`（預設全章）
2. 輸入：每章原文 + nlp json（T01 sidecar 契約）
3. LLM 職責（cheap tier，逐章）：判斷分詞/實體錯誤 → 候選
   `{source, type, reason}`；type ∈ noun|person|honorific|verb|adj
4. SSOT 寫入：候選合併入 source-lexicon.tsv 標 pending（T05 去重 by
   source+type；已 confirmed 跳過；已 pending 更新 reason 不重複）
5. 取證另存（可丟棄）：`nlp/review-<ts>/ch{N}.json`——reason 不進 TSV
6. 不寫回 nlp json（無 patch 層）；不產翻譯 target；不寫 glossary.db
7. freeze 狀態：凍結中 → 拒絕合併並提示先解凍
8. 並行寫入安全：多章候選合併 TSV 用原子寫 + lock（與 T07 共用協定）

### v3 Acceptance Criteria

- 逐章產出候選並合併入 TSV 標 pending；`--chapter N` 只處理指定章
- 去重：同 (source,type) 不重複插入；已 confirmed 的 source 跳過
- 不寫回 nlp json（內容/mtime 不變）；不產翻譯 target；不寫 glossary.db
- 取證檔含候選 + reason + 章節 + fingerprint；TSV 維持三欄
- 凍結中執行 → 明確拒絕 + 提示先解凍
- `_ask_json` 失敗 → 回退預設值不中斷（fake LLM 測試）
- 新增測試（含 fake LLM / 契約 parse 失敗路徑）；全套件測試綠

### v3 依賴 / Out of Scope

- 必等 T05（lexicon TSV 模組）；T01（sidecar 契約）；實務輸入 T06 產出；
  與 T07 共用 TSV 並行寫入（lock 協定）；可延後 T04
- Out of Scope：直接 patch nlp json（已定案不做）、產出翻譯 target / 寫
  glossary.db（全域禁止）、全書翻譯審校（現行 review 命令不改動）、EOS
  句界整合（→T04）

---

## Appendix B（DEPRECATED，2026-08-12）：v9 原 PRD 全文

> **Deprecated by v12（2026-08-12，主上定案 A + Oracle P0）**。保留決策軌跡，
> 不刪。v9 的 review-nlp 命令面（範圍/confidence/show-low/不審譯文）在 v12
> **沿用不推翻**；推翻的是產物契約（pos.json/ner.json 雙檔 + overlay 覆寫
> sidecar → corrections.json 單檔 + sidecar 只讀 + overlay 即時純函數）。
> **任何「拆回雙檔 / overlay 覆寫 sidecar」都是 v9 復辟，不得重引入。**

### v9 Goal

提供 `trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`：
範圍（可組合，缺省 = 全書）內 LLM refine 源文 **POS + NER** 標注（主上規格
第 5 步）→ apply_fixes（同 prepare-nlp 套用規則）→ overlay 重建 → 印 diff
（from → to + confidence + comment + occurrence）。**不審譯文（C4）**、無
翻譯 gate、無 shadow overlay。

### v9 Requirements（與 v12 的差異處標註）

1. CLI：`review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
2. 範圍解析：`--sentence S` 用 segment_ref `ch{N}-text{M}`（**v12 改為
   `ch{N}:text{M}:seg{K}`，SegmentRef 同構**）；`--paragraph P` 連續塊沿
   _pack_contiguous L2929
3. LLM refine：kinds=["pos","ner"]
4. 套用規則：conf ≥ 門檻寫 ledger（pos.json + ner.json）；< 門檻留 ledger
   帶 key；scope=global 升 dict_tags 投影
5. **overlay 重建：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`
   確定性重建 → 重譯全章生效**（**v12 推翻：overlay 不再落盤重建 sidecar；
   只寫 corrections.json，overlay 由 translate 消費端即時純函數套用**）
6. 印 diff：from → to + confidence + comment + occurrence
7. `--confidence X` 覆蓋 config 門檻
8. `--show-low` 掃 ledger 中 confidence < 門檻條目（**v12：掃 corrections.json**）
9. 不審譯文（C4）、無翻譯 gate、無 shadow overlay
10. 並行寫入安全：原子寫 + `.run.lock`

### v9 作廢對照（v3 → v9 → v12，防止誤讀）

| 面向 | v3 prepare-nlp-review（DEPRECATED） | v9 review-nlp（DEPRECATED） | v12 review-nlp（CURRENT） |
|---|---|---|---|
| 命令名 | prepare-nlp-review | review-nlp | review-nlp |
| LLM 角色 | 產候選（只讀，不寫）| 自動修正寫 ledger（pos/ner 雙檔）| 自動修正寫 **corrections.json**（單檔，kind 區分）|
| 輸出 | TSV pending + review-<ts>/ 取證 | ledger entries + **overlay 重建 sidecar** + diff | corrections entries + diff（**不 overlay 落盤**）|
| 範圍 | --chapter N | --chapter / --sentence / --paragraph 組合 | 同 v9（`--sentence` 改 SegmentRef 同構格式）|
| confidence | 無 | --confidence 覆蓋 + --show-low 掃描 | 同 v9（掃 corrections.json）|
| sidecar 寫入者 | 不寫 | HanLP runner baseline + **overlay 覆寫** | **僅 HanLP runner**（只讀 raw）|
| SSOT | source-lexicon.tsv | pos.json/ner.json | **corrections.json** |
| 人工介面 | prepare-nlp-set confirm | --show-low（COMMENT 機制）| --show-low（COMMENT 機制）+ 主上手改 corrections.json |

### v9 被推翻根因（Oracle P0 + 主上定案 A）

- **Oracle P0**：overlay 覆寫唯一 raw baseline → 無法由 ledger 確定性重建
  sidecar、from-match 失效。
- **主上定案 A**：sidecar = 只讀 raw（HanLP runner 唯一寫入者）；corrections
  .json 單檔合一（「why so many json」）；overlay = 消費端即時純函數不落盤。

# prepare-nlp 命令家族 — 流程圖與狀態機（backend spec）

> 供深入檢視設計。所有圖為 ASCII 流程圖/狀態機。
>
> **CURRENT override（2026-08-17，08-17-nlp-util-grep-context）**：本檔任何
> `token_eos`、EOS 句界模型、`eos:` analyzer_id 段、三態切句，及
> `nlp-util --pul/--pur/--pu` 的舊敘述，均 **DEPRECATED**，僅保留決策軌跡。
> 現行契約：非空 `segments[].sentences = [source]`；analyzer_id 僅 MTL /
> per-phase 加可選 `dict:`；`nlp-util` 用 `--grep`（原文子字串，可跨 tok
> 邊界，檢索空間 = join(sentences) == source）或可重複 `--pos`（case-
> insensitive OR）；`--skip-reviewed`（--grep 專用）：跳過 (chapter, segment)
> ∈ manual dict ner occurrences 的段（occurrence 級，reviewed SSOT =
> manual dict occurrences，fix-nlp 寫入即 reviewed，不寫回 nlp.json）。
>
> **版本狀態（2026-08-12）：v12 CURRENT / v9-v11 DEPRECATED**。v12 = v11 + 主上
> 定案 A：v10 實作被 Oracle 裁 NO-GO、主上推翻「ledger+overlay 覆寫 sidecar」
> 整組設計。v12 三處硬改：**sidecar = 只讀 raw** / **corrections.json 單檔合一
> （POS+NER 帶 kind）** / **overlay = 消費端（translate）即時純函數不落盤**。
> 完整軌跡見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（§8 v12）。
> v3/v9/v10 圖全部保留於 **Appendix A（DEPRECATED）**，不刪決策軌跡。
>
> **版本狀態（2026-08-13）更新：REDESIGN 定稿 CURRENT**（SSOT =
> `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段）。主上領悟：現有
> segment 已是 **stance 級翻譯單位**，不需重構 Document。REDESIGN 取代 v12
> 部分契約：**corrections 結構 B（`kind` → `pos`/`ner_dict_tags` 頂層 key）** /
> **NER 改走 HanLP `dict_tags` 通道（移出 corrections overlay）** / **新增
> `nlp_digest` 失效重譯機制**。完整 7 契約見下方「REDESIGN」段；與 REDESIGN
> 衝突的 v12 舊語標 `[DEPRECATED by REDESIGN（2026-08-13）]`，不刪軌跡。
>
> **契約狀態標記**：`[定]` = 已定型契約（r18-resume-nlp / nlp-config-params /
> T03 v12 落地）；`[設]` = 設計中（未落地，owner 見對應任務）。
>
> 證據錨點：runner.py:141-178（run_document）、runstore.py:304-340
> （nlp_chapter_is_valid）、review_loop.py:751（segment.ref）、orchestrator.py:2929
> （_pack_contiguous）、config.py:172-184（NlpConfig）、ledger.py
> （load_corrections/upsert_entry/mark_refined/is_refined）、refine.py
> （PosNerRefiner/apply_fixes/apply_pos_ner_overlay）。

---

# REDESIGN（CURRENT，2026-08-13 主上多輪裁示收斂）

> **本段為現行契約。** REDESIGN 取代 v12 部分契約語；與 REDESIGN 衝突的 v12
> 舊語在下方標 `[DEPRECATED by REDESIGN（2026-08-13）]`。不衝突的 v12 契約
> （sidecar 只讀 raw、寫入者僅 HanLP runner、POS overlay 消費端即時純函數、
> corrections.json 是修正 SSOT）**保持有效**。

**證據錨點**：`multi_task_learning.py:111`（MTL tasks dict）、`tag_ner.py:110`
（NER task dict_tags）、`tagger.py:185-191`（dict_tags decode
longest-prefix-matching 覆寫）、`tagger.py:205-231`（setter 正規化）、
`ner_stl.ipynb`（官方例 `{('名字','叫','金华'): ('O','O','S-PERSON')}`）、
`refine.py:493`（POS overlay 消費端純函數）、`orchestrator.py:1452`（現行 skip
判定）、`trans_novel/config.py`（digest 窗口 = 既有 `pipeline.rolling_context_segments`，
預設 6；**不新增 `nlp.retranslate_context_sentences`**，主上裁示 2026-08-13）、
`runstore.py:52-76`（content_digest review/polish 新鮮度，不受影響）。

## 契約 1：翻譯單位 = 現有 chapter segments（= stance）
- 不動 Document、不動 segmenter、不動 translator 對齊（等長數組）。

## 契約 2：per-stance 標注（T09 落地點）
- sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
- T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。
- **Why（標注是拿來喂 LLM 的，不是存檔）**——主上原話（一字不改，含錯拼）：
  「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
  一起餵給 LLM translator，以增進翻譯正確率」[出處：master-quotes.md §3，
  HANDOFF_0813_1708 §1.2]——標注的用途是增進翻譯正確率，任何「產出但 translator
  不消費」的設計都是沒用的（T09 落地點即為此）。

## 契約 3：NER 修正通道 = HanLP dict_tags（全走）[REDESIGN]
- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`）。證據：`multi_task_learning.py:111`
  tasks dict、`tag_ner.py:110` dict_tags。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
  value = 與 key 等長 BMESO tuple。官方 ner_stl.ipynb 實錘：
  `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`。
- **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，
  tagger.py:185-191；setter 正規化 tagger.py:205-231）。

> **方法論原話 verbatim（Why from / -2 / don't guess——本契約「無 kind、無 from、
> 不猜 key」的直接出處，SSOT = master-quotes §4，HANDOFF_0813_1708 §1.3/§1.6）**：
> 「Why from? I don't need `from`」
> 「Why `["O","O","O","O","S-PERSON","O","O","O","O","O","O","O","O"]`?
>    Maybe -2, target or target +2」
> 「FUCK, can you reference HanLP usage, don't guess and adding suck keys usless.
> `https://github.com/hankcs/HanLP/blob/doc-zh/plugins/hanlp_demo/hanlp_demo/zh/ner_stl.ipynb`
> It's only `ner.dict_tags = {('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`」
>
> **決策由原話推導**：主上要求「reference HanLP usage，don't guess」→ key/value
> 形狀以官方 ner_stl.ipynb 實錘為準（等長 N-gram tuple → BMESO tuple）；「Why
> from」→ dict_tags 純覆寫無 from-match（tagger.py:185-191 decode
> longest-prefix-matching）；「Maybe -2, target or target +2」→ 2 prefix + target
> 或 target + 2 suffix（前後文避免同詞異義誤覆寫）。
>
> **官方 API 實錘（tagger.py:185-191, 205-225）**：`Tagger.dict_tags` decode =
> longest-prefix-matching 覆寫（:185-191），setter 正規化 key（str 或 tuple）/
> value（str 或等長 tuple）（:205-225）。**勿猜**——key/value 若不等長或 key 非
> 連續相鄰 N-gram，注入靜默失效（trie 匹配，dictionary.py `TupleTrieDict.parse_longest`）。
- **失效觸發（主上裁示 A 案，2026-08-13）**：dict identity = hash(手動白名單 +
  corrections `ner_dict_tags` revision/內容)，由 T06 注入端計算，**併入
  `analyzer_id` 複合身分**（`"<mtl>|eos:<eos>|dict:<dict_identity>"`，空 dict →
  analyzer_id 與現況 byte 相同）——dict 變 → analyzer_id 變 → sidecar 重標註
  → NER 變 → nlp_digest 變 → 重譯窗口（契約 6 失效鏈起點）。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅
  HanLP runner，sidecar 契約不破）。
- NER 修正不需 overlay（dict_tags 已落 sidecar）。

### 契約 3b：NER 黑名單通道（dict_blacklist，2026-08-16，[定]）

白名單 dict_tags 的**對稱補洞**：指定 surface 絕對不被標為命名實體。HanLP 2.1.3
原生支援（`tag_ner.py:62` dict_blacklist 參數；decode 後 prune，`transformer_ner.py:93-100`）。

- **資料檔**：`state/<book>/ner_blacklist.csv`（run_dir 根，與 ner_candidates.csv
  同層）。欄位 **`surface,note` 兩欄必填**（note 值可空）；header 校驗——
  缺任一欄或多餘欄位 → `invalid_ner_blacklist:bad_header`（fail-fast）；空行/
  重複 surface 忽略；載入去重 + sort（canonical 穩定）；**檔案不存在 / 空檔 →
  空 set**（行為退化為現況，不報錯）。
- **簽名**（ledger 唯一 owner）：
  - `load_ner_blacklist(csv_path) -> set[str]`（ledger.py）
  - `ner_blacklist_identity(surfaces) -> str`（sorted surfaces sha256；空 → `""`）
  - `ner_blacklist_identity_suffix(surfaces) -> "|blk:{sha256}" | ""`（**blk: 段
    組裝唯一處**——orchestrator 與 runner 缺省 identity 時一律呼叫此 helper，
    禁止各自組裝，否則違反 single-owner）
- **注入**：runner `_inject_ner_blacklist(pipe)` 遍歷 `pipe.tasks` 匹配
  `ner`/`ner/...`，`task.dict_blacklist = set(...)`；無 ner task / 注入失敗 →
  `invalid_ner_blacklist:no_task:no_ner_task` / `:task_inject_failed`（fail-fast，
  同 dict_tags 風格）。**空 blacklist → 不注入**（byte 一致）。
- **identity 併入**：blacklist canonical 併入 dict_identity 的 `|blk:{sha256}` 段
  （orchestrator `_resolve_ner_dict_state` 回傳 5-tuple 含 blacklist set；四 consumer
  共用同一 identity → blacklist 變更自動使 sidecar 失效重跑）。**空 blacklist →
  不附加段，與現況 byte 相同**（既有 sidecar 不失效）。
- **HanLP 行為實錘（zh MTL，2026-08-16 實測）**：`ner/msra` task 有 dict_blacklist
  屬性；`delimiter_in_entity` 為空 → surface 為**連續字串直接比對**（"金华" ↔
  "金华"，無分隔符問題）；命中實體**完全移除**（非改 O），非命中 span 原樣輸出。
  ja MTL ner task 以 `hasattr` 檢查，無屬性 → fail-fast 錯誤碼區分（勿假設 ja 一定有）。
- **tok/fine 契約（2026-08-17 實測）**：MTL 模式 tok 一律讀 `tok/fine`
  （runner.py:774/778）——**zh/ja ner 都吃 tok/fine 的 tokenization**（ja 實錘：
  改 tok/fine 切分 → ner span/surface 跟著變；zh 實錘：ner/msra span 對齊 fine）。
  tok/fine 只影響 ner 的**邊界/形狀**，不影響**標籤判定**（誤標是 ner 模型判定）。
  **ja KYOTO tok 的 dict_force 不可靠**（官方 list 格式 `{'和服务': ['和','服务']}`
  在 ja 上輸出 None 崩潰；str 格式切分異常）→ tok 修正通道不可用於 ja，
  名字錯切類誤標走人工續修（主上裁示 C 案）。per-phase 架構 C 未啟用（config
  `models` 註解）；若啟用，tok 為單任務模型輸出（無 fine/coarse 選擇），
  `_KNOWN_TOK_MODELS` 含 COARSE 模型（`COARSE_ELECTRA_SMALL_ZH`）——配 tok 模型
  時選 fine 粒度（`UD_TOK_MMINILMV2L6` / `MSR_TOK_ELECTRA_BASE_CRF` /
  `SIGHAN2005_PKU_BERT_BASE_ZH`），避免 ner 吃到 coarse 粒度。
- > **Warning（cache 污染 gotcha）**：runner **直接建構（無 orchestrator 提供
  > dict_identity）且帶 blacklist** 時，cache key 若不含 blk 段會與 plain runner
  > 相同 → `_PIPE_CACHE` 污染（blacklist 失效）。缺省 identity 時 runner 必須
  > 自動以 `ner_blacklist_identity_suffix` 併入 blk 段（runner.py:343，與
  > orchestrator 格式一致）。回歸測試：test_nlp_digest.py cache-key 隔離用例。
- **CLI**：不新增命令。CSV 即維護介面（人工編輯 UTF-8）；誤標來源參考
  `ner_candidates.csv`（lexicon --side new 匯出）與 sidecar 目視。
- **測試**：tests/test_ner_blacklist.py（header/identity/suffix/注入 mock）、
  test_nlp_digest.py（identity 合流 + cache 隔離）。

> **出處索引（high-entropy，勿精減）**：NER 全走 dict_tags（無 kind/from）、
> corrections 結構 B、dict identity 併 analyzer_id，均為主上 2026-08-13 三點/
> 雙通道裁示——見 master-quotes.md §5/§6/§8（HANDOFF_0813_1708 §1.7/§1.8 +
> 0813_1808 §1 裁示 1）；BMESO N-gram 形式主上原話 §6（0812_2351 §5）。

### fix-nlp 命令 + 錨定消歧契約（2026-08-15 P1-2 落地，T08；high-entropy）

> **[DEPRECATED by A2（2026-08-16 主上四連裁示）]**：本段 CLI 語法
> （`--chapter/--stance/--term/--type/--token-index`）與「錨定消歧」語意已
> 被 A2 重造取代——現行契約見下方「JA NER 修正架構 A2」段（`--idx/--to/--tag/
> --list-new`）。本段保留為決策軌跡（不刪）：``scan_shared_context_ngrams``
> 的**錨定位規則**（anchor_token_index 越界/不匹配拋錯、同段多次拋
> ner_anchor_ambiguous）仍為 LLM 通道（``derive_ner_dict_tag_entries`` /
> review-nlp）使用，不隨 CLI 重造失效；「不要 LCS 降門檻到 1-token」「不要
> 取首個」陷阱仍有效（A2 以「以 surface 為錨 + occurrence 全書」取代之）。

**為什麼有這個命令（主上三點確認，2026-08-15 本 session，依 HANDOFF_0815_0041.md §2 轉錄；HANDOFF 為 session 轉錄檔，非逐字原話語料庫）**：

> 1. **命令名 `fix-nlp`**，人工修正命令，屬 T06 手動白名單通道
>    （`state/<book>/nlp_dict.manual.json`，Q7-B 單檔三通道——2026-08-15
>    Q7-B 定案前為 `ner_dict_tags.manual.json`，Q9 2026-08-16 主上裁示直接刪；
>    **2026-08-17 主上裁示：白名單遷移 `state/<book>/` 根目錄**（與
>    `ner_blacklist.csv` 同層；`nlp/` 為產物目錄，跑 prepare-nlp 前會被刪，
>    人工資產不得放產物目錄）
>    舊檔不併讀，見下「Q9 更新」）的 CLI 入口。
> 2. **`--type` 用 IOBES**（`[BMESI]-TYPE` 含 I，如 `S-PERSON`）；或依 HanLP
>    white_dict 設計（主上：看 HanLP 實際設計再定）。
> 3. **LLM 自動通道（review-nlp）也應同機制**（全書共享語境擴散，非取首個）。

[出處：HANDOFF_0815_0041.md §2 —— 2026-08-15 主上連三輪修正後定案]

**fix-nlp 精確語意（主上連三輪修正後定案）**：

```
fix-nlp <book> --chapter N --stance M --term 未來 --type S-PERSON [--token-index I]
1. 讀該段 sidecar，定位 term 出現
2. 從錨取 N-gram（2 prefix + target 或 target + 2 suffix）
3. 全書掃描：找「與錨共享相同 N-gram 語境」的所有出現（LCS 前綴/後綴匹配）
4. 全部寫入 nlp_dict.manual.json 的 ner 段
5. 重跑 prepare-nlp 注入
```

**設計關鍵：segment index 是消歧錨，不可省略（主上原話脈絡）**：混淆詞案例——
人名「未來」vs 語義「未來（將來）」。**無錨點 = 全書掃描全部出現都標 = 混淆詞必誤標**；
**有錨點 = 只標與錨共享相同 N-gram 語境的出現**。P1-2 再升一維：錨 = `segment_index +
token_index + term`——同段重複 token（實錘 ZH《那些年》ch4 seg3「杨辰」同段 2 次）需
`--token-index` 精確定位；未指定 → 明確錯誤（Exit 2），**不靜默取首個**。

**真書實錘（JA《美人課長》ch4，主上要求亂猜不參與決策；HANDOFF_0815_0041.md §2）**：
- 「美佳」全章 13 次，before/after N-gram **13 種全 unique**（助詞多樣：は/が/の/を/に…）
  → 固定 K-gram 擴散命中率 ≈ 0；
- 錨 seg1「美佳は服」→ 共享「美佳は」→ **5 處標**（は服/は彼女/は幸せ/は病ん/は、）、
  **8 處不標**（が生理/の爪/を眺め/に話しかけ…）→ **LCS 語境匹配正確消歧**；
- 「クリトリス」2 次（指で/舌で）、「アヌス」2 次（ので、/彼の）→ 語境各異；
- 主上原話：「`美佳は` => (NN, B, B)」是主上自認的**猜測例子**，不可當決策——純 IOBES 定案。

**關鍵陷阱（前 session 教訓，寫死在契約裡防再犯）**：
- **不要 LCS 降門檻到 1-token**：共享「美佳は」5 處若門檻 1 → 「美佳が/の/を/に」全誤標。
  門檻要共享 N-gram 全長（2 prefix 或 2 suffix 等長）才安全。
- **不要取首個**（現行 `_first_ngram_for_target` 策略已被主上推翻）：ora-1 SP-1 抓出錨定
  錯位——LLM 給 target 無法表達段位，兩段同 token 時 N-gram 錨錯。

**命令**：`fix-nlp <book> --chapter N --stance S --term T --type TAG [--token-index I]`
（手動白名單入口，寫 `state/<book>/nlp_dict.manual.json`；sidecar 只讀；
`-c` 被 root config 占用、`-s` 被 `--stance` 占用 → `--token-index` 無短選項）。
[出處：HANDOFF_0815_0441.md:21（CLI 短選項衝突）]

**`scan_shared_context_ngrams(sidecars, anchor_segment, term, *,
anchor_token_index=None)` 錨定位規則**（人工 + LLM 共用，refine.py）：
- `anchor_token_index` 提供 → **只用該位置**（越界 → `ner_anchor_index_out_of_range`；
  該位 token != term → `ner_anchor_index_mismatch`；均拋 `RefineOutputError`）；
- 未提供且錨段只出現一次 → 用該次；
- 未提供且同段多次 → 拋 `RefineOutputError("ner_anchor_ambiguous")`。

**LLM 通道（`derive_ner_dict_tag_entries`）同語意**：target 在批內（segments 全部
tok 序）出現 >1 次 → 拋 `RefineOutputError("ner_target_ambiguous")` 整批 NER 捨棄
（Agent 契約：呼叫方捕獲後只棄該批 NER，POS 不受影響）——LLM 未給 token 序號無法
消歧，拒絕而非猜首個。prompt（`NER_REFINE_INSTRUCTION`）指示 LLM 勿對批內多次
出現的 target 提建議（人工定位用 `fix-nlp --token-index`）。

**target tag slot 驗證（2026-08-15 ora-1 二輪 P1）**：`derive_ner_dict_tag_entries`
依語境側算 target slot——**prefix 形（2 prefix + target）= 末位、suffix 形
（target + 2 suffix）= 首位**——該 slot tag `== "O"` → 拋
`RefineOutputError("ner_target_tag_missing")` 整批捨棄。

**主上原話（master-quotes §6，一字不改）**：

> 「I want NER's dict_tags with BMESO 標注集……dict_tags is N-gram to target NER.
> better **2 prefix + target NER** or **target NER + 2 suffix**」

[出處：master-quotes.md §6（HANDOFF_0812_2351 §5）——dict_tags 是「N-gram → target
NER」映射，**非 O tag 語義上必指 target**；LLM 給 tags 錯位在頭/尾、或 target 本身
標 O → 與此語義矛盾，不得寫入]

**否決鏈**：曾考慮「任一 tag 非 O 即接受」（validate 層 `ner_tags_all_o` 只查至少
一個非 O）——被否決：錯位 payload 會把實體標記寫到**非 target 的語境 token**上
（HanLP longest-prefix-matching 覆寫），全書誤標。**實測**：窗口 `["前","詞","目標"]`
（prefix 形，target 在末位 index 2）+ `tags=["S-PERSON","O","O"]`（非 O 在頭位）
→ 舊邏輯產出錯位 entry（ora-1 二輪實測）。**代價**：整批捨棄（Agent 契約：呼叫方
捕獲後只棄該批 NER、POS 不受影響），避免錯誤標注落入 dict_tags。
**測試**：`test_prefix_form_tag_on_wrong_slot_rejected` /
`test_suffix_form_tag_on_wrong_slot_rejected`（test_nlp_ner_dict_tags.py）。

**manual 白名單 JSON 驗證收斂（2026-08-15 ora-1 二輪 P1）**：手動檔
read/write 收斂至 ledger：`load_manual_ner_dict_tags(path) -> list[dict]`
（缺檔 → `[]`；逐條 `_validate_ner_tag_item` 驗證）+
`write_manual_ner_dict_tags(path, entries)`（寫入前逐條驗證 +
`write_json_atomic`）。CLI `review_loop.fix_all` 在 `store.lock()` 內呼叫此兩函式。
> **DEPRECATED by Q7-B（2026-08-15）**：單檔三通道定案後，read/write 收斂為
> `load_manual_dicts` / `write_manual_dicts`（`nlp_dict.manual.json` 頂層
> ner/tok/pos 三 key，整檔 `_validate_manual_dicts_shape` 驗證）——舊
> `load_manual_ner_dict_tags` 僅 ner 通道（舊 `ner_dict_tags.manual.json` 形狀）
> 已被取代；Q9（2026-08-16 主上裁示）舊檔直接刪不併讀。

**因果鏈（原 CLI 缺陷 → 收斂）**：原 `_fix_nlp_impl`（DEPRECATED by 2026-09-03 `nlp fix` 重命名，舊 fix_nlp 已刪）只驗證 manual 檔頂層是 list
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
ValueError 中文訊息 + Exit(1)（不再成功回報）。**測試**：`test_skip_reviewed_malformed_manual_dict_exit1`
（test_cli.py）+ `TestManualNerDictTags`（test_corrections.py，含 ora-1 `[{}]`
案例 `test_load_empty_object_item_raises`）。
[出處：ora-1 二輪高階審查發現（2026-08-15），非主上裁示——agent 發現不得偽裝成
主上原話；修補已由 tre-1 落地並測試鎖定]

**已知限制（2026-08-16 主上裁示：不修，focus JA 翻譯）——manual NER entry 的
`label` 與 BMESO `tags` 未驗證（ora-1 審查 P1a）**：

- 證據 [KNOWN][HIGH]：`ledger.py:409-442` 對 `label` 只檢查非空、`tags` 只檢查
  字串與等長；`cli.py:1815-1818` 把 label 直接插入 `<{label}>…</{label}>`。
- 實測：`label="PERSON><INJECTED"` → `<PERSON><INJECTED>羽根田</PERSON><INJECTED>`；
  非法 `tags=["NOT_BMESO"]` 可通過 `_validate_manual_dicts_shape`。
- 結果 [KNOWN][HIGH]：手改 SSOT 可持久化畸形 markup，也可把非法 tag 送往 HanLP。
  現時 grep 未發現 `source_annotated` 被注入 prompt——**不宣稱已有 prompt injection**。
  **F2（2026-08-18）更新**：`source_annotated` 已由 F2 注入 analyzer/summarizer/
  translator prompt（見下方 F1/F2 段）——但注入的是**轉義後**的 ``<X-NER>`` 格式
  （attr 經 quoteattr、內文經 escape），且 INLINE 規則指示純中文輸出 +
  ``strip_inline_ner`` 強制剝離 = 泄漏安全網；「不宣稱已有 prompt injection」
  結論不變（畸形 label 仍屬人工手改 SSOT 的自我傷害）。
- **主上裁示（2026-08-16 本 session）**：**不修**——現行書種 JA 的自由 label
  （`PERSON:FEMALE` / `BODY`）本就要寬鬆 grammar；畸形 label 屬人工手改 SSOT
  的自我傷害，非自動通道風險。不宣稱「manual label/tags 已驗證」。
- **出處誠實標記**：本 session 主上裁示為對話記錄（summary 形式），**原話未收錄
  HANDOFF/master-quotes**（trellis mem 尚無法索引 OpenCode session log，provider
  adapter pending）——不得偽造 verbatim；裁示內容以本檔 + task 三檔轉述為準。
  主上本次「高熵寫作契約」原話（verbatim）見 master-quotes.md §15。
- 未來修法（若做）：NER tag grammar 只留一份 SSOT——BMESO tag 驗證移到
  `ledger` 共享公開函式、`refine.is_valid_ner_tag` 委託它（避免兩套 regex）、
  `_validate_manual_ner_item` 驗證每個 `tags` 與 `S-{label}`；測試：非法 label、
  非法 BMESO tag 都 fail-fast。

**書目路徑 containment（P2-1，cli.py）**：book 名拒絕 `""`/`.`/`..` 與路徑分隔符；
`os.path.realpath(os.path.join(state_dir, book_name))` 必須在
`os.path.realpath(state_dir)` 內（`commonpath` 比對），否則 ValueError → Exit 2。
實錘：`book=".."` 可逃出 `state_dir`（`/tmp/t08-state/..` resolve 到 `/private/tmp`）。
[出處：HANDOFF_0815_0441.md:15（ora-1 發現 + 實測）]

**動態值輸出防 Rich markup（P2-2）**：error / term / manual_path 等含 user 輸入的
動態值一律用 `Text()` 物件輸出（refine.py 同；cli.py:908-912,932-940,950-953,985-988），
不得裸字串插值。實錘：`[bold green]INJECTED[/]` 產生 span（HANDOFF_0815_0441.md:16）。

**公開 tag 驗證邊界（P2-3）**：`refine.is_valid_ner_tag(tag) -> bool`（封裝
`_BMESO_TAG_RE` + 非 O 檢查）；CLI 不得碰私有 `refine._BMESO_TAG_RE`。
`derive_ner_dict_tag_entries` 產出 on-disk `{tokens, tags}`，**不帶 comment**
（`upsert_ner_dict_tag` 只存 tokens/tags，ledger.py——comment 假欄位 ora-1 A-2
定案：prompt 標可選、不強制驗證/傳遞、不落盤）。`_first_ngram_for_target`
薄包裝已刪（grep 全 repo 零呼叫者，僅文件提及）。

### 架構 C 模型層（2026-08-15 主上裁示）：每 phase 不同模型 + 各自 dict 串接 [CURRENT]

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
> （主上 2026-08-15 另一指示，RD-7 落地時補充）：「You should call
> tok()/pos()/ner(), not pipeline」——單任務模型分開呼叫
> （tok(source) → pos(tokens) → ner(tokens)），不用 pipeline 整包。

**為什麼取代「單一 MTL 整包」前提（2026-08-15 模型可用性實錘，下載實測 +
hanlp docs 官方數字）**：

| 任務 | ja 單任務模型 | zh 單任務模型（docs 官方準確率） |
|---|---|---|
| tok | **UD_TOK_MMINILMV2L6** ✅（mMiniLMv2，130 語含 ja） | COARSE_ELECTRA_SMALL_ZH **F1 98.36%**（docs 標「much higher than MTL」）；MSR_TOK_ELECTRA_BASE_CRF F1 98.68%（MSR 語料）；SIGHAN2005_PKU_BERT_BASE_ZH **F1 94.86%（base 反而低）** |
| pos | ❌ **無**（C863/CTB5/CTB9/PKU 全 zh，PTB en） | CTB9_POS_ELECTRA_SMALL（docs 預設） |
| ner | ❌ **無**（CONLL03 en，MSRA 三款 zh） | MSRA_NER_ELECTRA_SMALL_ZH（docs 預設） |

**關鍵實錘（2026-08-15 下載實測，dict 修正通道可行性——主上「空想 error 不參與
決策」實證導向）**：

1. **單任務 tok 執行時 `dict_force` 有效** ✅：UD 模型
   `tok.dict_force = {"羽根田ゼミ": ["羽根田", "ゼミ"]}` → 錯切「羽根/田/ゼミ」
   強制重切為「羽根田/ゼミ」。對比 MTL 的 dict_force **推理無效**
   （tag_tok.py `transform_batch` no-op，實錘）——**tok 修正通道 = 單任務模型
   的 dict_force**（zh/en 用）；ja 走 runner 後處理（見下）。
2. **單任務 NER 吃已分詞 token 列表** ✅（ner_stl.ipynb + 官方 pipeline 範例
   `tok → pos(input_key='tok') → ner(input_key='tok')`）——pipeline 串接可行。
3. **京都 MTL 吃外部 token 列表 → 內部重切，喂入 tok 被忽略** ❌（實錘：
   pos/kyoto 22 個 vs UD tok 21 個；`pipe([tokens])` 輸出基於 MTL 自己重切的
   tok/fine）——**ja 無法「UD tok 修正後餵京都 pos/ner」**（對齊死結）。
4. **UD MTL 對 ja 品質劣於京都** ❌（實錘：羽根田女史錯切「羽根/田/女史」、
   ner 用 GPE/LOC 體系、羽根田あやめ ner 錯標）——ja pos/ner 仍須京都。
5. **docs 準確率：大 ≠ 準**（BERT base 94.86 < ELECTRA small 98.36）——zh 選
   ELECTRA small 系列，不選「最大」。

**被否決選項（實錘依據，勿復辟）**：

| 選項 | 否決原因 |
|---|---|
| ja 全單任務 pipeline | pos/ner 無官方 ja 模型（實錘清單） |
| ja tok=UD + pos/ner=京都（餵 token 列表） | MTL 內部重切，喂入 tok 被忽略 → 對齊死結（實錘） |
| ja 全 UD MTL 家族 | 品質實錘劣於京都（女史錯切、GPE/LOC、あやめ錯標） |
| zh 選「最大」模型 | BERT base F1 94.86 < ELECTRA small 98.36（docs 官方） |

**統一 config 設計（主上 via Langs 願景落地）**：

```yaml
nlp:
  models:
    ja:  { tok: null, pos: null, ner: null }   # null = MTL 整包 fallback（京都）
    zh:  { tok: COARSE_ELECTRA_SMALL_ZH, pos: CTB9_POS_ELECTRA_SMALL, ner: MSRA_NER_ELECTRA_SMALL_ZH }
    en:  { tok: UD_TOK_MMINILMV2L6, pos: PTB_POS_RNN_FASTTEXT_EN, ner: CONLL03_NER_BERT_BASE_CASED_EN }
```

**config `nlp.models` 兩形狀（`NlpConfig.models: dict[str, str | dict[str, str | None]]`）**：
- **legacy 字串值** = MTL 整包覆寫（現況語意 byte 相容）。
- **per-phase dict 值** = 架構 C 串接模式（`PhaseModels`：tok/pos/ner 各
  `str | None`，`extra="forbid"`——未知 phase key 拒絕）。**全 null dict =
  MTL 整包 fallback**（與 legacy 相同 analyzer_id，byte 相容）。
- `phase_models(lang) -> PhaseModels | None`：無 dict 值 → None（= MTL fallback 語意）。

**落地規則（實錘）**：
- tok 有單任務 → 用其 **`dict_force`**（執行時有效 ✅；對比 MTL 的 dict_force
  推理無效——tag_tok.py `transform_batch` no-op）。**ja MTL 的 tok 修正 =
  runner 後處理**（`_apply_tok_dict`：tok/fine 序列匹配錯切 N-gram 拼接 →
  重切，pos 同步取被替換段首 tag）——MTL 無法用 dict_force，故 ja tok 修正走
  runner 後處理。
- pos/ner 有單任務 → 吃**已分詞 token 列表**（ner_stl.ipynb 契約「命名实体识别
  任务的输入为已分词的句子」）+ **`dict_tags`**（執行時有效 ✅）。pipeline 串接：
  `tok(source) → pos(tokens) → ner(tokens)`（主上 2026-08-15 指示：單任務模型
  分開呼叫，不用 pipeline 整包）。
- **ja 全 null → 京都 MTL 整包** + dict_tags 注入（pos/ner 修正）——**唯一對齊
  方案**（三欄位同一 tok 序列）。實錘死結：京都 MTL 吃外部 token 列表 → 內部
  重切，喂入 tok 被忽略（pos/kyoto 22 個 vs UD tok 21 個）——**ja 無法「UD tok
  修正後餵京都 pos/ner」**。
- 模型選擇讀 `config.yaml nlp.models[source_lang]`；缺省 = 京都 MTL 整包
  （向後相容）。

**analyzer_id per-phase 格式**：`phase:<tok>|<pos>|<ner>[|eos:...][|dict:...]`
（缺省 phase 以 `-` 表示）；全 null dict → 維持 MTL 格式（與 legacy 相同）。
`analyzer_id_for` 與 `HanLPRunner.analyzer_id` 同構。白名單三檔
`_KNOWN_TOK_MODELS` / `_KNOWN_POS_MODELS` / `_KNOWN_NER_MODELS`；未知模型名 →
`ValueError`（含可用清單），fail-fast 不留無效 sidecar 身份。

**代價邊界（2026-08-15 主上接受）**：ja 的 tok 修正通道是 runner 後處理（自研），
非 HanLP dict_force；zh/en 可用原生 dict_force（更省）。ja 是現行唯一書種，
後處理規則從 NER 白名單自動推導（Q1-A 設計）。**本段為 2026-08-15 新增，與
REDESIGN 修正通道契約（契約 3/4/6）並存（模型層 vs 修正層），不衝突。**

### 三通道白名單單檔（2026-08-15 Q1-Q9 定案）：`nlp_dict.manual.json`

> **主上原話 verbatim（Q6/Q9，一字不改；Q1-Q5/Q7/Q8 為 2026-08-15 設計問答
> 收斂結論，非逐字原話——標記來源，不捏造）**：
>
> **Q6（glossary set，2026-08-16 增快捷 flag）**：
> 「Hey Hey, glossary --set term give it an gender aliases, like `--female` as
> `--gender 女` and other genders ?」
>
> **Q9（舊檔直接刪，2026-08-16 裁示定案）**：
> 「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我沒有要 併讀/遷移 呀? 我不是叫
> 你直接刪嗎?」
>
> [出處：master-quotes.md §13/§14（2026-08-16 本 session）]

- **單檔** `state/<book>/nlp_dict.manual.json`（**2026-08-17 主上裁示遷移：由
  `nlp/` 產物目錄移至書根目錄**，與 `ner_blacklist.csv` 同層），頂層三 key：

```json
{"ner": [{"tokens": [...], "tags": [...]}],
 "tok": [{"tokens": ["羽根","田","ゼミ"], "split": ["羽根田","ゼミ"]}],
 "pos": [{"tokens": [...], "tags": [...]}]}
```

- **tok 條目**：key = 錯切 N-gram、value = 期望切分（沿 UD dict_force 語意
  `{"羽根田ゼミ": ["羽根田","ゼミ"]}` 實錘——`{"".join(tokens): split}` 執行時
  有效）。**pos/ner 條目**：沿 dict_tags 語意（等長 tuple）。
- **注入端 `resolve_dict_state(corrections_path, nlp_dir)` 回 4-tuple**：
  `(ner_dict_tags, tok_dict, pos_dict_tags, dict_identity)`——ner = corrections
  `ner_dict_tags` + manual `ner`（manual 最高權威）；tok = manual `tok`；pos =
  manual `pos`；identity = 三通道 canonical sort 後 sha256（**全空 → `""`**，
  與現況 byte 相同）。tuple key 經 `_tupledict_to_jsonable` 轉 list 再
  json.dumps（JSON object key 不能是 tuple）。
- **Q9（2026-08-16 主上裁示定案：直接刪，不遷移不併讀）**：舊
  `ner_dict_tags.manual.json` **不讀**（殘留亦被忽略，僅 `nlp_dict.manual.json`
  生效）——主上原話 verbatim：「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我
  沒有要 併讀/遷移 呀? 我不是叫你直接刪嗎?」（master-quotes §14）；真書舊檔已刪
  （`state/那些年_属于我的校园女神_改写/nlp/ner_dict_tags.manual.json`，含
  「小熙/的/白领男 → S-PERSON」一筆隨刪除丟失）。
- **`fix-nlp` 三通道（Q1-A + Q4-B + Q5 A+B）**：`--ner`（沿用錨定語境擴散 →
  寫 `ner` 段 + **自動推導 tok/pos 段**）；`--tok X --split Y`（錯切 N-gram →
  期望切分，寫 `tok` 段）；`--pos X --tag T`（實體 token → 詞性，寫 `pos` 段）。
  三通道互斥（一次一條）；tok/pos 通道不需 sidecar 錨定；NER 通道需錨段。
- **manual JSON read/write 收斂 ledger（P1-b）**：`load_manual_dicts` /
  `write_manual_dicts`（寫入前整檔 `_validate_manual_dicts_shape` 驗證——
  未知 key / 畸形條目拒絕，`write_json_atomic` 原子寫）。

### glossary set 命令（2026-08-15 Q6 + 2026-08-16 主上快捷 flag 裁示）

> **主上原話 verbatim（2026-08-16，一字不改）**：「Hey Hey, glossary --set term
> give it an gender aliases, like `--female` as `--gender 女` and other genders ?」
> （master-quotes §13——glossary set 的 gender 快捷 flag 需求直接出處）

- **CLI**：`glossary set <input> <term> --field <f> --value <v>` 或 gender 快捷
  flag：`--female`（= `--field gender --value 女`）/ `--male`（= 男）/
  `--unknown`（= 未知）——三者互斥，且不可與 `--field/--value` 并存（Exit 2）；
  無快捷時 `--field + --value` 必填（缺 → Exit 2）。
- **store 層 `set_term_field(source, field, value) -> bool`**：**顯式覆寫**（與
  `upsert_term` 的 COALESCE 合併語意不同——直接 UPDATE，不合併、不記 conflict、
  不 COALESCE）；`field` 白名單 `target/reading/type/gender/note`（其他 →
  `ValueError("invalid_field")`）；gender 值域 `男/女/未知`（其他 →
  `ValueError("invalid_gender")`）；source 不存在 → 回 `False`（CLI Exit 1）。
  `BEGIN IMMEDIATE` + commit/rollback（store.py 既有事務慣例）。
- **失效語意**：glossary 不在 nlp_digest 內 → set 後**不自動觸發重譯**；CLI
  提示「请手动重跑受影响章节使修改生效」（主上接受手動，不得為此新增 digest
  掛鉤）。gender 下游注入翻譯 prompt（prompts.py:631-632）set 覆寫後生效。
- **完整契約**（scope/signature/error matrix/交易/測試）見
  `glossary-guidelines.md` §1.9。

### JA NER 修正架構 A2（2026-08-16 主上四連裁示定案）：fix-nlp 重造 + apply-nlp + reviewed A 案 [CURRENT]

> **版本狀態**：本段為 A2 現行契約（SSOT = `08-16-ja-ner-a2-apply-nlp/prd.md` +
> `design.md` + `HANDOFF_0816_1241.md`）。取代上方「fix-nlp 命令 + 錨定消歧契約」
> （2026-08-15 T08）的 CLI 語法與錨定消歧語意——舊段標
> `[DEPRECATED by A2（2026-08-16）]`，決策軌跡保留不刪。與 REDESIGN 契約 3
> （NER 全走 dict_tags 直通）相容；本段是**人工修正通道**（主上續修 100 分）
> 的現行落地，LLM 自動通道（review-nlp → ``derive_ner_dict_tag_entries``）
> 語意不變。

**為什麼重造（實錘導向，非推演）**：ja 無單任務 NER 模型（`hanlp.pretrained.ner`
僅 zh MSRA 3 款 + en CONLL03）＋ MTL tok dict_force 搞壞輸出（實錘「波多江」→
「江波多江」）＋ ``_apply_tok_dict``（runner.py:677-680）只改 tok/pos 不影響 NER
→ **tok/pos 不再作為 ja NER 修正通道**；NER 修正全走 HanLP ``dict_tags`` 直通
（REDESIGN 契約 3）。主上理想迴圈（prd Goal）：``prepare-nlp`` → ``fix-nlp``
term1/term2（--idx 定位 --to 期望實體 --tag label）→ ``prepare-nlp --apply``
（增量重標 + 套用 dict）→ ``lexicon --side new``（待辦檢視）→ ... → ``apply-nlp``
（REVIEWED NER → source_annotated）→ ``prepare`` → ``translate``。

**主上原話 verbatim（2026-08-16 本 session，一字不改；出處 = HANDOFF_0816_1241.md，
SSOT = 該檔 + task artifacts；HANDOFF 為 session 轉錄檔，非逐字原話語料庫）**：

> 「start task `08-16-ja-ner-a2-apply-nlp` ... Read handoff instruction from
> `HANDOFF_0816_*.md` to use 第一性原則、對抗性審查，以及 `geju`, `goudi`,
> `implement`, `code-review` skill ... to do plan review over PRD / DESIGN of this task」
>
> 「你這些都是猜測的錯誤。從我給的書找出實證來」
>
> 「你找的東西，跟我想要做到的東西有什麼相關。你要用思維鍊(COT)推理證明你無法
> 寫程式做到我想要的東西 或是某個流程會壞，再來跟我說」
>
> 「ok, help me desgin rederning rule for emitting: - 型態 3：('羽根','田先生……')
> → (B,E) → 產出 羽根田先生……/PERSON ❌ 把「先生……」（敬稱+省略號）包進實體。
> - 型態 4：('羽根','田先生、す') → (B,E) → 產出 羽根田先生、す/PERSON ❌ 把
> 「、す」... Make it clean <PERSON>羽根田</PERSON>先生 to annaotated stance
> without fixing NER tagging clear. Like add regex annotataion for token splitting
> to rendering?」
>
> 「Dont force on rendering source_annotated from NER tokens. Can we
> source_annotated from source? with string replace from splited NER TOKENS?
> Use COT to try can we cover this」
>
> 「Maybe we still can reference joined NER TOKEN length to hit str_replace start
> from bytes? Use COT to try can we cover this」
>
> 「A. 完整 free label / B. occurrence 記錄範圍 = 全書錯切出現 to make me review also」
>
> 「Notice that, one stance may have more than one NER; fix one NER will cause
> secord NER's place to swifted」
>
> 「OK, a」

**A2 七決策（D1-D7，主上四連裁示定案）**：

| # | 決策 | 定案 | 出處 |
|---|---|---|---|
| D1 | apply-nlp 渲染來源 | **source 直接 string replace**（非 TOK context replace、非 NER span 渲染）——source 字元序永遠正確（原書正文），錯切只在 MTL token 層，surface 天然是 source 子字串，型態 1-4 差異在 source 層全部抹平 | 「Can we source_annotated from source? with string replace from splited NER TOKENS?」 |
| D2 | 定位演算法 | **tokens-join length**：manual dict ``tokens`` N-gram 在 sidecar tok 匹配（occurrence 序號消歧）→ ``abs_off = sum(len(t) for t in tok[:start_tok]) + "".join(tokens).find(surface)`` → 驗證 ``src[abs_off:abs_off+len(surface)] == surface`` 才 replace | 「joined NER TOKEN length to hit str_replace start from bytes?」 |
| D3 | inline label | **完整 free label**：``<PERSON:FEMALE>羽根田</PERSON:FEMALE>``（非主 label）——**F1（2026-08-18）改為 ``<X-NER type="PERSON:FEMALE">羽根田</X-NER>``**（attr 可選；XML 轉義見 F1 段） | 裁示 A「完整 free label」 |
| D4 | occurrence 範圍 | **全書錯切出現**（非只錨點）——apply-nlp 全標、csv/list-new 全列供主上 review 校正 | 裁示 B「occurrence 記錄範圍 = 全書錯切出現 to make me review also」 |
| D5 | 重疊解析 + 組裝順序 | **重疊解析（2026-08-17 強化）：包含關係→長 surface 勝；交叉/等長重疊→報錯**；解析後 **abs_off 降序（由後往前 replace）** 組裝——同段多 NER 前面插入不偏移後續 offset（詳見 apply-nlp 段） | 「one stance may have more than one NER; fix one NER will cause secord NER's place to swifted」 |
| D6 | reviewed 判定 | **A 案**：nlp.json 形狀不改（raw MTL list），reviewed SSOT = manual dict occurrences，consumer 讀取時比對判定，**不寫回 nlp.json** | 「OK, a」 |
| D7 | csv 欄位 | ``chapter,segment,occurrence,surface,label,reviewed``（每行 = 一個錯切出現）——**F1（2026-08-18）加 ``extra`` 欄**（`chapter,segment,occurrence,surface,label,reviewed,extra`） | 裁示 B（review 校正用） |

**fix-nlp CLI 重造（--idx/--to/--tag）+ lexicon 待辦檢視**：

- **語法**：``fix-nlp <book> --idx <章>/<段>/<token>``（0 起）取代
  ``--chapter/--stance/--term/--token-index``——**三通道共用**（ja/zh/en）。
- **ner 通道**（ja/zh/en）：``--idx 3/5/7 --to <surface> --tag <label>``——
  ``--to`` = 期望實體 surface（**grep 錨**）→ 掃全書所有錯切型態（羽根/田、
  羽根/田先生……、……羽根田、羽根/田先生、す）→ **逐型態產 dict_tags key**
  （key = minimal covering token 窗口，**實際錯切 token 序列**）→ manual dict
  ner 段（``tokens/tags/surface/label/occurrences``）→ csv（reviewed=true）。
  ``--tag`` 自由 label（``PERSON:FEMALE`` / ``BODY`` 實錘可行；``_BMESO_TAG_RE``
  放寬 ``[A-Za-z0-9_:]+``）。
- **tok 通道**（zh/en；**ja 移除**，A2-4 + K2 分流）：``--idx 3/5/7 --tok <錯切NG>
  --split a,b``；**pos 通道**（zh/en；ja 移除）：``--idx 3/5/7 --pos <token>
  --tag <POS>``——ja 走此通道報「已移除」明確錯誤（Exit 2）。
- **移除 NER 自動推導 tok/pos 段**（舊 Q1-A：一手動修正三通道連動）——A2 定案
  tok/pos 不再作為 NER 修正通道，推導規則隨之移除（implement.md Step 2）。
- **``lexicon --side new``**（2026-08-17 取代 ``fix-nlp --list-new``）：列
  entities/nouns noreview 待辦（console + ``ner_candidates.csv``）。

**manual dict ner 條目 shape 擴充（主上裁示 A/B）**：

```json
{"tokens": ["羽根", "田"], "tags": ["B-PERSON:FEMALE", "E-PERSON:FEMALE"],
 "surface": "羽根田", "label": "PERSON:FEMALE",
 "extra": "全名為羽根田あやめ，敬稱先生",   // F1（2026-08-18）可選：語義補充，render-only
 "occurrences": [{"chapter": 4, "segment": 199, "occurrence": 1},
                 {"chapter": 4, "segment": 335, "occurrence": 1}]}
```

- ``tokens/tags``：dict_tags key（**實際錯切 token 序列**，等長 BMESO label；
  tags 經 ``bmeso_tags_for_surface`` 產出：單 token ``S-<label>``、雙 token
  ``B/E``、多 token ``B/M.../E``）——既有 shape 保留（``resolve_dict_state``
  注入仍只讀 tokens/tags）。
- ``surface``：期望實體字串（``--to`` 值）——apply-nlp source replace 的錨。
- ``label``：完整自由 label（``--tag`` 值，如 ``PERSON:FEMALE`` / ``BODY``）——
  apply-nlp inline 用完整值（裁示 A）。
- ``extra``（**F1，2026-08-18 新增，可選**）：``--extra`` 自由語義補充字串
  （如敬稱/性別/關係）；**未指定（None）不改既有條目、``--extra ""`` 明確
  清空、建立新條目且未指定時寫 ``""``**。它是 **render-only**——與
  ``surface_offset`` 同類：只進 apply-nlp 渲染（``extra="..."``），**不進
  HanLP dict_tags**（
  ``ner_dict_tags_for_hanlp`` / ``resolve_dict_state`` 忽略未知 key，零 code
  變更）；缺省 ``""`` 時渲染省略 ``extra`` 屬性。XML 屬性值經
  ``refine.escape_ner_attr``（``xml.sax.saxutils.quoteattr``，自動選單/雙引號
  避免值內引號衝突）轉義；實體內文經 ``escape_ner_text``（``&``/``<``/``>``）。
  渲染格式（2026-09-03 新 schema）：
  ``<X-NER type="{TYPE}[/{SUBTYPE}]" gender="{GENDER}" extra="{EXTRA}" alias-to="{ALIAS_TO}">
  {escape_ner_text(surface)}</X-NER>``——空屬性省略；``note``/``target`` 不進 X-NER。
  屬性值經 ``refine.escape_ner_attr`` 轉義；實體內文經 ``escape_ner_text``。
- ``occurrences``：**全書該 surface 的錯切出現清單**（主上裁示 B）——``--to``
  掃描收集（``collect_surface_variants``），非只錨點；``occurrence`` = 段內第
  k 次 **surface 出現**（1 起，全 surface 出現計序、非型態內計序——apply-nlp
  以段內 surface 序號消歧，與 fix-nlp 收集同一語意）。同 tokens 同 tags 重跑
  → unchanged 並合併新 occurrences（apply-nlp 全標）；同 tokens 不同 tags →
  conflict 保留既有（manual-over-generated）。

**partial 錨定（2026-08-16，task 08-16-fix-nlp-partial-token）**：

join(tok) != source 的錯切段（エピローグ標題缺結尾 ``】`` 實錘）也能錨定
與渲染。新增可選欄位：

```json
{"tokens": ["\u3000与", "野莉々", "子ルー"], "tags": ["B-PERSON:FEMALE", "M-PERSON:FEMALE", "E-PERSON:FEMALE"],
 "surface": "与野莉々子", "label": "PERSON:FEMALE",
 "occurrences": [{"chapter": 1, "segment": 7, "occurrence": 1}],
 "surface_offset": 1}
```

- ``surface_offset``（int ≥ 0，可選）：surface 在 ``"".join(tokens)`` 內的
  起始字元偏移（end = offset + len(surface) 推導，取代 v1 ``{begin,end}``）。
  驗證器唯一規則：``"".join(tokens)[off:off+len(surface)] == surface``；
  bool/負值/越界/切片不等 → ``invalid_manual_dicts:ner_surface_offset*``。
  舊 JSON 無 offset 正常載入（向後相容）。
- **有 surface_offset = render-only entry**：不進 HanLP dict_tags
  （``ner_dict_tags_for_hanlp`` / ``resolve_dict_state`` 過濾，oracle P0——
  dict_tags key 是完整錯切 token，注入後 HanLP 標整段非精確 surface）。
  apply-nlp 渲染直接對 source 找第 occurrence 次 surface（``source.find``
  序，不依賴 sidecar tokenization——retokenization 後窗口不匹配仍渲染）。
- **render-only 判準 = 段級 ``"".join(tok) != source``（``is_partial`` 旗標，
  非 surface_offset > 0）**：型態 3 ``……羽根田``（join==source 但 offset=2）
  is_partial=False → 維持 dict_tags 既有行為（D2）；offset=0 的真 partial
  （錯切段 surface 恰從窗口首 token 開頭）is_partial=True → 正確 render-only。
- **entry identity = ``(tuple(tokens), surface_offset)``**（無 offset 視 0）：
  collect 分組、CLI by_key、manual entry 共用。碰撞防護：既有無 offset 完整項
  遇 offset=0 partial 同鍵 → 升級補 surface_offset（否則 partial 進 dict_tags
  且渲染 join!=source 跳過）。
- ``segment_surface_spans`` 保真放寬：**座標保守契約**——surface 每個出現要求
  ``source[:surface_end] == "".join(tok)[:surface_end]``（surface 結尾前
  source/join 逐字元相等）才接受；前方缺字/插字/替換 → 跳過該出現（不靜默
  錯標）。span 帶 ``surface_offset``（窗口 join find 語義）。

**partial 錨定 code-spec（7 段式，2026-08-16）**：

1. **Scope / Trigger**：fix-nlp ``--to`` 掃描遇 join(tok) != source 錯切段
   （エピローグ標題缺結尾 ``】``）原全書錨定失敗；需 partial 錨定 + render-only
   渲染。改動層：refine（spans/variants/locate）、ledger（驗證器/dict_tags
   過濾）、cli（fix-nlp 寫入端 / apply-nlp 渲染端）。

2. **Signatures**：
   - ``refine.segment_surface_spans(tok, source, surface) -> list[dict]``：
     span 增 ``surface_offset``（窗口 join find 語義）
   - ``refine.collect_surface_variants(chapters, sidecars, surface) ->
     list[dict]``：variant 增 ``surface_offset`` + ``is_partial``（段級
     ``"".join(tok) != source``）；分組 key = ``(tuple(window),
     surface_offset)``
   - ``refine.locate_surface_occurrence(tok, source, tokens, surface,
     occurrence, *, surface_offset: int | None = None) -> int | None``：
     offset 非 None → 直接對 source 找第 occurrence 次 surface（不依賴
     sidecar tokenization），最終驗證 ``source[abs_off:...] == surface``
   - ``ledger._validate_manual_ner_item(item)``：surface_offset 校驗
   - ``ledger.ner_dict_tags_for_hanlp(corrections)``：帶 surface_offset
     條目過濾（render-only 不進 dict_tags）
    - ``review_loop._write_selected_occurrences``（DEPRECATED by 2026-09-03，取代舊 ``cli._fix_nlp_ner``）：
      by_key = ``(tuple(tokens), surface_offset)``；
      ``variant["is_partial"]`` → entry 帶 surface_offset
   - ``cli._apply_nlp_impl``：渲染端傳 ``surface_offset=entry.get(...)``

3. **Contracts**：見上 JSON shape——``surface_offset``（int ≥ 0，可選）=
   surface 在 ``"".join(tokens)`` 內起始偏移；有 offset = render-only（不進
   dict_tags、渲染走 source.find）；無 offset = 既有 dict_tags 行為。
   entry identity = ``(tuple(tokens), surface_offset)``（無 offset 視 0）。

4. **Validation & Error Matrix**：
   - ``surface_offset`` 非 int（含 bool）→ ``invalid_manual_dicts:ner_surface_offset``
   - ``surface_offset < 0`` → 同上
   - 有 offset 但缺 surface → ``invalid_manual_dicts:ner_a2_fields_incomplete``
   - ``"".join(tokens)[off:off+len(surface)] != surface`` →
     ``invalid_manual_dicts:ner_surface_offset_mismatch``
   - 無 offset（舊 JSON）→ 正常載入（向後相容）
   - ``segment_surface_spans``：前方缺字/插字/替換（座標保守契約不成立）→
     跳過該出現（不靜默錯標）

5. **Good/Base/Bad Cases**：
    - Good：エピローグ ``【エピローグ　与野莉々子ルート】``（tok 錯切缺 ``】``）
      → span ``["\u3000与","野莉々","子ルー"]`` offset=1 → entry 帶
      surface_offset=1 → apply-nlp 渲染
      ``<X-NER type="PERSON:FEMALE">与野莉々子</X-NER>``（F1 新格式；無命中段
      清空 source_annotated，全面重写）。
   - Base：型態 3 ``……羽根田``（join==source，offset=2）→ is_partial=False
     → 不帶 surface_offset → 維持 dict_tags（flow-diagrams D2）
   - Bad：錯切段 surface 恰從窗口首 token 開頭（offset=0，如 ``foobarX`` /
     ``["foo","bar"]``）→ 若以 offset>0 判 render-only 會漏判 → 進 dict_tags
     且渲染 join!=source 跳過；正確判準 = is_partial（段級 join 錯切）

6. **Tests Required**：
   - ``test_nlp_surface.py``：partial span（window/start_tok/end_tok/offset/
     surface_offset）、可對齊 mismatch 成功、不可對齊 mismatch 回 []、
     同窗口雙 occurrence、is_partial 判準（join==source False / offset=0
     partial True）
   - ``test_nlp_ner_dict_tags.py``：partial entry 被 ``resolve_dict_state`` /
     ``ner_dict_tags_for_hanlp`` 過濾；無 offset 既有條目維持 dict_tags；
     舊 JSON 無 offset 正常載入
   - ``test_cli.py``：fix-nlp partial 寫入（entry 帶 surface_offset +
     occurrences）、型態 3 不帶 surface_offset（regression 防護）、
     offset=0 partial 端到端渲染、碰撞升級（既有無 offset 完整項遇 offset=0
     partial 同鍵 → 補 surface_offset）、apply-nlp source 不覆寫

7. **Wrong vs Correct**：
   - Wrong：``if variant.get("surface_offset", 0) > 0: entry["surface_offset"]
     = ...``——offset 值充當 render-only 旗標；型態 3（offset=2）被誤判
     partial → 濾出 dict_tags（regression）；offset=0 真 partial 漏判 →
     進 dict_tags 且渲染跳過
   - Correct：``if variant.get("is_partial"): entry["surface_offset"] =
     variant["surface_offset"]``——判準 = 段級 ``"".join(tok) != source``
     （collect_surface_variants 產 is_partial 旗標）；型態 3 保留 dict_tags、
     offset=0 partial 正確 render-only；碰撞時升級補 surface_offset

**reviewed 判定 A 案（主上裁示 2026-08-16）**：

- **nlp.json 形狀不改**（真書實錘：ner 條目 100% list 形狀
  ``['生のこ','PERSON',15,16]``，全書 1533 條）——保持 raw MTL 輸出，**不新增
  reviewed 欄位**。
- **reviewed SSOT = manual dict occurrences**：fix-nlp 寫入 ner 條目（含
  ``surface``）即 reviewed；不存在獨立的 reviewed flag 檔。consumer（lexicon
  拆分 ``split_lexical_evidence`` / ``lexicon --side new``）讀取時比對 manual dict
  ``surface`` 集合 → 標 reviewed/noreview，**不寫回 nlp.json**。
- **``prepare-nlp --apply`` 重標不丟失**（manual dict 不變 → reviewed 判定
  結果一致）。

**apply-nlp 新命令（source replace 渲染，主上裁示 2026-08-16）**：

```
apply-nlp <book> [--chapter N]   # default all
```

- **渲染來源 = source 直接 string replace**（D1，非 TOK context replace、非
  NER span 渲染）。
- **定位 = tokens-join length**（D2，design.md §3.3，真書 ch4 型態 1-4 實錘
  4/4 全過）：
  1. 前置：段級 ``"".join(tok) == source`` 驗證（保真守則，失敗段跳過）；
  2. manual dict 條目的 ``tokens`` N-gram 在 sidecar tok 匹配，occurrence 序號
     消歧（同段同 tokens 多出現 → 第 k 次匹配）；
  3. ``abs_off = sum(len(t) for t in tok[:start_tok]) +
     "".join(tokens).find(surface)`` → 驗證
     ``src[abs_off:abs_off+len(surface)] == surface`` → 命中才 replace；
  4. 包完整 free label：``<X-NER type="PERSON/FEMALE">羽根田</X-NER>``（D3；
     **2026-09-03 新 X-NER schema**：``type="{TYPE}[/{SUBTYPE}]"``，有 ``extra`` 時附 `` extra="..."``）。
- **為何不用純 str.find**：同段同 surface 多出現（seg342 實錘 2 處羽根田）或
  前綴連體 token（``……羽根田`` 單 token）會錯標；tokens 匹配定位只標「tok 層
  確認錯切且已 fix」的出現——與 reviewed = manual dict 語意一致。
- **重疊解析（D5，2026-08-17 強化）**——先經 ``refine._resolve_ner_overlaps``
  處理同段多 NER 重疊，再 ``abs_off`` 降序組裝（D5 原則：前面插入不偏移後續
  offset，ch10 seg56 三 NER 實錘）：
  - **包含關係 → 長 surface 勝**：一條區間 ``[a,b)`` **完整包含**另一條 → 保留較長
    者、丟棄較短者。適用 prefix（``波多江`` 在 ``波多江秀一`` 前綴）、suffix/
    中段（``江秀一`` 在 ``波多江秀一`` 內、起點右移）等**所有包含形態——不限同
    起點**（舊版只處理同 abs_off，suffix 子串會誤讓短者勝，已修）。
  - **交叉重疊 / 等長重疊 → 報錯**：兩條**互不包含**且區間相交（或等長相交）→
    拋 ``ValueError``（NER 語意衝突，不靜默丟失任一真實實體，交由人工
    ``fix-nlp`` 消歧）。例：``def`` 與 ``cde`` / ``efg`` 部分重疊 → 報錯；
    ``def`` 完整包含 ``ef``（``ef`` 是 ``def`` 子串）→ 長者（def）勝、不報錯。
  - **完全相同區間 → 去重**保留一條。
  - **CLI 防線**：``apply-nlp``（``cli.py``）包住渲染呼叫，捕獲 ``ValueError`` →
    印清晰錯誤 + ``Exit(2)``（不 traceback）。
  - **Gotcha（實作陷阱）**：``_resolve_ner_overlaps`` 回傳**起點升序**，
    組裝前**必須重新 ``abs_off`` 降序排序**；若直接拿升序結果組裝，會因
    ``end > cursor`` 誤判跳過非重疊條目（實測多筆 NER 只剩最小 abs_off 一筆）。
  - **測試點**（``tests/test_nlp_surface.py``）：``test_overlap_skip_shorter_surface``
    （同起點長者勝）、``test_overlap_suffix_keeps_longer``（suffix 長者勝）、
    ``test_overlap_cross_raises`` / ``test_overlap_equal_length_cross_raises``
    （交叉/等長報錯）。
- **同段不足 occurrence 序號 → 跳過該 occurrence**（不靜默錯標）。
- **保真守則**：join 驗證 + offset 驗證雙保險，任一失敗 → 該段/該 occurrence
  跳過不標註。
- 寫入 chapter.json：Segment 層級 ``source_annotated: str | None = None``
  （**不覆寫 source**；``ingest/models.py`` 加欄位 + round-trip 測試鎖定——
  save→to_dict→from_dict 保留）。

**prepare-nlp --apply 增量（主上 2026-08-16 補充）**：

- 語意：增量重標 + 套用 dict_tags（不跑 LLM refine）。
- **增量判定**：「**by grep term over orig text**」——以 manual dict ner 條目
  的 ``surface`` 在**原始正文**（``chapters/*.json`` source）grep，**命中的章
  才重標**；未命中章跳過（沒命中就不需要）。
- 既有 ``nlp_chapter_is_valid``（analyzer_id/source_digest 未變跳過）仍生效，
  雙重保險；dict_tags 注入沿用 ``_resolve_ner_dict_state``（manual dict 變 →
  dict_identity 變 → analyzer_id 變 → sidecar 判無效重標註）。
- 命令不需要 provider API key（不跑 LLM refine）→ root callback 豁免憑證檢查。

**已知限制（2026-08-16 主上裁示：不修，focus JA 翻譯）——zh/en tok/pos 修正
不被 `prepare-nlp --apply` 套用（ora-1 審查 P0）**：

- 證據 [KNOWN][HIGH]：`cli.py:910` 只從 `manual["ner"]` 取 `reviewed_surfaces`；
  `cli.py:915-928` 只用 NER surface 決定重標章節；tok/pos 通道（`cli.py:1158-1171`）
  只寫 `manual["tok"]` / `manual["pos"]`；`cli.py:1179` 卻指示使用者跑
  `prepare-nlp --apply`。
- 結果 [COMPUTED][HIGH]：只做 zh/en tok 或 pos 修正時 `surfaces == set()`，
  `--apply` 成功返回但不重標——修正是**死資料**（不進 HanLP）。
- **主上裁示（2026-08-16 本 session）**：**不修**——JA tok/pos 通道已移除
  （A2-4），現行書種只有 JA；zh/en 通道保留但修正不套用為已知限制，待有
  zh/en 書需求再處理。不宣稱「zh/en 分流已滿足」。
- **出處誠實標記**：本 session 主上裁示為對話記錄（summary 形式），**原話未收錄
  HANDOFF/master-quotes**（trellis mem 尚無法索引 OpenCode session log，provider
  adapter pending）——不得偽造 verbatim；裁示內容以本檔 + task 三檔轉述為準。
  主上本次「高熵寫作契約」原話（verbatim）見 master-quotes.md §15。
- 未來修法（若做）：manual dict → 受影響章收斂為單一 workflow——NER 以
  `surface` 掃原文、tok 以 `"".join(tokens)` 掃原文、pos 以 `"".join(tokens)`
  掃原文；任一通道命中即交同一次 runner 呼叫，不得只看 NER。測試：zh tok、
  zh pos 各寫一條 manual rule，fake runner 必須收到該章與對應 dict。

**lexicon --side new + ner_candidates.csv（D7，2026-08-17 取代 fix-nlp --list-new）**：

- ``lexicon <book> --side new``：讀 nlp.json（``lexical_evidence``）+ manual
  dict → ``split_lexical_evidence`` 拆四組 → 列 ``entities_noreview`` +
  ``nouns_noreview``（console）+ 寫 ``state/<book>/ner_candidates.csv``。
- **book 參數契約（2026-08-18 對齊源檔路徑）**：主上工作流必然用 epub 檔名
  跑（同樣工作流）——lexicon/fix-nlp/apply-nlp 三命令 book 參數 = 源檔路徑
  （與 prepare-nlp/nlp-util「書參數契約非資料夾」一致），一律走
  ``_runstore_for``（cli.py:231-240）：``_require_input_file`` 驗證檔案存在
  （不存在 → Exit 1「输入文件不存在」），epub → ``slugify(title)`` 目錄 /
  PDF → 檔名 basename。``""``/``.``/``..`` 非檔案 → 同樣「输入文件不存在」
  Exit 1（路徑逃逸自然被拒）。目錄名直查契約已移除；**新命令一律沿用此
  契約**。
- csv 欄位：``chapter,segment,occurrence,surface,label,reviewed``——**每行 =
  一個錯切出現**（主上裁示 B：全書錯切出現清單，非只錨點，供主上 review 校正）；
  ``occurrence`` = 該段 source 中第 k 次出現序號（1 起）；``reviewed``：
  true = 已寫入 manual dict（fix-nlp 完成）、false = lexicon --side new 掃出尚未修。
  **F1（2026-08-18）加 ``extra`` 欄**（第 8 欄，值 = manual entry 的 extra 或空）；
  ``csv.DictReader`` 讀取容忍缺列（向後相容）。
- 由 fix-nlp（寫入時，reviewed=true）+ lexicon --side new（輸出時，reviewed=false）
  共用同一檔。
- ``lexicon --side reviewed`` 輸出已審核側（``entities_reviewed`` +
  ``nouns_reviewed``，console）；``--kind nouns|entities|all`` 過濾。

**lexicon 拆分（extractor 只吃 reviewed）**：

- ``lexical_evidence`` → 四組：``entities_reviewed/entities_noreview/
  nouns_reviewed/nouns_noreview``（``split_lexical_evidence``，ledger.py）——
  reviewed 判定 = surface ∈ manual dict ner 條目的 ``surface`` 集合（aggregate
  層比對；consumer 讀取時執行，不寫回 nlp.json）。
- extractor prompt（``render_nlp_annotations``）**只吃 ``*_reviewed``**；
  ``*_noreview`` 退待辦（``lexicon --side new`` 顯示）。舊兩組形狀（``entities`` /
  ``nouns``）向後相容照舊渲染。
- **代價**：fix-nlp 尚未修正的 entities/nouns 不注入 extractor prompt（淨短，
  主上接受「先 review 後 translate」工作流）。

**否決軌跡（防未來 AI 重蹈，勿復辟）**：

- **否決「TOK context replace + join 保真」渲染**：型態 3/4（token 內二次錯切
  ``田先生……``/``田先生、す``）無法以 NER dict_tags 乾淨修正（ja 無 tok 通道 +
  MTL 內部重切 + dict_tags 不能拆 token = 結構性死結）→ source replace 直接
  繞過（D1）。
- **否決「純 str.find 第 k 次」定位**：同段同 surface 多出現（seg342 實錘 2 處
  羽根田）或前綴連體 token（``……羽根田`` 單 token）會錯標 → tokens 匹配定位
  只標「tok 層確認錯切且已 fix」的出現（D2）。
- **否決「順向 replace」**：同段多 NER 前面插入 tag 使後續 offset 偏移（主上
  指正「secord NER's place to swifted」）→ 逆向組裝（abs_off 降序，D5）。
- **否決「nlp.json 加 reviewed 欄位」（B 案）**：真書 ner 條目 100% list 形狀，
  破壞既有 sidecar 形狀需 migration → A 案不寫回（D6）。
- **否決「第一輪 plan review 5 個推演 P0」**（主上駁回「你這些都是猜測的錯誤。
  從我給的書找出實證來」）：ch2 垃圾 tag 量化把真名誤算（柊木/与野/波多江是
  正確實體）、--apply 增量失效是 [INFERRED] 推論非必然——空想不參與決策。

**實錘（真書，實驗書 ``state/全人類が全裸で日常生活を送ることになった結果_
女友達と３人でハーレム乱交三昧の日々が始まりました_下/``）**：

- **ner 條目 100% list 形狀**：``['生のこ', 'PERSON', 15, 16]``（全書 1533 條）；
  span ``[start,end)`` = 半開 token index 區間。
- **羽根田 4 種錯切型態**（ch4，source 層全同 surface、tok 層型態各異）：
  seg199 ``['羽根','田','先','生のこ']``（純跨 token）/ seg335 ``['羽根','田',
  '先','生……']`` / seg342 ``['羽根','田先生……']``（token 內二次錯切）/
  seg379 ``['羽根','田先生、す',...]``（token 內含標點/殘渣）——minimal
  covering window 各成不同 dict key。
- **seg342 同段 2 處羽根田**：source「……羽根田先生……羽根田先生……」→ tok
  ``['……羽根田','先','生……','羽根','田先生……']``——前綴連體 token
  ``……羽根田``（單 token，S label）+ 型態 2（``羽根/田先生……``，B/E）；
  occurrence 1/2 消歧正確。
- **同段多 NER 逆向組裝**（ch10 seg56）：``[['静音','PERSON',0,1],
  ['莉々子','PERSON',3,4],['羽根田','PERSON',5,6]]``，join==source True；
  順向 +13 chars 偏移 ❌、逆向（abs_off 降序）全命中 ✅ →
  ``<PERSON>静音</PERSON>さんや<PERSON>莉々子</PERSON>、<PERSON>羽根田</PERSON>先生…``。
- **label 分佈**（京都 MTL 自帶）：PERSON 1263 / LOCATION 102 / DATE 60 /
  **OPTIONAL 42** / ARTIFACT 27 / ORGANIZATION 23 / TIME 12 / PERCENT 4 →
  consumer 本來就在吃未知 label（自由 label 容忍有實錘）。
- **join 保真**：ch4 seg199 45==45 ✅、ch10 seg56 ✅；空 token 段 986/3642
  （27%）——tokens N-gram 匹配容忍空 token（join 保真不受影響）。
- **analyzer_id（ja）**：``NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA``
  （純 MTL）——A2 **不變**（zh/en 五態亦不動）；「orig stance + NER」語意由
  dict_tags 落 sidecar 承擔。

**owner / status**：A2 已由 `08-16-ja-ner-a2-apply-nlp` 落地（fix-nlp 重造 /
apply-nlp / prepare-nlp --apply / lexicon 四組 / reviewed A 案）**DONE**。
範圍外：``prepare --update``（analyzer 吃 REVIEWED NER source_annotated +
seed_glossary 重跑）= 新 task。

### CSV 升 NER SSOT（2026-08-18，task 08-18-csv-glossary-ner）：csv 直接餵 glossary db pipeline [CURRENT]

> **版本狀態**：本段為 csv 升 NER reviewed SSOT 現行契約（SSOT =
> `08-18-csv-glossary-ner/prd.md` + `design.md`）。取代 A2 段「reviewed SSOT =
> manual dict occurrences」中**僅 glossary 管線拆分**的語意——csv 成為 glossary
> 管線的 reviewed 實體源；manual dict 仍保留作 apply-nlp / HanLP dict_tags 路徑
> SSOT（A2 不變）。研究見 `research/csv-to-glossary-pipeline.md`（機制 A/B 對抗
> 性審查）與 `research/prompt-cache-ner-placement.md`（NER 注入保持 user prompt）。

**1. 機制 B 直取（csv 直接當實體源）**：glossary 管線的 reviewed 實體源由
``ner_candidates.csv`` 驅動，**不经 lexical_evidence 候选池**。
- **否決機制 A（staleness trap）**：若用 csv surfaces 當 filter 過濾
  lexical_evidence（``split_lexical_evidence(le, csv_surfaces)``），analyzer
  重跑（dict_identity 變，T06 契約）→ sidecar retokenize → lexical_evidence
  變 → csv surface 失配 → **reviewed 實體靜默從 extractor prompt 消失**，用戶
  維護的清單被 analyzer 變更否決。機制 B 讓 csv = 權威，用戶 curation 恒勝。
- csv 7 欄 ``chapter,segment,occurrence,surface,label,reviewed,extra``；
  ``reviewed=true`` 行 = fix-nlp 寫入（已 review），``false`` = lexicon --side
  new 掃出待辦。

**2. 資料流（改後）**：
```
ner_candidates.csv ─read_ner_candidates_csv─▶ rows
  ├─ ner_entities_from_csv(rows, scope, chapter) → {entities_reviewed, entities_noreview}
  │     （surface 聚合；occurrence_count = 該 surface 行數（scope 內）；label = 首見行）
  └─ reviewed_surfaces_from_csv(rows, scope, chapter) → set[str]（reviewed=true 行）
lexical_evidence（nlp.json）─split_lexical_evidence(le, reviewed_set)─▶ nouns_reviewed/noreview
  ▼
{entities_reviewed, entities_noreview, nouns_reviewed, nouns_noreview}
  → render_nlp_annotations（不變，extractor.py:34-76 形狀已滿足）
```

**3. `pipeline.ner_scope` 配置（mirror `glossary_scope`，config.py:136）**：
- ``all``（**預設**）= 全書 csv 行聚合；``occurrence_count`` = 全書行數；跨章同
  surface 合併。
- ``chapter`` = 僅當前章 csv 行聚合；``occurrence_count`` = 本章行數。
- 不做 Literal 校驗（與 glossary_scope 一致，plain str）。

**4. chapter scope stale 校驗**：scope=chapter 時，reviewed surface 必須出現
於章節源文（``"\n".join(s.source for s in chapter.segments)``）；不在 → 視為
stale **跳過 + ``logger.warning``**（沿用 deterministic gate 哲學：不靜默吞、
也不讓一行壞檔炸管線）。scope=all **跳過校驗**（extractor deterministic gate
兜底拒捏造 alias）。

**5. 不變契約**：
- ``render_nlp_annotations`` 不變（形狀已滿足：``{surface, label,
  occurrence_count}``，extractor.py:62-69）。
- NER 注入保持 **user prompt**（``$nlp_annotations``）；**system prompt 不動**
  （緩存前綴穩定性留待後續 task；本 task 不做 system 靜態化 / Anthropic
  cache_control，見 `research/prompt-cache-ner-placement.md`）。
- manual dict **保留**（apply-nlp / HanLP dict_tags 路徑用）；csv **只接管
  glossary 管線 reviewed 源**；csv **不刪**（fix-nlp / lexicon --side new 仍寫）。
- **lexicon 機制 A 保顯示**：``_lexicon_impl`` 仍以 lexical_evidence 為候選池
  （``aggregate_lexical_evidence(le, reviewed_surfaces_from_csv(...))`` 過濾），
  顯示**逐字不變**——fix-nlp 同時寫 csv 與 manual dict → reviewed=true 行 ==
  manual dict surfaces → 輸出與舊行為一致。
- **寫入者合併不變式（2026-08-18 實作發現 + 修復）**：csv 是 glossary 管線
  reviewed 讀取源後，**任一寫入者不得整檔覆寫**（否則清掉另一寫入者的行）：
   - ``review_loop._write_selected_occurrences``（取代舊 ``_fix_nlp_ner``）：寫 csv 前 ``_merge_ner_candidates_rows(existing, rows,
     drop_surfaces={當前 surface})``——只取代當前 surface 的行（全書掃描重建），
     保留其他 surface 行（多面修正 fix A 後 fix B 不互相覆寫）；
  - ``_lexicon_impl --side new``：``_merge_ner_candidates_rows(existing, rows,
    keep_existing_reviewed=True)``——保留既有 reviewed 行，只加新 noreview 行
    （reviewed 不因跑待辦檢視消失）。
  實錘（修復前）：fix 羽根田 → fix 秀一 → csv 只剩 ``['秀一']``、manual dict
  兩面都有 → ``lexicon --side reviewed`` 顯示「沒有 reviewed surface」——
  csv 與 manual dict 不一致、extractor 丟失已 fix 實體。修復後 csv = 兩面。
  測試：``test_side_reviewed_after_two_surface_fixes_keeps_both`` /
  ``test_side_new_preserves_existing_reviewed_rows`` /
  ``test_side_new_reviewed_excluded``（更新語意：已 fix surface 不再以
  noreview 行出現，但 reviewed=true 行保留）。

**6. 函式變更（ledger.py）**：
- 新增 ``read_ner_candidates_csv(path) -> list[dict]``（repo 首個 csv reader；
  缺檔 → ``[]``，畸形行跳過 + warn；``reviewed`` 解析 bool）。
- 新增 ``reviewed_surfaces_from_csv(rows, *, scope, chapter=None) -> set[str]``。
- 新增 ``ner_entities_from_csv(rows, *, scope, chapter=None) -> dict``（回
  ``{entities_reviewed, entities_noreview}``）。
- ``split_lexical_evidence`` / ``aggregate_lexical_evidence`` 簽名改：
  ``manual_ner_entries: list[dict]`` → ``reviewed_surfaces: set[str]``（內部
  直接用傳入集合，不再調 ``reviewed_surfaces(manual_ner_entries)``）。
- ``reviewed_surfaces(manual_ner_entries)`` **保留 + 標 DEPRECATED by csv
  SSOT**（僅供 apply-nlp / HanLP dict_tags 路徑，不得用於 glossary 管線拆分）。

**7. 不做（留待後續 task）**：manual dict 刪除、apply-nlp 改吃 csv、HanLP
dict_tags 變更、csv 加 tokens/tags 列、system prompt 靜態化、Anthropic
cache_control、lexicon 改機制 B（保持 A 保顯示）。

**8. code-spec 深度（可執行行為矩陣，依實作 ledger.py:562-679 + cli.py:339-389）**：

**Validation & Error Matrix**：

| 條件 | 行為 |
|---|---|
| csv 檔不存在 | ``read_ner_candidates_csv`` → ``[]``（entities 空，nouns 仍從 lexical_evidence 流——退化不殺名詞） |
| surface 空（strip 後） | 該行跳過 |
| chapter / segment / occurrence 非 int 或空（``_safe_int`` → None） | 該行跳過（一行壞檔不炸管線） |
| ``reviewed`` ∈ ``{true, 1, yes}``（case-insensitive） | ``True``（reviewed 側） |
| ``reviewed`` 其他值（``false``/``0``/``no``/未知字串） | ``False``——行**保留為 noreview**（不跳過；未知值靜默降級 noreview，非錯誤） |
| ``label`` 空 | ``""``（不跳過） |
| ``extra`` 缺列 | ``""``（向後相容，csv.DictReader 容忍缺列） |
| ``scope="chapter"`` 且 ``chapter=None`` | 退化為全量（docstring 明載；呼叫方保證傳當前章） |
| merge 重複 key ``(chapter, segment, occurrence, surface)`` | 既有行保留、incoming 重複行跳過（後寫不覆寫） |
| ``review_loop._write_selected_occurrences``（取代舊 ``_fix_nlp_ner``）寫 csv | ``drop_surfaces={當前 surface}``——只重建該 surface 行，其他 surface 原樣 |
| ``_lexicon_impl --side new`` 寫 csv | ``keep_existing_reviewed=True``——既有 reviewed 行保留，只更新/追加 noreview |

**Good/Base/Bad Cases**：
- Good：fix 羽根田 → fix 秀一 → csv 兩面都在（merge drop_surfaces）；extractor
  ``entities_reviewed`` = csv reviewed=true 行（surface/label/occurrence_count 正確）。
- Base：無 csv → entities 空 + nouns 仍流；reviewed=false 行 → ``entities_noreview``
  （``lexicon --side new`` 顯示待辦）。
- Bad：寫入者整檔覆寫 → fix A 後 fix B 清掉 A（實錘見 §5 不變式）；機制 A filter
  → analyzer 重跑 surface 失配 → reviewed 實體靜默消失（staleness trap，已否決）。

**Tests Required**（已落地）：
- ``tests/test_ner_csv.py``：reader 7 欄解析、缺檔 → ``[]``、畸形行跳過、
  ``reviewed`` 解析（true/1/yes vs false/0/其他）、scope all/chapter 聚合、
  ``occurrence_count``、label 首見、reviewed/noreview 拆分。
- ``tests/test_orchestrator.py``：csv 驅動 entities（all/chapter）、chapter stale
  跳過 + warning 捕獲、缺 csv → entities 空 + nouns 仍流。
- ``tests/test_cli.py``：``test_side_reviewed_after_two_surface_fixes_keeps_both`` /
  ``test_side_new_preserves_existing_reviewed_rows`` / ``test_side_new_reviewed_excluded`` /
  ``test_side_reviewed_lists_fixed``（merge 不變式回歸）。
- 驗證命令：``uv run ruff check trans_novel/ tests/`` + ``uv run pytest -q``
  （984 passed；``test_nlp_real.py`` 7 個既有並發資源競爭失敗除外）。

**Wrong vs Correct**：

#### Wrong
```python
# 寫入者整檔覆寫（csv 升 SSOT 前 cli 直接寫全量）——fix A → fix B 清掉 A；
# lexicon --side new 清掉既有 reviewed 行（實錘，見 §5）
write_ner_candidates_csv(path, new_rows)  # 整檔覆寫

# 機制 A：csv surfaces 當 filter——analyzer 重跑（dict_identity 變）→
# lexical_evidence 重切 → surface 失配 → reviewed 實體靜默從 prompt 消失
split_lexical_evidence(lexical_evidence, csv_surfaces)
```
#### Correct
```python
# 寫入者合併（防覆寫不變式，cli.py:339 `_merge_ner_candidates_rows`）
rows = _merge_ner_candidates_rows(existing, new_rows, drop_surfaces={surface})   # fix-nlp
rows = _merge_ner_candidates_rows(existing, new_rows, keep_existing_reviewed=True)  # lexicon --side new

# 機制 B：csv 直接當實體源（orchestrator._load_lexical_evidence）
rows = read_ner_candidates_csv(os.path.join(store.run_dir, "ner_candidates.csv"))
entities = ner_entities_from_csv(rows, scope=self.config.pipeline.ner_scope, chapter=ci)
reviewed = reviewed_surfaces_from_csv(rows, scope=..., chapter=ci)
nouns = split_lexical_evidence(lexical_evidence, reviewed)["nouns_reviewed"], ...["nouns_noreview"]
```

**owner / status**：`08-18-csv-glossary-ner` 落地 **DONE**（T1-T5：config
`ner_scope` / ledger csv reader+聚合+簽名改 / orchestrator `_load_lexical_evidence`
機制 B / cli `_lexicon_impl` 切 csv 源 / 全量驗證 + spec 更新）。

### F1/F2（2026-08-18，task 08-18-fix-nlp-extra-format + 08-18-llm-consume-annotated-source）：`--extra` + `<X-NER>` 格式 + LLM 消費 annotated source [CURRENT]

> **版本狀態**：本段為 F1/F2 現行契約。F1 = fix-nlp `--extra` 欄位 + apply-nlp
> 渲染格式改 ``<X-NER type=... extra=... alias-to=...>``（2026-09-03 新 schema）；F2 = analyzer/summarizer/translator
> 消費 ``source_annotated``（原 write-only 孤兒字段 → 有讀者）。上方 A2 段的
> 舊渲染格式語（``<PERSON:FEMALE>羽根田</PERSON:FEMALE>``）於 D3 / apply-nlp
> 步驟 4 / partial Good case 已標 F1 更新，決策軌跡保留不刪。

**1. Scope / Trigger**：主上要求 NER 修正可附語義補充（``--extra``，如敬稱/性別/
關係），且譯者/分析器要**在實體出現位置**看到該補充（F2 走 inline 注入 B 案，
非平行 ``$source``+``$annotation`` 塊——平行塊失去位置語境）。改動層：cli.py
（fix-nlp/apply-nlp）、nlp/refine.py（escape helpers + strip_inline_ner）、
agents/prompts.py（INLINE_ANNOTATION_RULE）、assemble/translator.py、
pipeline/orchestrator.py、agents/analyzer.py、agents/synopsis.py。

**2. Signatures**：

```
trans-novel fix-nlp $BOOK --idx <章>/<段>/<token> --to <surface> --tag <label> [--extra <string>]
trans-novel apply-nlp $BOOK [--chapter N]        # 渲染 <X-NER> 格式（不變命令）
```

- ``--extra``：自由語義補充字串。既有條目未指定（None）維持原值；``--extra
  ""`` 明確清空；新條目未指定時寫 ``""``。寫入 manual dict ner entry
  ``extra`` 欄 + csv 第 8 欄（CSV 一律反映 entry 最終值）。
- ``strip_inline_ner(text: str) -> str``（nlp/refine.py）：剝譯文殘留
  ``<X-NER ...>inner</X-NER>`` → ``inner``，**三步順序（P1-3，2026-08-18）**：
  ① ``_XNER_RE`` 完整對 ``<X-NER[^>]*>([^<]*)</X-NER>`` → ``\1``；②
  ``_XNER_BARE_RE`` 殘留裸開 ``<X-NER[^>]*>`` → 刪；③ ``_XNER_CLOSE_RE``
  殘留裸閉 ``</X-NER\s*>`` → 刪（模型可能輸出未閉合開標籤、或嵌套處理後
  留下孤立閉標籤，如 ``<X-NER A><X-NER B>甲</X-NER></X-NER>`` 最終只剩
  ``甲``）。順序不可顛倒（先對後裸，防內文被誤刪）。
- ``INLINE_ANNOTATION_RULE``（agents/prompts.py）：說明 ``<X-NER type=... extra=...>``
  語義（type = 實體類別、extra = 可選語義補充）；指示按實體本意自然譯出、
  **不得照抄標籤、譯文須純中文**。

**3. Contracts**：

- **渲染格式（2026-09-03 新 schema，apply-nlp 寫入 ``source_annotated``）**：
  ``<X-NER type="{TYPE}[/{SUBTYPE}]" gender="{GENDER}" extra="{EXTRA}" alias-to="{ALIAS_TO}">
  {escape_ner_text(surface)}</X-NER>``——空屬性省略；``note``/``target`` 不進 X-NER；
  屬性值經 ``escape_ner_attr`` 轉義；內文經 ``escape_ner_text``。
  **舊 ``<label>surface</label>`` 格式已廢**（無外部讀者，直接換）。
  **全面重寫（Q1，2026-08-18 主上裁示）**：apply-nlp 遍歷章內**全量**
  segments——有命中段渲染新格式；**無命中 / 空 source / 渲染結果 ==
  source（無實際標註）的段一律清空 ``source_annotated = None``**（主上可能
  刪除 NER 後舊標籤必須消失，translator 回退原始 source）；``source``
  永不被覆寫。
- **F2 source 槽注入**（三處統一回退模式，堵 None 致命——``source_annotated``
  僅 NER 修正段非 None）：
  - translator：``orchestrator.py:3251`` ``sources = [s.source_annotated or
    s.source for s in batch]``；
  - analyzer ``$sample`` / summarizer ``$source``：構建處改
    ``s.source_annotated or s.source``（截斷前替換）；
  - orchestrator 樣章/摘要（``_sample_text``、synopsis todo）：同回退。
  - **``_sample_text`` labeled 分支（P2-1，2026-08-18）**：``labeled=True``
    （風格分析）→ ``s.source_annotated or s.source``（保留實體標注供風格
    分析參考）；``labeled=False``（**語言檢測**）→ 純 ``s.source``——語言
    檢測契約禁止混入 ``<X-NER>`` / ``<PERSON:...>`` 標注標籤（否則檢測
    結果被污染）；兜底短章分支同樣按 labeled 區分。
- **按批互斥（F2 核心）**：批內任一段有 ``source_annotated`` →
  ``has_inline = True`` → ``nlp_ann = ""``（**抑制 T09 獨立塊**——translator
  規則附加 ``if nlp_annotations: NLP_ANNOTATION_RULE elif any("<X-NER" in s):
  INLINE_ANNOTATION_RULE`` 天然互斥，零額外開關）；無 → legacy 原路
  （raw source + T09 塊，行為 byte 不變）。
- **泄漏安全網**：translator ``_ask_json`` 後
  ``items = [refine.strip_inline_ner(it) for it in items]``（等長/非空校驗後）；
  analyzer/synopsis 在源文含 ``<X-NER`` 時附加 INLINE 規則（與 translator 同
  語義，不另做 strip——它們輸出 JSON 結構非自由文本）。
- **不動**：glossary extractor T09 通道（``extractor.py:34`` / ``prompts.py:415``）
  原樣（glossary 通道，用戶未點名）；等長契約（段級，標籤在 source 輸入不觸
  ``len(items)!=n``）；舊 ``<TAG>`` 格式 chapter.json 不遷移（重跑 apply-nlp
  覆蓋）。

**4. Validation & Error Matrix**：

| 條件 | 行為 |
|---|---|
| ``--extra`` 含 ``"`` / ``&`` / ``<`` / ``>`` | escape_ner_attr 轉義（測試：``a"b&c`` → ``extra='a"b&amp;c'``） |
| 新條目未指定或 ``--extra ""`` | entry/CSV 存 ``""``、渲染省略 ``extra`` |
| 既有條目未指定 ``--extra`` | 維持既有 extra，CSV 寫既有最終值 |
| manual dict entry 無 ``extra``（舊檔） | ``entry.get("extra") or ""`` → 正常載入（向後相容） |
| ``ner_dict_tags_for_hanlp`` / ``resolve_dict_state`` 遇 ``extra`` key | 忽略（render-only，與 ``surface_offset`` 同類，零 code 變更） |
| 模型譯文含 ``<X-NER ...>...</X-NER>`` | ``strip_inline_ner`` 剝成 inner（純中文） |
| 模型譯文含殘留裸 ``<X-NER ...>`` | 直接刪除 |
| 批內混合 annotated / 未 annotated 段 | 該批整批 inline 模式（annotated-or-raw 逐段回退） |

**5. Good/Base/Bad Cases**：

- Good：``nlp fix ... --type PERSON --subtype FEMALE --extra "全名為羽根田あやめ"`` →
  entry 帶 ``extra`` → apply-nlp 渲染
  ``<X-NER type="PERSON/FEMALE" extra="全名為羽根田あやめ">羽根田</X-NER>`` →
  translate 批 inline 模式 → 譯文無標籤且體現敬稱語義。
- Base：新條目無 ``--extra`` → 渲染
  ``<X-NER type="PERSON">羽根田</X-NER>``（無 extra）；既有條目無
  ``--extra`` 維持原 extra。未修正段 → ``source_annotated=None`` → 回退 raw
  source + T09 塊。
- Bad：``extra='a"b&c'`` → escape_ner_attr 自動選單引號
  ``extra='a"b&amp;c'``（雙引號值內含 ``"`` 時）——若手動包
  ``extra="{escape_ner_attr(...)}"`` 會產雙引號 bug（design.md 舊
  snippet 陷阱，F1 已修正）。

**6. Tests Required**（已落地，勿刪弱）：

- ``tests/test_cli.py``：fix-nlp ``--extra`` 寫 entry + csv 第 8 欄、None 保留
  既有值 / ``""`` 明確清空 / 新條目缺省空、轉義（``a"b&c``）、無 extra
  省略 attr；apply-nlp 渲染 ``<X-NER>`` 格式。
- ``tests/test_ingest.py``：``source_annotated`` round-trip（``<X-NER>`` 格式）。
- ``tests/test_refine.py::TestStripInlineNer``（6 例）：完整/無 attr/多標籤/
  裸標籤/純中文/轉義尖括號。
- ``tests/test_translator_nlp.py::TestTranslatorInlineNer``（5 例）：inline 模式
  附 INLINE 規則不附 NLP 規則、抑制 T09 塊、legacy 模式、泄漏剝離。
- ``tests/test_glossary_agents.py::TestInlineNerAgentRules``（4 例）：analyzer/
  synopsis 含 ``<X-NER`` 附規則、無則省略。
- ``tests/test_orchestrator.py``：``_sample_text`` 優先 ``source_annotated`` 回退
  ``source``。

**7. Wrong vs Correct**：

#### Wrong
```python
# 渲染手動包引號（quoteattr 已含外層引號 → 雙引號 bug）
tagged = f'<X-NER type="{refine.escape_ner_attr(label)}">...'
# F2 只改 translator 不改 analyzer/summarizer（source_annotated 孤兒字段未消費）
# 或整批 legacy 不檢測 has_inline（annotated 批仍渲染 T09 塊 → 雙重喂）
```
#### Correct
```python
# 嵌入不加引號；attr 缺省省略
tagged = (f"<X-NER type={refine.escape_ner_attr(label)}"
          f"{attr_part}>{refine.escape_ner_text(surface)}</X-NER>")
# 三處 source 槽統一回退 + 按批互斥（inline 批 nlp_ann=""）
sources = [s.source_annotated or s.source for s in batch]
has_inline = any(s.source_annotated for s in b)
```

**owner / status**：F1/F2 已由 `08-18-fix-nlp-extra-format` + `08-18-llm-consume-
annotated-source` 落地 **DONE**。範圍外：真書端到端 smoke（fix-nlp --extra →
apply-nlp → translate）依賴 HanLP env（.venv 未裝 hanlp，`test_nlp_real.py`
既有環境失敗）與 provider key——單測層已覆蓋雙路徑。

### nlp-util 唯讀診斷命令（現行契約，2026-08-17，task 08-17-nlp-util-grep-context）

> 取代下方 `08-16-nlp-util-pul` 舊段（DEPRECATED，僅保留決策軌跡）。

**1. Scope / Trigger**：CLI 重造 + 跨層契約變更——`nlp-util` 從單一 `--pul`
篩選擴為「篩選條件 × 共用對齊顯示器」模型；同時移除「segment source 內再
切句」行為（sidecar 契約變更，`segments[].sentences == [source]`）。改動層：
cli.py（命令重寫）+ nlp/runner.py（`_sentence_projection`、EOS 整棵移除）+
config.py（`token_eos` 欄位移除）。純唯讀命令（不寫任何檔案）。

**2. Signatures**：

```
trans-novel nlp-util $BOOK [--grep SUBSTRING | --pos TAG ...] \
    [--before N] [--after M] [--chapter N] [--skip-reviewed]
```

- ``$BOOK``（positional，必填）：書參數——`_runstore_for(config, input)`
  契約（epub 源檔路徑，非資料夾）。
- ``--grep SUBSTRING``：原文子字串檢索（檢索空間 = `"".join(seg["sentences"])`
  == source 保真；匹配可跨 tok 邊界；TOK/POS 僅顯示不檢索）。
- ``--pos TAG``：可重複（`--pos PUL --pos PUR` = OR）、case-insensitive、
  任意 POS tag。
- ``--before N`` / ``--after M``：int ≥ 0，缺省 2/2；token 單位、限同
  segment 不跨段；多命中同段顯示一次，窗口 = 首命中前 N + 末命中後 M（並集）。
- ``--chapter N``：可選，缺省全書；0 起（與 `fix-nlp --idx` 章定位對齊）。
- ``--skip-reviewed``：--grep 專用 bool——跳過 (chapter, segment) ∈ manual
  dict ner occurrences 的段（occurrence 級）。

**3. Contracts**：

- 掃描 ``store.nlp_dir/ch*.nlp.json``（glob，sorted 依檔名）。
- **檢索空間** = `"".join(seg["sentences"])`（新 sidecar `sentences=[source]`；
  舊切句版 join 仍 == source，兼容；缺 sentences 的舊 sidecar fallback tok
  串接）。命中字元偏移 → tok index 偏移表；**空字串 tok 佔 0 偏移、永不命中**。
- **輸出格式**（命中段）：
  ```
  [ch5.nlp.json:6]          ← 段標頭 [chN.nlp.json:<segment index>]，bold
  (2) …  (3) …  (4) 波  (5) 多  (6) 江  (7) く  (8) ん……
     PU     PU      PU      PU      PU      PU       NPR
    → 譯文：波多江くんの……            ← 已翻譯段才顯示（全文段，非窗口截斷）
  ```
  tok 行 `(i) tok`、pos 行垂直對齊 = **EAW 感知 padding**
  （`rich.cells.cell_len`，日文寬字元占 2 / 英文窄字元占 1，勿用 ljust）。
  命中 tok 標 `bold yellow`（P2-9：`Text()` 關閉 markup 解讀）。
  譯文行用 `Text()` 包裝（防 Rich markup 注入，P2-9 同款）。
- **譯文行（2026-09-02，`09-02-nlp-util-grep-translation`）**：命中段若
  `state/<book>/chapters/ch{N}.json` 內 `segments[seg_index].target` 非空
  （strip 後非空），則在 pos 行下方加印 `  → 譯文：{target}`（**全文段**，
  非窗口截斷；**禁止因長度丟棄**，見 `llm-output-preservation.md`）；
  章檔缺失 / JSON 畸形 / segment 缺失 / target 空白 → **靜默跳過**不報錯；
  同章多命中段共用一次 `load_chapter`（`dict[int, dict[int,str] | None]` 快取，
  缺檔記 `None` 免重試）；僅針對 `--grep`/`--pos` 命中段觸發，無額外 flag；
  純唯讀，不寫任何檔案。
- **reviewed SSOT = manual dict ner occurrences**（fix-nlp 寫入即 reviewed，
  consumer 比對，不寫回 nlp.json）：`load_manual_dicts(run_dir/
  nlp_dict.manual.json)` → ner 條目 occurrences `[{chapter, segment,
  occurrence}]` → `set[(chapter, segment)]`，命令級建一次；無 manual dict /
  無 ner 條目 → 空集合 → 全部顯示；畸形 JSON → ledger fail-fast → 中文錯誤
  + Exit 1（不靜默吞）。
- **段內切句移除**：非空段 `sentences = [source]`、空段 `{}`（不寫）；
  `token_eos`/EOS 模型/`eos:` analyzer_id 段/三態切句全移除（見檔首
  CURRENT override）；`_SENT_SPLIT`（ingest/segmenter.py）勿動（ingest 層
  另有使用）；sidecar 校驗不變（digest + analyzer_id 兩欄位，舊切句版仍
  判有效，Rerun 不影響）。

**4. Validation & Error Matrix**：

| 條件 | 行為 |
|---|---|
| `--grep` 與 `--pos` 同時給 | Exit 2 `错误：--grep 与 --pos 互斥，不可同时指定` |
| `--pos` 與 `--skip-reviewed` 同時給 | Exit 2 `--skip-reviewed 僅適用於 --grep` |
| 無任何篩選條件（無 --grep 無 --pos） | Exit 1 `未指定篩選條件；使用 --grep <子字符串> 或 --pos <tag>。` |
| `--grep ""` 空 pattern / `--pos ""` 空值 | Exit 2 |
| `--before/--after` 負值 | Exit 2（typer min=0） |
| store 不存在 | yellow `尚無進度` + Exit 1 |
| 零 sidecar | yellow `無 NLP sidecar` + Exit 1 |
| 無命中（含 skip-reviewed 全跳過） | yellow `無命中。` + Exit 0 |
| manual dict 畸形 JSON | 中文錯誤 + Exit 1（fail-fast） |
| `$BOOK` = 資料夾路徑 | `_require_input_file` 報 `输入文件不存在`（Exit 1），不開 isdir 特例 |

**5. Good/Base/Bad Cases**：

- Good：`trans-novel nlp-util <全裸書 epub> --grep 波多江 --chapter 5` →
  7 個命中段（seg 6/12/58/63/123/408/411，2026-08-17 實錘）對齊顯示；seg 6
  跨 tok 邊界命中（tok 4/5/6 = 波/多/江 全反白）；pty 驗證 ANSI `1;33`
  （bold+yellow）存在。
- Good：`--pos pul --chapter 5` → case-insensitive 命中 PUL tok。
- Base：`--skip-reviewed`（無 manual dict）→ 全部顯示；`--skip-reviewed`
  單獨（無 --grep）→ Exit 1 無條件報錯。
- Bad：`--grep 波多江 --pos PUL` → Exit 2 互斥。

**6. Tests Required**：`tests/test_cli.py::TestNlpUtilCommand`（21 測試）——
--grep 跨 tok 邊界、EAW 對齊、多命中並集窗口、--pos case-insensitive、
互斥/空值/負值 Exit、--skip-reviewed 跳過/缺檔退化/畸形 fail-fast、
--pul 遷移 --pos；`tests/test_nlp.py::TestSentenceProjection`（sentence==
source、u3000、空段、zh/ja 同構、舊側車兼容）。驗證命令：
`uv run pytest tests/ -q --ignore=tests/test_nlp_real.py`（基線 935）+
`uv run ruff check trans_novel/ tests/`。

**7. Wrong vs Correct**：

#### Wrong
```python
# 對齊用 ljust（tok 日文寬字元占 2 顯示寬度，ljust 只數 1）
tok_line.append(f"{tok[i]:<10}")
# 命中 tok 拼字串樣式（tok 含 [ ] 會被 Rich 當 markup 解析）
console.print(f"[bold yellow]{tok[i]}[/]")
```
#### Correct
```python
from rich.cells import cell_len
from rich.text import Text
line = Text()
for i, t in enumerate(tok):
    line.append(t, style="bold yellow" if i in hit_toks else None)
# 對齊：pos 行按 cell_len 累計 padding（EAW 感知）
```

### nlp-util 唯讀診斷命令（2026-08-17，task 08-16-nlp-util-pul）— DEPRECATED

> **DEPRECATED by 2026-08-17（08-17-nlp-util-grep-context）**：本段 `--pul`
> 單一篩選語法已被上方現行契約取代（`--pos` 通用化 + `--grep` + 
> `--skip-reviewed`），僅保留決策軌跡。

> 主上要求「add a `nlp-util ${BOOK} --pul` command」——全書掃描 sidecar，
> POS=PUL 的 token 印出 TOK 值（標點符號類抽檢，品質審查用）。純唯讀診斷，
> 不寫任何檔案。

**1. Scope / Trigger**：新增 CLI 命令（含簽名 + 參數語意）。改動層：cli.py
單檔（`nlp_util` 命令 + `_API_CHECK_EXEMPT_COMMANDS` 豁免）。不觸 sidecar /
corrections / manifest / LLM。

**2. Signatures**：

```
trans-novel nlp-util $BOOK --pul
```

- ``input``（positional，必填）：**書參數**——與 `status` 一致走
  ``_runstore_for(config, input)``（`cli.py:229`，`_require_input_file` 檢查
  源檔存在）。
- ``--pul``（flag）：只篩選 POS=PUL 的 token。目前唯一篩選條件；未給 →
  yellow 提示 `未指定篩選條件；目前僅支援 --pul。` + Exit 1。

**3. Contracts**：
- 掃描 ``store.nlp_dir/ch*.nlp.json``（glob，`cli.py:771` 同款寫法），
  sorted 依檔名。
- 每檔每 segment：``seg["pos"]``/``seg["tok"]`` 並行遍歷，``pos[i]=="PUL"``
  且 ``i < len(tok)`` → 輸出一行 ``ch{N}: {tok[i]}``（``ch{N}`` = 檔名
  ``ch{N}.nlp.json`` 去尾綴）。
- **輸出用 ``Text()`` 關閉 Rich markup 解讀**（P2-9 既有契約——tok 動態值
  可能含 ``[``/``]`` 等 markup 字元）。
- 無 sidecar → yellow `無 NLP sidecar。先運行 prepare --nlp。` + Exit 1；
  store 不存在 → yellow `尚無進度。` + Exit 1。
- ``_API_CHECK_EXEMPT_COMMANDS`` 加入 ``"nlp-util"``（純本地命令不需 LLM
  憑證，與 status/report 同類）。

**4. Validation & Error Matrix**：

| 條件 | 行為 |
|---|---|
| ``$BOOK`` = 資料夾路徑（非源檔） | ``_require_input_file`` 報 `输入文件不存在`（Exit 1）——**不為資料夾開 isdir 特例分支** |
| 無 ``--pul`` | yellow 提示 + Exit 1 |
| store 不存在 | yellow `尚無進度` + Exit 1 |
| 零 sidecar | yellow `無 NLP sidecar` + Exit 1 |
| ``pos[i]=="PUL"`` 但 ``i >= len(tok)`` | 跳過（不 IndexError） |
| 正常 | 逐行 ``ch{N}: {tok}``，無 summary |

**5. Good/Base/Bad Cases**：
- Good：`trans-novel nlp-util <EPUB> --pul` → 全書 1741 行 PUL token（實錘
  《全裸ハーレム下》：ch0 首筆 `（`，ch1 首筆 `【` = ``segments[0].pos[0]=="PUL"``
  ``tok[0]=="【"``，與 JSON 手動掃描總數一致）。
- Base：`--pul` 省略 → 提示需指定篩選；空 sidecar 書 → 提示先跑 prepare --nlp。
- Bad：`$BOOK` 給 state 資料夾名 → `输入文件不存在`（書參數契約，非資料夾）。

**6. Tests Required**：命令為診斷工具，驗證 = 實錘對照（JSON 手動掃描 PUL
token 總數 == 命令輸出行數）+ ruff。暫無單測（無新邏輯層，純 CLI 殼）。

**7. Wrong vs Correct**：

```python
# Wrong：為資料夾路徑開 isdir 特例分支（主上駁回——書參數語意被破壞）
if os.path.isdir(input):
    store = RunStore(os.path.abspath(input), create=False)
else:
    store = _runstore_for(config, input)

# Correct：一律書參數（與 status 一致），資料夾名自然報「輸入檔不存在」
store = _runstore_for(config, input)
```

## 契約 4：POS 修正通道 = corrections（保持 v12）
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3——LLM 全書自動修正需現標注
  == from 才套用，防同詞異義誤改）。

## 契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind [REDESIGN]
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
- **`kind` 欄位移除**（頂層 key 當 hint）。

> **主上原話 verbatim（why kind 欄位 / keep only one——結構 B 直接出處，SSOT =
> master-quotes §5，HANDOFF_0813_1708 §1.7/§1.8）**：
> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

**kind 欄位演進表（v12 曾解決單檔合一 → REDESIGN 使其多餘 → 移除代價）**：

| 階段 | kind 的意義 | 為何存在 / 為何移除 |
|---|---|---|
| v9（雙檔） | 無 kind（pos.json / ner.json 分檔） | POS/NER 各一檔，無需區分 |
| v12（單檔合一） | `kind: pos \| ner` 區分同檔內 POS/NER 條目 | 主上定案 A「corrections.json 單檔合一」→ 需 kind 標明條目通道 |
| REDESIGN（結構 B） | **移除**，改頂層 `pos` + `ner_dict_tags` key | 主上「why kind 欄位? keep pos / ner key as hint?」——頂層 key 即通道 hint，kind 變冗餘 |

- **移除代價**：結構 B 引入，任何舊 v12 檔（帶 `kind`/`entries`）需 migration
  （契約 5.1：fail-fast + 落清單 + T06 重建）；`pos`/`ner_dict_tags` 各自語意
  自明（POS 走 overlay、NER 走 dict_tags），不再需要 kind 當切換鍵。
- **勿重新引入 `kind`**：加回 = v12 語復辟，且 `_CORRECTIONS_KEYS`（ledger.py）
  會拒絕多餘 key。

### 圖 2R：corrections.json 現行契約（結構 B，REDESIGN 2026-08-13）[CURRENT]

> 與上方「圖 2」（v12 historical snapshot，DEPRECATED）**兩代 schema 分開**，
> 讀者不得混看。本圖 = 現行 SSOT。`pos` 條目 + `ner_dict_tags` 頂層 key 取代
> v12 `entries 帶 kind`；不含 `kind`、不含 `schema_version`。

`state/<book>/nlp/corrections.json`（結構 B，on-disk JSON）：

```json
{"revision": 7,
 "refined": {"3": {"revision": 7, "source_digest": "...", "updated_at": "..."}},
 "pos": [
   {"target": "ペニス", "to": "NR", "from": "NN",
    "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
    "scope": "global", "confidence": 0.97,
    "comment": "專名（器官），pos 應為 NR",
    "source": "prepare-nlp|review-nlp", "updated_at": "..."}],
 "ner_dict_tags": [
   {"tokens": ["前詞1", "前詞2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]}]}
```

| 欄位 | 語意 |
|---|---|
| `revision` | 每次寫入 +1；overlay 重跑判斷 + 收斂判斷 |
| `refined` | per-chapter refine provenance（revision/**source_digest**/updated_at），refine 層冪等判斷用——**P1-2：source_digest 全匹配才視為已 refined**；源文變更（digest 變）或缺 digest 的舊 record → 未 refined → LLM refine 重跑 |
| `pos` | **POS 修正條目陣列**（overlay 消費）：`target`/`to`/`from`/`occurrences`/`scope`/`confidence`/`comment`/`source`/`updated_at`——保留 `from`（from-match 防錯位，Oracle #3）、`scope`（global\|local）、`confidence`（provenance，Oracle #1）|
| `ner_dict_tags` | **NER dict_tags on-disk 表示（list-of-objects）**：每條 `{tokens:[...], tags:[...]}`。**API 層 tuple dict 表示（HanLP `dict_tags`）見契約 3**——`{('前詞1','前詞2','秀一くん'): ('O','O','S-PERSON')}`；load 時轉 tuple dict 供 HanLP 注入（T06 職責）。不含 `kind`、無 `from`、無 `confidence`/`scope` 語意 |

**套用規則**（prepare-nlp 與 review-nlp 共用，全自動 C5）：
- **POS**：confidence ≥ 門檻（config `confidence_upper` 或 `--confidence` 覆蓋）→ 寫
  corrections `pos` 條目（upsert，revision+1；**同 `(target, scope, occurrence)`
  衝突** → 高 confidence 勝，低者記 comment）；confidence < 門檻 → 留 corrections
  帶 key，**不套用**（`--show-low` 掃 `pos`，C6）；scope=local → 僅列舉 occurrence 套用。
- **NER**：全注入無門檻——`ner_dict_tags` 是等長 tuple 映射（load 轉 tuple dict），
  prepare-nlp 重跑注入 MTL ner task（契約 3）；無 confidence/scope 過濾。
- **load_corrections 嚴格校驗（P1-5，結構 B）**：對已存在檔一次驗證
  **`revision` / `refined` / `pos` / `ner_dict_tags`** 型別，任一不符立即
  `ValueError("invalid_corrections:<reason>")`，**不做 setdefault 寬容補值**
  （此檔是主上人工續修入口，隱性型別漂移會延遲到 overlay 才炸）。
  **結構 B 不含 `schema_version`**——v12 的 `schema_version / entries` 校驗語
  DEPRECATED（見圖 2）。

### 契約 5.1：Legacy NER migration flow（[REDESIGN 2026-08-13 主上裁示]）

> ⚠ **共享 migration decision record（高熵契約）**：本段與 `glossary-guidelines.md`
> §6.2.1、`T05 prd.md`、`T06 prd.md`、`meta design.md` **共用同一份 migration
> 決策表**——主上原話 + P0-2 審查 → 否決自動猜 → T05/T06 分工 → 資料不丟代價。
> **不得各自壓縮成單行結論**（主上 2026-08-13 元指令）。任何一檔改 migration
> policy，四檔同步。

> **來源**：審查報告 P0-2 / P1-7（`08-11-T05-nlp-lexicon/research/
> review-2026-08-13-prd-design.md`）+ 主上 2026-08-13 定案。舊 `entries`
> 帶 `kind=ner`（v12）缺 N-gram context，T05 無法安全轉成新 `ner_dict_tags`
> ——需 `2 prefix + target` N-gram（契約 3）。**此流程取代「轉為或捨棄」類
> 未定規則**。

**主上反空想裁示原話（SSOT = master-quotes §9，msg_ff99ee038，2026-08-13 13:36）**：

> 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你掰
> 出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出來，
> 我才決定。」

**決策鏈（P0-2 審查 → 否決自動猜 → 分工 → 代價）**：
1. **P0-2 審查**：舊 `entries`（`kind=ner`）缺 N-gram 上下文，無法安全轉新
   `ner_dict_tags`（需 `2 prefix + target` N-gram）。
2. **否決自動猜 N-gram**：缺 sidecar 出處時猜 = 空想，違反「不該相信你們的空想」
   ——否決。代價：fail-fast 報錯 `invalid_corrections:
   legacy_entries_requires_manual_migration`。
3. **否決「或捨棄」**：資料不丟——否決捨棄。代價：migration 需 T06
   sidecar-assisted 人工 review，非全自動。
4. **T05/T06 分工**：T05 = 資料層（fail-fast + 落清單，無 sidecar 讀取能力，不能
   重建 N-gram）；T06 = 命令層（讀清單 + sidecar 重建 + 人工 review + 寫入）。

**資料不丟的理由**：舊 NER 修正代表主上/LLM 已投入的校正（revision/provenance），
捨棄 = 主上續修成果遺失（違反 §1 價值排序「主上續修 100 分」）；故先落遷移清單
`state/<book>/nlp/legacy_ner_migration.json`，T06 再以 sidecar 重建，任何時刻
資料可追溯。

```
T05 load：遇舊 corrections.json（`entries` 帶 `kind=ner`）
  │
  ├─ 判據：結構 B 無 `entries`/`kind`（契約 5）；舊 v12 檔含 `entries` 帶 `kind`
  │
  ├─ 1. fail-fast 報錯：invalid_corrections:legacy_entries_requires_manual_migration
  │     └─ 不自動猜 N-gram（舊 entry 缺 N-gram 上下文，無法安全轉換）
  │
  ├─ 2. 舊 `entries` 落成遷移清單 state/<book>/nlp/legacy_ner_migration.json
  │     └─ 每條含 chapter / text_index / segment_index / token 出處（雙 key 與
  │        SegmentRef 同構）——資料不丟、不「或捨棄」
  │
  ▼
T06（命令層，能讀 sidecar）：讀遷移清單 + sidecar
  │
  ├─ 1. 在 occurrences 位置重建 2 prefix + target N-gram
  │     └─ 出處 = sidecar raw token 序（契約 3 帶前後文避免同詞異義誤覆寫）
  │
  ├─ 2. 產候選 ner_dict_tags → 人工 review
  │
  └─ 3. review 通過 → 寫入 corrections `ner_dict_tags`（結構 B，契約 5）
```

- **禁止**：任何**無 sidecar 出處**的自動 N-gram 轉換；「或捨棄」舊 NER 修正
  （資料不丟，先落遷移清單）。
- **職責分層**：T05 = 資料層（fail-fast + 落清單，migration 不在此）；T06 =
  命令層（讀清單 + sidecar 重建 N-gram + 人工 review + 寫入）。migration 執行
  權在 T06，不在 T05。


## 契約 6：失效機制 = nlp_digest per stance（翻譯輸入戳記，N = 前文譯文窗口）[REDESIGN]

> **N 值演進鏈（三階段裁示，勿只留最新版）**：① 初議 -N..+N（主上：「yes
> nlp_digest should include -N + target_stance + +N stances NLP output?」，
> 0813_1708 §1.5）→ ② 改議只 +N（「2. Yes, but I changed my mind, only +N,
> no -N.」——digest[i] 蓋 [i-N..i]）→ ③ 定案直接用 `pipeline.rolling_context_segments`
> （「No `retranslate_context_sentences` config, use `rolling_context_segments`
> config instead」，0813_1808 §1 裁示 2）。③ 因果：舊 N=2（新增 key）< 前文譯文
> 窗口 6 → 語境不閉合；用既有 `pipeline.rolling_context_segments` → digest 窗口
> 與 translator 前文譯文窗口同一個 N → 語境閉合，不需新增 config key。nlp_digest
> = 翻譯輸入戳記（裁示 3：「Fix and make sure nlp_digest 是「翻譯輸入戳記」」）。
> [出處：master-quotes.md §7/§8]

- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = config `pipeline.rolling_context_segments`（既有 config，預設 6；
  `trans_novel/config.py` **不新增** `nlp.retranslate_context_sentences`，
  主上裁示 2026-08-13）。**nlp_digest = 翻譯輸入戳記**：digest 蓋「該句翻譯時
  LLM 實際看到的輸入」（analyzer_id + overlay 後標注窗口），窗口 = 前文譯文
  窗口 → 語境閉合。
- 改 NER dict → **analyzer_id 的 dict 段變（契約 3）→ sidecar 重標註 → NER 變
  → digest 變**；改 POS corrections → overlay 變 → digest 變 → **失效範圍 =
  k..k+N**（自己 + 後 N 句；前文譯文含改句的新譯文，前面譯句不受影響）。
- 落點 chapters `segments[].meta.nlp_digest`（**譯文側戳記**，非 nlp sidecar）。
- skip 判定擴展（orchestrator:1452 現行判定）：`target 非空 AND
  nlp_digest == 重算值` → 保留；不符 → 重譯窗口 k..k+N。
- 舊 chapters 無 digest → 視失效重譯一次（遷移）。
- **避免全書重翻**（主上核心約束）：只重譯失效窗口，其餘原樣。
- `content_digest`（runstore.py:52-76 review/polish 新鮮度）**不受影響**（欄位
  在 meta，payload 不變）。

**owner / status / 驗收矩陣（防未來 AI 誤判「誰做完了」，勿當整包 DONE）**：

| 元件 | owner | status | 驗收 |
|---|---|---|---|
| `nlp_digest` 機制（digest 計算 + 失效語意 + N = rolling_context_segments） | T04 | **DONE**（SSOT = T04 prd「REDESIGN 定稿」段） | digest = 翻譯輸入戳記；窗口 = `pipeline.rolling_context_segments`（既有 config，不新增 key） |
| `dict identity` seam（hash 手動白名單 + corrections `ner_dict_tags` → 併入 `analyzer_id` 複合身分） | T06 | **DONE（dict identity seam 主體，2026-08-14）**：`_resolve_ner_dict_state(store)` 唯一注入 API 已落地（corrections `ner_dict_tags` list-of-objects → tuple dict + canonical sort → sha256 identity；空 dict → `("", "")` byte 相同）；四 consumer 已接同一 `dict_identity`——① `_run_nlp_annotate` 建 runner（`HanLPRunner(..., dict_identity=, dict_tags=)`）② `_load_lexical_evidence` ③ `_nlp_digest_map` ④ `_load_overlay_annotations`（T09 標注通道）；runner `_ensure_pipe` cache key 含 `|dict:<identity>` 段 + `_inject_dict_tags` 注入 `pipe.tasks["ner/..."].dict_tags`；seam test `test_dict_augmented_sidecar_consumed_after_t06_wiring` 閉合。**Legacy NER migration（契約 5.1）DONE（2026-08-14）**：`trans_novel/nlp/migration.py`（讀 `legacy_ner_migration.json` `{"entries":[...]}` → 讀 sidecar `ch{N}.nlp.json` → 以 `index` **值**配對 segments（禁數組位置）→ 在 occurrence token 位置以 sidecar token 序重建 N-gram（**2 prefix + target**，不足則 **target + 2 suffix**；兩側皆不足 → fail-fast，不做 target-only 兜底——防同詞異義全書誤覆寫）→ 產 BMESO 候選（單 token `S-<label>`、多 token `B/I/E`、context `O`）→ 候選檔供人工 review（寫入 `ner_dict_tags` 前必須 review，不自動落盤）；無 sidecar 出處的 entry → fail-fast `invalid_corrections:legacy_entries_requires_manual_migration`；`merge_candidates` 經 `upsert_ner_dict_tag`（written → revision+1；conflict 保留既有）。測試 `tests/test_nlp_migration.py` 34 例 TDD（fixtures 構造 sidecar + 清單）。**CLI stage/apply 接線（review-nlp 命令）未含在本次落地**——library（`build_candidates`/`write_candidates`/`merge_candidates`）已備，CLI wiring 屬後續行為不變重構（Oracle 2026-08-14 審查 P1，處置：不阻塞 migration 落地）。**⚠️ 本列舊語（2026-08-14 記載）含 `ner_dict_tags.manual.json` manual-over-generated——DEPRECATED by Q7-B/Q9（2026-08-15/16 主上裁示）**：現行注入 API = `resolve_dict_state(corrections_path, run_dir)` 回 4-tuple，**只讀 `nlp_dict.manual.json` 的 `ner/tok/pos` 三通道**（`run_dir` = 書根目錄，2026-08-17 遷移）；舊 `ner_dict_tags.manual.json` **不讀、不遷移**（殘留亦被忽略，主上原話：「我沒有要 併讀/遷移 呀? 我不是叫你直接刪嗎?」，master-quotes §14）；真書舊檔已刪，代價 = 「小熙/的/白领男 → S-PERSON」一筆丟失。本列 legacy migration 敘述保留為決策軌跡，不得作現行實作依據 | 注入 `pipe.tasks["ner/..."].dict_tags`；dict 變 → analyzer_id 變 → sidecar 重標註 → digest 變 → 重譯窗口 |
| `nlp_digest` 對接（skip 判定擴展 orchestrator:1452 + translator 吃 sidecar/POS overlay） | T09 | **TODO** | `target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口 k..k+N |

- **N 三階段演進保留（勿只留最新版）**：① 初議 -N..+N → ② 改議只 +N → ③ 定案用
  既有 `rolling_context_segments`（見上 blockquote，master-quotes §7/§8）。讀者
  不得把 ③ 當唯一真相而抹掉 ①② 決策軌跡。

## 契約 7：EOS 降級 + 語義擴散不可得
- 段已≈句 → EOS 降為「長段細分」可選優化（非核心，不綁首版）。
- 語義擴散工具：HanLP 2.1.3 **無 ja 語義模型**（實測 introspect：SDP zh/en
  only、coref 模組不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散
  不可行，**N 窗口 config（`pipeline.rolling_context_segments`）取代**
  （主上接受）。

## REDESIGN 影響面（跨任務）
- T03/T05：corrections 結構 `kind` → `pos`/`ner_dict_tags` 頂層 key；NER 移出 overlay。
- T06：NER dict_tags 注入端實作（手動白名單 + corrections ner_dict_tags → MTL ner task）。
- T08：review-nlp 修 NER → 產 `ner_dict_tags`（dict_tags 形式）。
- T09：translator 吃 sidecar（NER 已 dict 修正）+ POS overlay → nlp_digest 接線 + skip 判定。

---

# v12（DEPRECATED by REDESIGN 部分，2026-08-13）流程

## 圖 1：標注修正閉環（一輪，v12）

```
┌──────────────────────────────────────────────────────────────┐
│              NLP 標注修正閉環（一輪）                           │
└──────────────────────────────────────────────────────────────┘

  [A] prepare-nlp <book> [--confidence X]     HanLP tok/pos/ner（現有 runner 不改）
      │   1. LLM 全書自動修正 POS（kind=pos，tier=config refine_tier）
      │   2. 套用規則：conf ≥ 門檻 → 寫 corrections；< 門檻 → 留 corrections 帶 key
      │   （不 overlay 寫回 sidecar；sidecar 只讀 raw）
      ▼
  nlp/ch{N}.nlp.json (sidecar，V1，只讀 raw)   ◄── corrections.json（SSOT，單檔合一）
      │                                          nlp/corrections.json（POS+NER 帶 kind）
      ▼
  [B] translate <book>                      overlay 即時純函數套用（不落盤）
      │   → translator prompt 加 $nlp_annotations 區塊（直接吃標注，T09 接線）
      ▼
  ZH 譯文 ──► 主上檢視（C3：唯一人工回饋通道）
      │
      ├─ 譯文對 ──► 收斂（停）
      │
      └─ 發現錯（源文標注錯 → 譯錯）
          ▼
  [C] review-nlp <book> [--chapter N] [--sentence S] [--paragraph P]
                        [--confidence X] [--show-low]
      │   1. 範圍內 LLM refine POS+NER（kinds=pos+ner）
      │   2. 套用規則 → corrections revision+1（只寫 corrections，不碰 sidecar/chapters）
      │   3. 印 diff（from→to + confidence + comment + occurrence）
      ▼
  [D] translate <book>                      重譯 → 回主上檢視
      │
      └─► 一輪後無新修正（revision 無變化）→ 收斂（停）
```

## 圖 2：corrections.json 資料契約（v12 historical snapshot，DEPRECATED by REDESIGN 2026-08-13）

> **本圖為 v12 historical snapshot——只描述 v12 舊 schema，非現行契約**。
> `entries` 帶 `kind`、NER 走 corrections overlay。**現行結構 B 見上方
> 「REDESIGN」段的「圖 2R」**。REDESIGN 改為結構 B——頂層 `pos` +
> `ner_dict_tags` 取代 `kind`；**NER 移出 overlay**（改走 HanLP `dict_tags`，
> 直接落 sidecar，不再經 corrections entries）。POS 仍走 overlay 消費端
> 純函數。`ner_dict_tags` 為 dict_tags 形狀（N-gram tuple key + BMESO tuple
> value），非 entries 條目。**同一 JSON 範例不混兩代 schema**：本圖僅展示
> v12 `entries` 帶 `kind` 形式；結構 B 的 pos/ner_dict_tags 例見圖 2R。

`state/<book>/nlp/corrections.json`（**v12 單檔合一**，POS+NER 靠 `kind` 區分；取代 v9 的 pos.json/ner.json 雙檔。**本行亦為 v12 歷史描述，現行結構 B 見圖 2R**）：

```json
{"schema_version": 1, "revision": 7,
 "refined": {"3": {"kinds": ["pos"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
 "entries": [
  {"kind": "pos", "target": "ペニス", "to": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."},
  {"kind": "ner", "target": "東京大学", "to": "ORGANIZATION", "from": "LOCATION",
   "occurrences": [{"chapter": 3, "text_index": 4, "segment_index": 4, "token": 1}],
   "scope": "local", "confidence": 0.88,
   "comment": "機構名", "source": "review-nlp", "updated_at": "..."}]}
```

| 欄位 | 語意 |
|---|---|
| `kind` | `pos` \| `ner`（**v12 合一關鍵**：POS+NER 同檔，靠 kind 區分）|
| `occurrences` | **chapter/text_index/segment_index/token 四元定位**（雙 key，與 SegmentRef 同構）；**from-match 驗證**（現標注 == from 才套用，防錯位，Oracle #3；**P1-1：pos 與 ner 的 from 皆必填**——NER 只能改既有 span 型別，from:null 由 RefineOutputError 拒絕）|
| `scope` | `global`（全書一致，T06 升 dict_tags 投影）/ `local`（僅列舉 occurrence）|
| `confidence` / `from` / `to` / `comment` / `source` / `updated_at` | provenance（Oracle #1：不寫 sidecar，V1 不遷移）|
| `revision` | 每次寫入 +1；overlay 重跑判斷 + 收斂判斷（一輪無新修正）|
| `refined` | per-chapter refine provenance（kinds/revision/**source_digest**/updated_at），refine 層冪等判斷用——**P1-2：kinds + source_digest 全匹配才視為已 refined**；源文變更（digest 變）或缺 digest 的舊 record → 未 refined → LLM refine 重跑 |

**套用規則**（prepare-nlp 與 review-nlp 共用，全自動 C5）：
- confidence ≥ 門檻（config `confidence_upper` 或 `--confidence` 覆蓋）→ 寫
  corrections（upsert，revision+1；同 target+kind+occurrence 衝突 → 高 confidence 勝，
  低者記 comment）
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 可掃，C6）
- scope=global 且無歧義 → 全域條目（T06 生成 dict_tags 投影，見
  「T06 dict_tags 投影契約」）；scope=local → 僅列舉 occurrence 套用

### T06 dict_tags 投影契約（主上 2026-08-12 定案：NER 用 BMESO + N-gram key）

> 主上定案（2026-08-12）：「I want NER's dict_tags with BMESO 標注集……
> dict_tags 是 N-gram to target NER，better **2 prefix + target NER** 或
> **target NER + 2 suffix**」。證據：HanLP `Tagger.dict_tags` setter
> （tagger.py:205-225，key 支援 str 或 tuple、value 支援 str 或等長 tuple）、
> `TupleTrieDict.parse_longest`（dictionary.py，trie 連續 n-gram 最長前綴
> 匹配）、demo_ner_dict.py / ner_stl.ipynb cell 9。

- **key**：`tuple[str, ...]`（分詞後 token 序列；trie 匹配要求連續相鄰才命中；
  單 token 亦可為 `str`）。
- **value**：與 key 等長的 tag tuple，每 token 一 tag。**NER 用 BMESO 標注集**
  （Begin/Middle/End/Single/Outside；HanLP 內部稱 IOBES，等價）——單 token
  實體標 `S-{TYPE}`、非實體標 `O`、多 token 實體才用 `B/I/E` 拆分。
- **主上建議 key 形狀（二選一，T06 定案）**：
  - **2 prefix + target**：`{('前詞1', '前詞2', '實體詞'): ('O', 'O', 'S-TYPE')}`
  - **target + 2 suffix**：`{('實體詞', '後詞1', '後詞2'): ('S-TYPE', 'O', 'O')}`
  - 帶前後文是為避免同詞異義（target 單詞在全書其他位置被誤覆寫）。
- **label 來源與 from 的用法**：corrections ner 條目的 `to` 為 msra span
  label（PERSON/LOCATION/ORGANIZATION/...），投影時轉 BMESO `S-{to}`（或
  多 token 時 B/I/E 拆分）。**投影不需要 `from`**——`from`（現標注）的
  from-match 驗證已在 apply_fixes/overlay 完成；dict_tags 是注入建議，HanLP
  只按 n-gram 匹配覆蓋，無 from-match 概念。POS 投影 value 直接用 pos tag
  （無 BMESO；`{('詞1','詞2'): ('tag1','tag2')}`）。
- **來源條目**：scope=global 且 confidence ≥ threshold（與 overlay 同一門檻
  語意）；local 不入投影；同 target 多條保留首見（確定性）。

## 圖 3：prepare-nlp 內部流程（activity，v12）

```
prepare-nlp <book> [--confidence X]
│
├─ 1. 逐章 HanLP tok/pos/ner（現有 runner 邏輯不改，runner.py:141-178）
│     │   → 寫 sidecar（**只讀 raw baseline**，V1，不覆寫）
│
├─ 2. LLM 修正 pass（全書，per chapter batch，kinds=["pos"]）
│     │   輸入 = source text + HanLP pos/ner + tok + tagset 白名單（CTB/npcmj）
│     │   輸出（JSON schema，_ask_json 失敗回退不中斷）：
│     │   {fixes:[{kind,target,from,to,occurrences[],scope,comment,confidence}]}
│
├─ 3. 套用規則（見圖 2）→ 寫 corrections.json（T05 模組 upsert，revision+1）
│     │   （**不 overlay 寫回 sidecar**；overlay 由 translate 消費端即時純函數套用）
│
└─ 4. 冪等（兩層，Oracle review 2026-08-12）：HanLP 層 digest 未變 → 跳過
        重標註；**LLM refine 層以 corrections `refined[chapter]` 判斷——**
        **P1-2：kinds + source_digest 全匹配才視為已 refined**（digest 由
        sidecar 讀取；源文變更 → HanLP 重跑 sidecar → digest 變 → 舊 record
        不匹配 → LLM refine 重跑；缺 digest 的舊 record 亦視為未 refined）。
        既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass。
```

## 圖 4：review-nlp 內部流程（activity，v12）

```
review-nlp <book> [--chapter N] [--sentence S] [--paragraph P]
                  [--confidence X] [--show-low]
│
├─ 0. --show-low → 掃 corrections.json：列 confidence < 門檻條目（COMMENT 機制，C6）
│      （不寫 sidecar；sidecar 維持 V1 schema 只讀）
│
├─ 1. 範圍解析（可組合，缺省全書）：
│     ├─ --chapter N：單章
│     ├─ --sentence S：單句（segment_ref ch{N}:text{M}:seg{K}，SegmentRef.ref）
│     └─ --paragraph P：章內 text_segments 連續塊（_pack_contiguous L2929）
│            （字數/token 打包 chunk，**非源文自然段**；不得用作 reflow `<p>`，
│            見 layout-clues-reflow.md L1——重排 `<p>` 來源是空行分隔真自然段）
│
├─ 2. 載入範圍 chapters + sidecar（raw，只讀）→ LLM refine（kinds=["pos","ner"]）
│     └─ --confidence X 覆蓋 config 門檻（主上規格 arg to override）
│
├─ 3. apply_fixes（套用規則見圖 2）→ corrections.json revision+1
│     （**只寫 corrections，不碰 sidecar、不碰 chapters**）
│
└─ 4. 印 diff：from → to + confidence + comment + occurrence
      （無翻譯 gate；不審譯文 C4；無 shadow overlay）
```

## 圖 5：translate 吃標注（定案 B，v12）

```
prepare-nlp / review-nlp → corrections.json（修正 SSOT）
        ▼
translate <book>：orchestrator 翻譯步驟載入 sidecar raw + corrections
        ▼
apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)
        │   ← 消費端即時純函數（v12：不落盤、不寫 sidecar；sidecar 只讀 raw）
        ▼
translator._call_batch(..., nlp_annotations)   ← 新參數
        │   user prompt：$nlp_annotations 區塊
        │     （【專有名詞對照表】後、【前文譯文】前，prompts.py:10 排列）
        │   system：標注是理解輔助；與語境衝突以語境為準，不機械照搬
        ▼
無 sidecar / 標注缺失 → nlp_annotations=None → 原路退化（向後相容，
既有 translator 測試不破；對齊保證等長數組 + 逐段兜底不變）
```

> **> 實作/測試屬 T09（08-12-translator-nlp-consume）**：`apply_pos_ner_overlay`
> 純函數已在 T03 落地（含 threshold kwarg）；orchestrator 接線與 translator
> prompt 區塊由 T09 承擔。

## 圖 6：模組與資料契約（component，v12）

```
cli.py
├─ prepare-nlp ────────► orchestrator（LLM 修正 pass + 套用規則）
│                         ├─ nlp/ledger.py      （corrections 資料層：load/upsert/revision/low-conf/投影）
│                         ├─ nlp/refine.py      （PosNerRefiner + apply_fixes + apply_pos_ner_overlay 純函數）
│                         ├─ nlp/runner.py      （現有，不改；sidecar 唯一寫入者）
│                         └─ pipeline/runstore.py（sidecar 校驗/寫入）
├─ review-nlp ─────────► nlp/refine.py          （範圍 refine + --show-low + diff；只寫 corrections）
└─ translate ──────────► assemble/translator.py （nlp_annotations 參數 + prompt 區塊；T09 接線）

資料契約：
  nlp/corrections.json            ← corrections SSOT（單檔，POS+NER 帶 kind；revision/occurrences/confidence/refined）
                                    [DEPRECATED by REDESIGN（2026-08-13）：結構 B，`pos` + `ner_dict_tags` 頂層 key 取代 `kind`，見 REDESIGN·契約 5]
  nlp/ch{N}.nlp.json              ← sidecar（V1 raw baseline，只讀；寫入者僅 HanLP runner）
  glossary.db                     ← SSOT（corrections 不觸；只由 extractor/refine/resolve/seed 寫入）
```

## 不變契約（v12，與 REDESIGN 相容者保持）

> REDESIGN（2026-08-13）後：corrections 仍為修正 SSOT、sidecar 仍只讀 raw
> （寫入者僅 HanLP runner）、POS 仍走 overlay 消費端純函數——下表不衝突處
> **保持有效**；NER 已改走 dict_tags（非 overlay）、corrections 結構改 B，見
> 上方 REDESIGN 段。

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | corrections 不觸 glossary store |
| **corrections.json 是修正 SSOT** | sidecar 是 raw 衍生；overlay 不落盤（消費端即時純函數）|
| **sidecar 只讀** | 寫入者僅 HanLP runner；apply_fixes / overlay / review-nlp 不得寫 |
| translator 對齊保證 | 等長數組 + 逐段兜底不破（translator.py:61-64,107-123）|
| 無 sidecar 退化 | nlp_annotations=None → 既有 translator 測試不破 |
| sidecar V1 schema 不遷移 | confidence/provenance 留 corrections，不寫 sidecar |
| Agent 契約 | _ask_json 失敗回退、stage 自動 |
| 冪等 | HanLP 層：sidecar digest 未變 → 跳過重標註；**LLM refine 層：corrections `refined[chapter]`（kinds + source_digest 全匹配，P1-2）——源文變更 → digest 變 → 重跑；缺 digest 舊 record → 重跑**（ledger.is_refined）；`--force` 強制重跑 refine（P1-3）|
| 字典 key 正規化 | 與 glossary matcher 同（NFKC+casefold）|

## 收斂準則（v12）

- 主上確認譯文正確 → 停；
- 一輪 review-nlp 後無新修正（corrections revision 無變化）→ 停（標注已穩）；
- 同 target+occurrence 連續 2 輪修正建議相同但主上仍不滿意 → 停，主上人工裁定。

---

# 附：已定型 sidecar 契約（r18-resume-nlp，2026-08-11 落地）[定]

> **版本狀態（T05 落地後，2026-08-13）**：v12 CURRENT 之上，T05 簡化已
> 落地（schema_version / source_lang 移除 + index 同構）；v9/v10 設計見
> Appendix A（DEPRECATED，不刪決策軌跡）。**本段 T05 內容原為 low-entropy
> 結論標記，主上 2026-08-13 批評「You always summary my context into low
> entropy text. you bad always.」後，按 08-12-spec-prd-rewrite-v13 七層
> 骨架重寫為完整決策軌跡**——讀者必須看到主上原話、否決了什麼、代價，
> 而非只剩一行契約。

`nlp/ch{N}.nlp.json` 結構（寫入方 prepare-nlp / `prepare --nlp` 共用；`nlp-sentence-split` / `nlp-config-params` 在此契約上演進）：

| 欄位 | 值 | 說明 |
|---|---|---|
| ~~`schema_version`~~ | ~~`1`（`NLP_SCHEMA_VERSION`）~~ | **已移除（T05，2026-08-13，主上裁示）[定]**。**主上原話：「不要 json schema version」。** 軌跡：v9 曾維持 V1 不遷移（記錄見 ledger）→ v12 主上定案「V1 不遷移」（confidence/provenance 留 corrections，sidecar 是只讀 raw baseline，見下方 v12 補充）→ `schema_version` 成為**零讀者欄位**——它只承諾「契約版本」，但契約已定死不再演進，讀者無從使用。**被否決選項**：a) **保留**——零成本但繼續寫無用欄位，每次改 sidecar 都要想「要不要 bump」；b) **bump V2** 表示「契約改了」——否決：v12 明確「不遷移」，bump V2 製造「新版契約」假象，誤導讀者以為 sidecar 會演進（**修正狀態**演進全走 corrections.json；相容的 raw 投影欄位如 T04 可選 `sentences` 可由 runner 新增、失效語意由 analyzer_id 複合身分承擔——見下）；c) 換其他版本欄位——與 a/b 同病，版本號機制本身是問題。**代價：Rerun 不影響**——validator 不再查此欄位（runstore.py:311-348，校驗僅 source_digest + analyzer_id，:344-347），含舊欄位的既有檔仍判有效、不觸發重跑。落地：runner.py:337-341（docstring）、:371-379（寫入 payload 已無此欄位）；`NLP_SCHEMA_VERSION` 常數無其他讀者，一併刪除。 |
| `source_digest` | source-only SHA-256 | `source_chapter_digest(chapter)`（runstore.py:34-49）：payload 固定 `(chapter.index, text_index, segment.index, segment.source)`，**不含譯文**；源文改邊界/重排即變。**T05（2026-08-13）[定]：digest 逐 byte 不變**——runner 改遍歷全量 `chapter.segments`（runner.py:362）後，**text_index 語意維持 text_segments 過濾後序**（空段不佔 text_index），與 index 同構契約正交（見下方）。**推理（對抗性審查結論，design.md §2）**：digest payload 以 `segment.index` + `segment.source` 標識每一非空段，改遍歷不改變任何 segment 的（index, source）對 → 同一章計算結果**逐 byte 不變** → 既有 sidecar 不失效、不觸發全書重標註（Rerun 不影響）。**被否決選項**：text_index 改為全量序（含空段）——否決：digest 是「源文變更偵測」不是「結構描述」，改語意 = 既有 sidecar 全數判無效重跑，違反 Rerun 不影響硬約束，且無消費者依賴「digest 含空段」。 |
| `analyzer_id` | 模型註冊名（`HanLPRunner.analyzer_id` = `model_name`） | 分析器身分軸；模型切換後舊標註視為過期。**`model` 欄位已移除**（零讀者，與 analyzer_id 重複）。**T04（2026-08-13）：複合格式，四種狀態**（**DEPRECATED by 架構 C，2026-08-15——四態為歷史基底，現行五態見下方**）——① `"<mtl>"`（EOS 停用、dict 空）；② `"<mtl>|eos:<eos_model>"`（EOS 啟用）；③ `"<mtl>|dict:<dict_identity>"`（NER dict 非空，契約 3 A 案）；④ `"<mtl>|eos:<eos_model>|dict:<dict_identity>"`（EOS + dict 並存）。**CURRENT 五態（2026-08-15 架構 C）**——① `"<mtl>"`（EOS 停用、dict 空、MTL 整包）；② +`eos:<eos_model>`；③ +`dict:<dict_identity>`；④ 並存；⑤ **`phase:<tok>|<pos>|<ner>[|eos:...][|dict:...]`**（per-phase 模型，缺省 phase 以 `-` 表示；全 null per-phase dict → 維持 MTL 格式與 legacy byte 相同；格式 SSOT =「架構 C 模型層」段）。**向後相容**：空 dict / EOS 停用 → 對應段缺省，① 與舊格式 byte 相同（既有 sidecar 不因此失效）。任一維度變（EOS / dict / per-phase 模型）→ analyzer_id 變 → 舊 sidecar 判無效重跑。dict identity = hash(三通道白名單 `nlp_dict.manual.json` + corrections `ner_dict_tags` revision/內容)，由 `resolve_dict_state` 計算（契約 3 + 架構 C） |
| `segments[].sentences` | **可選欄位**（T04 新增，2026-08-13；**三態分流 2026-08-17 主上裁示**） | 該 segment source 的句界細分。**三態分流（2026-08-17）**：① EOS 模型模式（`token_eos: yes` 全語言、`auto` 僅 zh/en）→ HanLP `UD_CTB_EOS_MUL` 句界（`"".join(sentences) == source` **才寫入**，載入/預測失敗降級**缺省**）；② regex 模式（`no` 全語言、`auto` 僅 ja）→ repo `_SENT_SPLIT`（ingest/segmenter.py SSOT，lookbehind 切在句末標點後）→ **非空段必產**（join == source 天然成立，無需保真檢查；空段/空白段回 `{}` 缺省同契約）；③ `token_mtl: no` → 不產。**D4 補查（2026-08-17）**：regex 模式 sidecar 有效但任一段（非空段）缺 `sentences` → 判重標補（analyzer_id 不變 → digest 不變 → 不重譯）；EOS 模型模式不加此條件（降級語意保留）。**排版線索保護（2026-08-13 主上裁示，重排願景——zh-TW 全文重排（可選））**：`\u3000`（U+3000 全形空格）= **小段落分隔（≈ 重排的 `<br/>`）**，是**排版線索非垃圾**——EOS 模型模式 predict 前換佔位符（`\x01`）保護、predict 後還原（runner.py `_sentence_projection`），使 `"".join(sentences) == source` **逐字元成立**（含 `\u3000`）且 `\u3000` 落在句首保留（實測：佔位符零干擾 EOS 斷句，5/5 一致；324 段恢復）；regex 模式 lookbehind 不吞空白 → `\u3000` 同樣落在句首保留。`…`（省略號）拆為獨立句 = **正確輸出**（句界標點 + 語氣單位，upstream `_SENT_SPLIT` 同款）。**完整排版線索分層（L0-L5）、不變契約、消費端契約、主上原話出處索引見 [排版線索分層與全文重排契約](./layout-clues-reflow.md)（SSOT，2026-08-13 [定]）**——本行是該契約在 sidecar 投影層的落地機制；`08-13-zh-tw-full-reflow` task prd 引用同一契約。T04 當時決定**不 bump `NLP_SCHEMA_VERSION`**（可選欄位對舊檔零破壞，缺欄位 ≠ 無效）——該「不 bump」決策在 T05（2026-08-13）後自然演進為「版本欄位整個移除」（見 schema_version 行軌跡），「零破壞」精神一致：既有檔缺 sentences 仍有效。 |
| `chapter` / `segments` / `lexical_evidence` | 既有內容 | 逐段 tok/pos/ner + 章級聚合。**`source_lang` 已移除（T05，2026-08-13）[定]**。軌跡：`source_lang` 是**零讀者欄位**——sidecar 消費者從不讀它，語言身分由 `analyzer_id` 承載（`analyzer_id_for(source_lang, nlp_config)`，runner.py:98-123；`_model_language` 由 source_lang 歸一為模型註冊主語言碼，runner.py:93-95 → analyzer_id 已隱含語言）→ **與 analyzer_id 隱含重複**。**被否決選項**：a) 保留——繼續寫重複資訊，無消費者受益；b) 擴充為「語言清單 / 偵測結果」——v12 已定 V1 不遷移，結構擴充違反契約（語言偵測結果屬 manifest，不屬 sidecar）。**代價**：無；validator 不查此欄位（runstore.py:311-348），移除不觸發既有檔重跑。落地：runner.py:371-379 寫入 payload 已無此欄位。 |

**T05 index 同構契約（2026-08-13，主上裁示）[定，已落地]**：

**主上原話：「index 系統要全系統一致」。**

- **問題本質（為什麼要改）**：T05 前 runner 遍歷 `chapter.text_segments`（過濾後非空子集）產 sidecar segments——過濾空段後**數組位置 ≠ `segment.index` 值**；消費端若用數組位置配對（「第 3 個 sidecar 段 = 第 3 個 chapter 段」），遇空段即錯位。sidecar 與 chapter JSON segments 結構不一致，是「index 系統」內部衝突。
- **落地前後對照**：**前**——`for segment in chapter.text_segments`，sidecar segments 僅含非空段，數組位置 = 過濾後序 ≠ index 值；**後**——`for segment in chapter.segments`（runner.py:362），sidecar segments 與 chapter JSON segments **同構（同長、同序、同 index 值）**。
- **配對規則**：sidecar `segments[].index` 值與 chapter JSON `segments[].index` 值一一對應；消費端一律以 **index 值** 配對，**禁用數組位置**（過濾空段後位置會偏移）。實作：`annotate_text_indices`（refine.py:98-123）以 `{index: pos}` 查表注入 text_index；cli.py:602-605 同構配對。
- **空段守則（同構的硬約束）**：全量 segments 含空段 → **空段也產條目**（tok/pos/ner 空、sentences 缺省，runner.py:360-368），維持同長同序同 index；**不能跳過空段**（跳過即破壞同構，消費端 index 配對失聯）。空段不佔 text_index（text_index 是 text_segments 過濾後序，空段 index 不在 `{index: pos}` 表 → 不注入，refine.py:117-121）。
- **text_index 正交性（落地結論）**：**維持 text_segments 過濾後序不變**——`source_chapter_digest`（runstore.py:34-49）與 `annotate_text_indices`（refine.py:98-123）仍以 `text_segments` 序計 text_index；sidecar `segments[].index` 是 chapter JSON 的原始 index 值，**兩者正交**（index 同構只改 sidecar 數組層，不改 text_index 語意）。空段不佔 text_index、但佔 sidecar 數組位置。
- **lexical_evidence 定位**：保留為 **glossary 參考**（extractor 專用通道，`render_nlp_annotations` orchestrator.py:1596-1598）；**不作為 translator 參考**——T09 translator 通道消費「sidecar raw segments + corrections overlay」的逐段標注（見下 v12 補充），**不是 lexical_evidence**。T05 審查結論：translator 路徑未誤用 lexical_evidence → **零 code 變更**。
- **已同步確認（對抗性審查，design.md §2）**：三處位置語意均**不隨同構調整**（同構只改 sidecar 數組層）——digest payload 的 text_index（runstore.py:34-49，依 text_segments 序且逐 byte 不變）、`refine.py:98-123` 的 text_index 注入（依 index 值查 text_segments 序）、`ledger.py:28-30` 的 occurrences 定位（text_index = text_segments 過濾後序、segment_index = chapter JSON 原始 index 值，雙 key 與 SegmentRef 同構）。

**讀取校驗（單一 SSOT）**：`RunStore.nlp_chapter_is_valid(ci, *, source_digest=None, analyzer_id, chapter_obj=None)`（runstore.py:311-348）——**T05（2026-08-13）[定]**：校驗 = **source_digest + analyzer_id 兩項**（schema_version 已移除，runstore.py:344-347）；任一不符視為缺失重跑；`analyzer_id=None`（不支援語言）直接無效。**「移除 schema_version 後舊檔仍有效」的推理（Rerun 不影響硬約束）**：validator 的職責是「這份標注還能不能用」，不是「這份標注是哪一版契約寫的」——只有源文變更（digest 不符）或模型變更（analyzer_id 不符）構成過期理由，**欄位存在與否不構成重跑理由**；故含 `schema_version` / `source_lang` 舊欄位的既有檔一律仍判有效（runstore.py:321-325 docstring 明載）。`Orchestrator._load_lexical_evidence` 僅委託此 validator（orchestrator.py:372-390，使用點 :1590/:1658），不內聯任何檢查。

**警示（給未來 AI，T05）**：

- **不得重新引入 `schema_version` / `source_lang`**：主上已裁示移除（「不要 json schema version」），重新引入 = 低熵復辟；sidecar 的**修正狀態演進**（confidence/provenance）由 corrections.json 承載，**相容 raw 投影欄位**（如 T04 可選 `sentences`）可新增但**永不 bump 版本**（版本欄位已移除）——sidecar 是只讀 raw baseline。
- **消費端禁用數組位置配對**：一律以 `segments[].index` 值對 chapter JSON segments 配對；sidecar 含空段時數組位置 ≠ index 值。
- **不得改 `source_chapter_digest` payload**：改 = 既有 sidecar 全數判無效重跑（違反 Rerun 不影響）；digest 對同一章必須逐 byte 穩定。
- **空段不能跳過**：runner 遍歷全量 `chapter.segments`，空段產空條目維持同構。

**resume 語意**：`prepare --nlp` 續跑（manifest 存在）時若 `nlp/` 缺檔或章節不完整 → 仍執行 `_run_nlp_annotate`，僅補缺失章節（已存在且校驗通過 skip，冪等）；`prepare` 無 `--nlp` 續跑行為不變。

**v12 補充（2026-08-12，主上定案 A）**：⚠️ **歷史快照（v12 時期）**——現行
corrections 結構 = 頂層 `pos` + `ner_dict_tags`（**kind 移除，主上裁示 B**）；
NER 走 dict_tags 通道。本段以「corrections 單檔 POS+NER 帶 kind」描述 v12 現狀，
保留為決策軌跡，不得作現行 corrections 結構依據。sidecar = **只讀 raw baseline**——
寫入者**僅 HanLP runner**（`prepare --nlp` / `prepare-nlp` 首次落盤的原始
標注）。任何修正路徑（`apply_fixes` / `apply_pos_ner_overlay` / review-nlp）
**不得寫 sidecar**；overlay 是消費端（translate）即時純函數，結果只在記憶體
使用、不落盤。修正 SSOT 是 **corrections.json**（單檔，POS+NER 帶 kind）；
sidecar 與 corrections 的因果：corrections 變 → translate 時 overlay 即時
套用 → translator 吃新標注。baseline 丟失可隨時重跑 HanLP（raw 非資產，
貴的是 LLM（cloud）——主上原話）。

# 附：config `nlp:` 區段契約（nlp-config-params，2026-08-12 落地）[定]

`config.yaml` `nlp:` 區段驅動模型選擇與功能開關（`NlpConfig`，config.py:172-184；無區段 = 現狀 auto 預設）：

| 欄位 | 值 | 語意 |
|---|---|---|
| `token_mtl` | `auto` \| `yes` \| `no` | MTL tok/pos/ner 標註開關；`no` = 不載模型、不產 sidecar、`run_document` 回空統計 |
| `token_eos` | `auto` \| `yes` \| `no` | 句子切分器**三態分流**（2026-08-17 主上裁示，取代「EOS 選擇/校驗」單一語意）：`auto`（預設）= **ja → repo `_SENT_SPLIT` regex、zh/en → HanLP EOS 模型**；`yes` = 全語言 HanLP EOS 模型；`no` = 全語言 repo regex。判據 SSOT = `HanLPRunner._uses_eos_model()`（runner.py）：`token_mtl==no`/`no`/`nlp_config is None` → False（regex）；`yes` → True；`auto` → `source_lang != "ja"`。`eos_enabled` property 委託之；`_eos_model_name_for(lang, config)` 內建同分流（auto+ja → None，不載模型）。**analyzer_id 影響**：EOS 模型模式（yes / auto+zh-en）附 `eos:` 段（現況語意）；regex 模式（no / auto+ja）**不附** → auto+ja 與既有 sidecar **byte 相容**（不失效、digest 不變、不重譯）。zh/ja 共用 `UD_CTB_EOS_MUL` 多語模型（無 ja 專屬 EOS） |
| `models` | `{zh: ..., ja: ...}` 覆寫 | 語言 → 模型名覆寫；**必須在白名單**（`_KNOWN_MODELS`/`_KNOWN_EOS_MODELS`，runner.py:27-41），未知名拋 `ValueError`（含可用清單），不靜默 fallback |
| `confidence_upper` | 0.9（T03 v12 落地 [定]） | 修正回寫門檻（default）；review-nlp `--confidence` 覆蓋 |
| `refine_tier` | `strong`（T03 v12 落地 [定]） | LLM refine 用 tier |
| `refine_batch_size` | 20（T03 v12 落地 [定]） | per chapter 建議批 |
| `refine_enabled` | `true`（2026-08-15 主上需求落地 [定]） | prepare-nlp 的 LLM 修正 pass 開關；`false` = 只做 HanLP 標注（產 sidecar）、跳過全書 LLM 修正（省 provider 用量）。**僅影響 prepare-nlp**；review-nlp 語義就是 LLM 審校，不受影響。**完整高熵脈絡（主上原話 + 根因鏈 + 代價）見下方「2026-08-15 真書實錘」段**，勿只讀此行 |

### 2026-08-15 真書實錘：prepare-nlp 假成功 → 零 sidecar 硬報錯 + refine_enabled 開關

> **本段為 prepare-nlp 失敗語意契約的高熵 SSOT**。起因是主上跑真書
> `prepare-nlp *ID119844961*.epub` 得到「处理 0 章，套用 0 条，跳过 13 章」——
> **no output at all**（主上原話），命令 exit 0 假成功。這是「顯式 NLP 命令」
> 語意缺陷的實錘，不是理論推演。

**主上原話（2026-08-15，一字不改）**：

> 「It's doing `NLP 修正：` and cost run time. Can skip `NLP 修正` via config?」

（refine_enabled 開關的直接來源——主上要「只標注不修正」的省錢模式）

**根因鏈（實錘，非推測）**：

1. `nlp` 是 pyproject.toml:32-36 的 **optional extra**（`hanlp>=2.1,<3` /
   `transformers>=4.27,<5` / `torch>=2.0`）→ `uv sync`（.venv）**不裝 hanlp**；
   主上機的 conda（`/usr/local/miniconda3/bin/python`）有 hanlp 2.1.3 + torch 2.6.0。
2. `uv run trans-novel prepare-nlp` 走 .venv → `import hanlp` 失敗 →
   `_ensure_pipe` 拋 `RuntimeError`（runner.py:380「未安裝 hanlp/torch：prepare
   --nlp 需要 hanlp 2.1.x + torch」）。
3. `_run_nlp_annotate`（orchestrator.py:782-788）捕獲
   `(ImportError, OSError, RuntimeError)` 後**靜默返回**——這是假成功的元兇：
   標注層失敗被吞，命令繼續走 refine。
4. refine 層看到零 sidecar → 全章「无 sidecar」skip → 印「处理 0 章，套用
   0 条，跳过 13 章」→ **exit 0**。events.jsonl 尾部 4 次
   `nlp_parse_skipped | zh | RuntimeError` 留下唯一線索。

**語言錯值（同 bug 的伴生問題）**：manifest `source_lang: zh`（2026-08-13
config=zh 時寫入的錯值）vs config.yaml 作業區已改 `ja`（未 commit）vs
`.old/` manifest = `ja`（正確）——三處不一致。`_prepare_locked` 續跑分支
（orchestrator.py:690）用 manifest 語言覆寫 config，config 的 ja 被 clobber
回 zh。主上實錘書語言 = ja（源文全日文）。

**修復（2026-08-15 落地）**：

- **零 sidecar 硬報錯**：`_raise_if_no_nlp_sidecar(store, config)`（cli.py）——
  glob `nlp_dir` 下 `ch*.nlp.json`，零 sidecar 時讀 events.jsonl 尾端
  `nlp_parse_skipped` 判因：`RuntimeError` → 「未安裝 hanlp/torch：先執行
  `uv sync --extra nlp`（或改用已安裝 hanlp 的 conda 環境）」；
  `UnsupportedLanguageError` → 語言不支援。**prepare-nlp 是顯式 NLP 命令，
  零 sidecar 產出 = 標注層失敗，必須明確報錯而非「处理 0 章」假成功**。
- **RuntimeError 進 except 清單**：`_prepare_nlp_impl` 的
  `except (IngestError, ImportError, OSError, ValueError, RuntimeError)` →
  `typer.Exit(1)`（修復前 RuntimeError 不在清單 → raw traceback + exit 0）。
- **refine_enabled 開關**：`NlpConfig.refine_enabled: bool = True`（config.py）
  ——`false` → `_prepare_nlp_impl` 標注完成後直接 return（印「標注完成
  （refine_enabled: false，跳過 LLM 修正）」），**不寫 corrections.json、
  不呼叫 `_refine_nlp_flow`**。review-nlp 不受影響（其語義就是 LLM 審校）。
- **測試語意更新**：`test_prepare_nlp_skips_chapters_without_sidecar` 從
  「跳过 → exit 0」改為「零 sidecar → exit 1 + prepare-nlp 無法執行」——
  鎖定新失敗語意（此測試原本就是假成功行為的見證）。

**代價與邊界**：
- refine_enabled=false 時 corrections.json 不產出 → 後續 translate 吃不到
  POS 修正（overlay 無資料 = 原樣標注）。這是主上明確接受的「先標注、後
  review-nlp 補修正」工作流。
- 硬報錯只擋「零 sidecar」；部分章節 sidecar 缺損仍走 refine 層 skip
  （既有行為，非本輪範圍）。
- 環境修復是主上操作（`uv sync --extra nlp` 或 conda），非 code 職責。

### 設計意圖（為什麼長這樣，2026-08-12 主上裁決軌跡）

這個區段是「最小可用」的定案產物，**不是**完整的模型管理系統。設計約束來自主上原話
（完整脈絡見 `.trellis/tasks/08-10-T02-nlp-config-params/prd.md` 高熵上下文段）：

1. **「This is hand coded auto translate cli」** —— 這是手寫自動翻譯 CLI，不是企業系統。
   配置層要輕，不為假設中的未來需求設計。
2. **「Use minimal config, fixed policy and config」** —— **固定策略寫死在 code**：
   語言→預設模型表（`runner.py:21-24 _MODELS`）不進 config；config 只做三件事：
   開關（auto/yes/no）+ 選模型變體（可選覆寫）。
3. **「You and oracle are always talking too edge … MAKE A MINIMAL RUNNING SYSTEM FIRST!」**
   —— 砍掉 ModelSpec 註冊表 / 輸出 key 正規化映射等抽象（那正是審查者偏好的 edge case
   考據，被主上否決）。**白名單校驗即足**。
4. **HanLP 任務契約事實（查證官方文件）**：MTL 模型 raw text 一次全出 tok/pos/ner；
   standalone POS 模型吃**已分詞 token 清單**（`pos(['我','的',...])`），不能單獨跑。
   故本區段**只支援 MTL 路線**；standalone tok/pos/ner 選擇（選項 B）明確 out of scope——
   那是 pipeline 組合 + 分層白名單，需另開任務。

### 消費鏈與失效語意（sidecar 校驗鏈，無額外 stale 邏輯）

`HanLPRunner(source_lang, nlp_config)`（runner.py:97）→ `run_document` 逐章落盤 sidecar
（`analyzer_id` = 實際模型名，覆寫時為覆寫值）→ `Orchestrator._load_lexical_evidence` 用
`analyzer_id_for(source_lang, config.nlp)`（orchestrator.py:384）校驗。

- **模型換 → `analyzer_id` 變 → 舊 nlp 檔被 `nlp_chapter_is_valid`（runstore.py:304-340）
  判無效重跑** ——「模型換了會重標註」的正確語意由 T01 sidecar 契約自動提供。
- **T04（2026-08-13）：EOS 開/關/換 EOS 模型 → `analyzer_id` 複合身分變（`"<mtl>|eos:<eos_model>"`）→ 舊 sidecar 判無效重跑** —— `source_digest` 不涵蓋 EOS 設定，失效語意完全靠 analyzer_id；EOS 停用時 analyzer_id 與舊格式 byte 相同（既有 sidecar 不因此失效）。**三態分流（2026-08-17 主上裁示）**：yes / auto+zh-en（EOS 模型模式）→ 附 `eos:` 段（同上）；no / auto+ja（regex 模式）→ **不附 `eos:` 段**——auto+ja 與舊格式 byte 完全相同（既有 sidecar 不失效）；regex 模式補 sentences 靠 **D4 補查**（runner `_nlp_sidecar_missing_sentences`：sidecar 有效但非空段缺 sentences → 不跳過重標，analyzer_id 不變 → digest 不變 → 不重譯），不靠 analyzer_id 失效。
- **T04 契約 3（2026-08-13）：NER dict 變 → `analyzer_id` 的 `dict:` 段變（`"<mtl>|...|dict:<dict_identity>"`）→ 舊 sidecar 判無效重跑 → NER 重標註 → nlp_digest 變 → 重譯窗口（契約 6 失效鏈）**——dict identity 由 T06 注入端計算，空 dict 時該段缺省、analyzer_id 與現況 byte 相同（不失效）。
- **`token_mtl: no` → `analyzer_id_for` 回 None → 校驗視為無效 → 不產 sidecar → extractor
  無 tok/pos/ner 可注入，輸出與未開 NLP 完全一致（byte 相同退化，extractor.py:36-37）**。

### 實作注意（trellis-check 抓到的坑，防回歸）

- **HanLP MTL tok/fine 對段尾字元的系統性吞字缺陷（2026-08-17 實錘）**：ja MTL
  `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA` 對含段尾閉合標點/名詞尾字的輸入，
  `"".join(tok) != source`（缺 1–3 字元；實測 7/9 案例缺 `」!】☆？。` 與名詞尾字
  `堂/鵠/ト`）。**tok/pos/ner 一致缺尾、ner span 不越界、tok/pos 等長**——截斷發生
  在 HanLP 輸出層，非管線 bug（`parse_segment` 無刪 token 邏輯）。**影響面**：
  `source_annotated` 渲染（source string replace）與 `nlp_digest`（tok 缺尾是穩定
  特性，戳記自洽）**不受影響**；段尾 1–3 字元內的 NER 無法被 tok 錨定（邊緣）。EOS
  句分割模型（UD_CTB_EOS_MUL）實測 14/14 保真**無此缺陷**（架構不同）。**勿誤判為
  管線 bug、勿試圖在 runner 補尾字元**（違反「不猜」原則，migration.py:94）。
- **覆寫必須同時改載入，不只改 metadata**：`_PIPE_CACHE`/`hanlp.load` 的 key 必須是
  **實際 model_name**（非 source_lang），否則覆寫模型被靜默忽略、仍載語言預設。
- **未知覆寫不得靜默跳過**：orchestrator 捕獲 `ValueError` 後 log 並 **re-raise**，
  否則使用者換錯模型不知道（違反「不靜默」精神）。
- 模型授權：zh/ja MTL 模型為 CC BY-NC-SA 4.0（僅供研究/教學，商用排除）。

---

# Appendix A（DEPRECATED，2026-08-12）：v3 流程圖全文

> **本附錄為 v3 流程圖完整保留（決策軌跡，不刪）**。v3 已作廢（主上第三次
> 方向糾正——「LLM 自動修正標注 + translator 直接吃」取代「人工 review →
> set → freeze → dict 注入」）。**任何未來 AI session 讀到本附錄時必須知道：
> 這是歷史設計，不是現行設計**。現行設計見本文檔 v9 段落。

## v3 圖 1：資料清洗循環總流程（一輪）

```
┌──────────────────────────────────────────────────────────────┐
│                   資料清洗循環（一輪）                          │
└──────────────────────────────────────────────────────────────┘

  [A] prepare-nlp <book>            初始 / 重建標註
      │
      v
  nlp/ch{N}.nlp.json (sidecar)      ← 可丟棄派生
      │
  [B] prepare-nlp-review <book>     LLM 逐章讀 → 候選
      │   ├─ 已 freeze？→ 拒絕（先 unfreeze）
      │   ├─ 候選合併 → source-lexicon.tsv (pending)
      │   └─ 取證 → nlp/review-<ts>/ch{N}.json（可丟棄）
      v
  source-lexicon.tsv (SSOT #1，書根，nlp/ 之外)
      │
  [C] prepare-nlp-set confirm       pending → confirmed
      │   （可反覆 B⇄C）
      v
  confirmed 詞表
      │
  [D] prepare-nlp-set freeze        → source-lexicon.frozen（一輪版本）
      │
      v
  凍結詞表
      │
  [E] prepare-nlp <book>            重建：
      │   1. dict = assets ∪ 凍結 lexicon（唯讀投影）
      │   2. digest 變？→ 清 nlp/ 全量重標註
      │   3. glossary.db 錨點增量同步（只增不刪，見 v3 圖 3b）
      v
  nlp sidecar v2 ＋ glossary.db 錨點
      │
  [F] translate                     現有 extractor 填充 target
      │   （錨點直接填；非錨點衝突機制原樣）
      v
  glossary.db（source→target 完整，SSOT #2）
      │
  [G] prepare-nlp-set unfreeze      → 下一輪
```

## v3 圖 2：prepare-nlp 內部流程（activity）

```
prepare-nlp <book> [--force]
│
├─ 1. 讀輸入
│     ├─ source-lexicon.tsv（confirmed 子集 / frozen 全表）
│     ├─ source-lexicon.frozen（存在？）
│     └─ assets/glossary/{lang}.json（global，glossary-llm-loop 產物）
│
├─ 2. 組裝 dict = global ∪ lexicon（noun/person/honorific/verb/adj 全型別）
│
├─ 3. digest = hash(dict_identity + source_digest)   [設]
│     └─ sidecar 已存在 && digest 相同 && 無 --force → SKIP（冪等）
│
├─ 4. 取 .run.lock（跨進程）
│
├─ 5. 清空 nlp/（僅 sidecar，可丟棄；glossary.db / chapters / manifest 不碰）
│
├─ 6. 逐章：HanLPRunner.run_document(ch, dict)
│     └─ 寫 sidecar（source_digest / analyzer_id）[定]
│           （v3 當時曾寫 schema_version——T05 2026-08-13 移除，見 §T05；歷史狀態 [DONE]）
│
├─ 7. glossary 錨點同步（見 v3 圖 3b）
│
└─ 8. 釋放 lock
```

## v3 圖 3a：upsert_term 契約變更後的分支（store.py:380-437）

```
upsert_term(term, chapter):
  BEGIN IMMEDIATE
  existing = get_term(source)
  │
  ├─ existing is None ────────────► INSERT（含空 target 錨點）→ "inserted"
  │
  ├─ existing.target == term.target ► 合併 aliases/補欄位 → "unchanged"
  │
  ├─ existing.target == "" ───────► UPDATE target=新值（填充錨點）→ "filled"   ★契約新增
  │
  └─ else ────────────────────────► 記 term_conflicts + status=conflict → "conflict"
  │                                 （保留既有 target，Oracle P0-2 核心）
  COMMIT
```

## v3 圖 3b：glossary 錨點同步守則（prepare-nlp 第 7 步）

```
for each frozen lexicon 條目（noun / person / honorific）:
  existing = get_term(source)
  │
  ├─ existing is None ─────────────► insert 錨點（target="", type, status=ok）
  │
  ├─ existing.target == "" ────────► merge（重跑同錨點 → unchanged，冪等）
  │
  └─ existing.target != "" ────────► SKIP（既有真實 target 全保留）
  │                                  ★若不 skip：upsert 空 target 會走 conflict 分支，
  │                                   把既有詞打成假衝突——此守則為修正後的關鍵
verb / adj → 不進 glossary.db（僅 dict，無翻譯映射）
```

## v3 圖 4：prepare-nlp-review → lexicon 合併

```
prepare-nlp-review <book> [--chapter N]
│
├─ 0. source-lexicon.frozen 存在？→ 拒絕（先 unfreeze）
│
├─ 1. 讀 chapters/ch{N}.json（source segments）+ nlp/ch{N}.nlp.json
│
├─ 2. LLM（cheap tier）→ {candidates:[{source,type,reason}]}
│     └─ _ask_json parse 失敗 → 回退空清單 + log（Agent 契約，不中斷）
│
├─ 3. 逐候選合併 lexicon（lock + 原子寫）：
│     ├─ 已 confirmed → skip
│     ├─ 已 pending（同 source+type）→ skip（去重）
│     └─ 無 → append pending
│
├─ 4. 取證另存 nlp/review-<ts>/ch{N}.json（reason / 章節 / fingerprint）
│
└─ 5. 完成
```

## v3 圖 5：lexicon 狀態機（兩層）

```
條目層：
  pending ──confirm──► confirmed
     ▲                    │
     │                    ├──remove──►（刪除）
     └──review 合併──      └──編輯──► pending（改類別/內容）

檔案層（source-lexicon.frozen）：
  unfrozen ──freeze──► frozen ──unfreeze──► unfrozen（下一輪）
  frozen 時：review 合併拒絕；prepare-nlp 用全表；set confirm 拒絕
```

## v3 圖 6：模組與資料契約（component）

```
cli.py
├─ prepare-nlp ────────► orchestrator.prepare_nlp_rebuild()
│                         ├─ nlp/lexicon.py      （TSV 讀寫 / frozen / digest）
│                         ├─ nlp/runner.py       （+dictionary 參數、_PIPE_CACHE key 含 dict 身份）
│                         ├─ glossary/store.py   （upsert_term "filled" 規則）
│                         └─ pipeline/runstore.py（sidecar 寫入）
├─ prepare-nlp-review ──► nlp/review_nlp.py      （LLM 候選 → 合併 lexicon）
├─ prepare-nlp-set ─────► nlp/lexicon.py         （list/confirm/freeze/unfreeze）
└─ (既有) translate ────► glossary/extractor.py  （填充 target）

資料契約：
  source-lexicon.tsv / .frozen   ← SSOT #1（書根，nlp/ 之外，任何命令不得刪）
  nlp/ch{N}.nlp.json             ← sidecar（可丟棄；契約見「附：已定型 sidecar 契約」[定]）
  nlp/review-<ts>/ch{N}.json     ← 取證（可丟棄）
  glossary.db                    ← SSOT #2（只增不刪；錨點 + extractor/refine/seed）
  assets/glossary/{lang}.json    ← global（glossary-llm-loop 專屬寫入）
```

## v3 已知殘餘風險（對抗性自查，保留）

1. **錨點同步假衝突**（已修）：v3 圖 3b 的 SKIP 守則
2. **digest 語意** [設]：dict 身份納入 digest 屬 `prepare-nlp` 命令設計（v3 概念；
   v9 由 ledger revision 承擔 dict 變更偵測）
3. **未 freeze 時的 prepare-nlp**：用 confirmed 子集重建（v3 概念，v9 作廢）
4. **review 並發**：多章並行寫需 lock + 原子寫（v9：ledger 寫入沿用）
5. **LLM 品質**：候選只污染 pending，不污染 SSOT/DB（v3 概念；v9 由 confidence
   門檻 + --show-low 承接精神）

## XNER 結構戳記 v2（2026-09-04，`09-04-nlp-annotated-consume`）[CURRENT]

> F2「顯示吃 `eff`」的戳記對應：舊 tok/pos/ner digest 標 LEGACY，自然 miss 重譯一次。

- **顯示**：`Segment.eff = source_annotated or source`（`ingest/models.py` 唯一 accessor）；`_needs_translation` 仍看 raw；打包/續跑切分按 `len(source)` 凍結。
- **戳記**：`nlp_digest_for_v2 = sha256(RENDER_VERSION + window[i-N..i] of (source \x00 annotated_or_empty))`（`nlp/digest.py`，`RENDER_VERSION="xner-v1"`，`\x00`+長度前綴防字面 `<X-NER` 碰撞）；N 沿用 `rolling_context_segments`，只+N；全局 `dict_identity` 不進戳記（防跨章過度失效）。
- **級聯**：translation 單一戳記；polish 消費 `eff` + stale 擋（任段 miss 即報錯去重譯）；review 續跑鍵 `_review_content_digest` 哈希 `eff`（與 polish `content_digest` 快照有意分叉，見 `review_workflow.py:82`）；寫 target 輸出全經 `strip_inline_ner`。
- **Gotcha**：`TranslationService.dict_state_fn` 暫留死接線（待後續刪）；`evidence.SegmentRef.compact()` 仍出 raw（展示載荷，未動）。

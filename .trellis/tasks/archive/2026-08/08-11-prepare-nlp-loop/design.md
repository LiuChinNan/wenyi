# prepare-nlp 命令家族設計（design.md）

> Meta task: `08-11-prepare-nlp-loop`。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT（v12 CURRENT，局部被取代）/
> v9, v3 DEPRECATED**。
> 2026-08-13 主上多輪 redesign 裁示後，T04 收斂為「per-stance 標注進 translator +
> nlp_digest 失效重譯機制」，部分 v12 設計被取代。**現行設計以 §1.5「REDESIGN
> 定稿設計（2026-08-13）」為準**；被取代的 v12 語逐處標 `[DEPRECATED by REDESIGN
> （2026-08-13）]`。v12 基底（sidecar 只讀 raw、corrections 單檔、overlay 純函數、
> refined 綁 digest）不變。完整契約 SSOT = prd.md「REDESIGN 定稿」段。
>
> **版本狀態（2026-08-12）：v12 CURRENT / v9, v3 DEPRECATED**。
> 現況一句話：**v12 把 NLP 標注修正閉環定案為「sidecar 只讀 raw baseline +
> corrections.json 單檔合一 + overlay 消費端即時純函數不落盤」**——回應主上
> 「why so many json」與「raw 不是資產，貴的是 LLM」兩項核心批評，並以主上
> 續修（100 分）為設計中心。
>
> 前序版本軌跡：
> - **v3（DEPRECATED）**：3 命令 + 雙 SSOT（TSV lexicon + glossary.db）+
>   HanLP dict 注入重標註。主上第三次方向糾正作廢（「LLM 自動修正標注 +
>   translator 直接吃」取代「人工 review → set → freeze → dict 注入」）。
> - **v9（DEPRECATED，本文檔舊主體）**：prepare-nlp / review-nlp 兩命令 +
>   **correction ledger（pos.json + ner.json 雙檔）單一 SSOT + overlay 覆寫
>   sidecar 重建 + translator 直接吃標注**。被 v12 取代——Oracle 裁 P0（overlay
>   覆寫唯一 raw baseline → 無法確定性重建）、主上否決「分太多 json」。
> - **v12（CURRENT，本文檔現主體）**：三處硬改（見 §1）。v9 全文保留於
>   **Appendix A（DEPRECATED，Deprecated by v12）**，不刪決策軌跡。
>
> 完整意圖原典（主上原話、C1–C6 約束、v1→v12 全軌跡）見
> `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（§8 v12 定案）。
> 流程圖與狀態機見 `.trellis/spec/backend/flow-diagrams.md`（v12 段落）。
> T03（`08-10-T03-glossary-llm-loop`）已 v12 落地核心碼。

---

## 1. 目的與邊界（v12）

**Why（第一性）**：源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。
主上不懂 JA、只看最終 ZH 譯文（C3）→ 需要「譯文錯誤 → 源文標注修正 → 重譯」
回饋迴路。**目標是讓 LLM 自動修正源文標注並讓 translator 直接吃修正後標注**，
不是「人工 review → set → freeze → dict 注入」的斷詞清洗循環（那是 v3，作廢）。

**v12 價值排序（主上 2026-08-12 原話）**：

> **NLP(60) < LLM auto-fix(80) < 主上續修(100)**

- 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，
  就是他很快，還比較好。」→ **raw 不是資產，貴的是 LLM（cloud）**。HanLP 快、
  便宜、本地、可隨時重跑。
- 「我高估了機器的品質」→ 接受「機器 80 分、要人工續修」現實，不設計假閉環。
- **設計核心 = 讓主上續修順暢**：corrections.json 要有像 `glossary resolve`
  的人工裁決介面（`--show-low` 列低信心項 → 主上手改 corrections.json）。

**What（2 命令 + translate 掛鉤）**：`prepare-nlp`（HanLP 標注 + LLM 自動修正
POS 寫 corrections.json）、`review-nlp`（範圍 refine POS/NER + confidence 覆蓋 +
--show-low）、`translate` 改為讀 overlay 即時套用後標注直接吃。

**核心模型（v12，主上定案 A + Oracle 審查）**：
- **corrections.json**（`state/<book>/nlp/corrections.json`）= **唯一 SSOT**
  ——POS+NER 合一，entries 帶 `kind`；帶 revision / occurrences / confidence /
  provenance / refined
- **nlp sidecar**（`nlp/ch{N}.nlp.json`，V1 schema 不遷移）= **只讀 raw
  baseline**——寫入者**僅 HanLP runner**；任何修正路徑（apply_fixes / overlay /
  review-nlp）**不得寫**
- **overlay**（`apply_pos_ner_overlay`）= **消費端（translate）即時純函數，不落盤**
- **dict_tags 投影**（T06 從 corrections 生成 BMESO + N-gram word→tag 映射）=
  HanLP 輔助投影，非修正主通道

**Not（Out of Scope）**：不訓練模型、不換引擎、LLM 不審譯文（C4）、corrections
不觸 glossary store、source-lexicon.tsv / prepare-nlp-set / freeze 不實作
（v3 作廢）、全書翻譯審校不動、EOS 句界不綁首版（--sentence 用現有 segment_ref）。

### v12 三硬改的動機地基（主上原話，為何不是技術潔癖）

> 三硬改（sidecar 只讀 / corrections 單檔 / overlay 即時）回應主上兩項核心批評。
> 主上原話（一字不改，master-quotes §11）：

> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他很快，還比較好。」 → raw 可重跑、可棄；**保護 raw 的 overlay 覆寫設計是錯的**
> 「Why must splited to so many json? Keep source, final update state in one json?」 → **單檔合一**：少檔、少欄位，人工續修才容易
> 「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」 → 設計要可迭代、可重跑
> 「不用實證，還沒寫的 code。所以你寫不出來不會蓋掉 source key 的 code 是不是?」 → 承諾「不蓋 source key」要有真實保證，非空口

**因果鏈**：v9 雙檔 ledger + overlay 覆寫 sidecar → Oracle 裁 P0（覆寫唯一 raw
baseline → 無法確定性重建 + from-match 失效）→ 主上否決「分太多 json」→
v12 三硬改同時解兩者 → REDESIGN 契約 3 再收斂（NER 走 dict_tags，單檔精神不變）。

---

## 1.5 REDESIGN 定稿設計（2026-08-13，與 prd「REDESIGN 定稿」段對應）

> **現行設計（HIGH-ENTROPY，禁止精減）**。主上 2026-08-13 多輪裁示收斂。完整契約
> （含主上原話、領悟、7 契約全文）見 prd.md「REDESIGN 定稿」段（**優先閱讀**）。
> 本段只列對應的設計落地點，並標記與 v12 衝突處（`[DEPRECATED by REDESIGN
> （2026-08-13）]`）。**核心改變：① NER 修正通道 v12 的 corrections/overlay →
> HanLP dict_tags 全走（契約 3）；② corrections 結構 `kind` → 頂層
> `pos`/`ner_dict_tags` 兩 key（契約 5）；③ 新增 nlp_digest per stance 失效重譯
> （契約 6）**。

**三組主上原話 verbatim（本段設計的唯一依據，master-quotes，一字不改）**：

> **§2 引爆點**（T04 REDESIGN 起因）：
> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。
> 所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何
> apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」
> [出處：HANDOFF_0813_1708 §1.1]

> **§5 kind 移除**：
> 「1. 全走 HanLP dict_tags, （手動白名單 + corrections 自動生成 dict_tags 形式）
> => yes, kind, from 移除 => yes
>  2. POS 修正：保持 corrections（LLM 自動，POS 無 dict_tags 手動通道） => yes
>  3. dict_tags 注入時機：prepare-nlp 重跑時注入（sidecar 直接落修正後標注） => yes」
> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」
> [出處：HANDOFF_0813_1708 §1.7/§1.8]

> **§8 A 案三點裁示（2026-08-13）**：
> 「1. A：dict identity（手動白名單 + corrections ner_dict_tags 的 revision/hash）
>    併入 analyzer_id_for 複合身分
>  2. No `retranslate_context_sentences` config, use `rolling_context_segments`
>    config instead
>  3. Fix and make sure nlp_digest 是「翻譯輸入戳記」 in upcoming tasks」
> [出處：HANDOFF_0813_1808 §1 —— 本輪 SSOT 變更的唯一依據]

**落地要點（按契約）**：

1. **翻譯單位 = 現有 chapter segments（= stance，契約 1）**：不動 Document /
   segmenter / translator 對齊 / manifest。無需重構——現有 segment 已是 stance 級
   （ch10 實測 218 段、source 中位 31 字元、max 97）`[INFERRED]`——2026-08-13
   重跑 state/ 130 章不復現（中位 42 / max 355 / ch10 1410 段含空），此組數字無
   file:line，非決策依據；「segment≈句」結論不變。
2. **per-stance 標注（契約 2，T09）**：sidecar `segments[].{tok,pos,ner}`（runner
   已產）；T09 把 overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。
   `[TARGET contract：T09 未完成接線]`——現碼 translator 尚未吃 `$nlp_annotations`
   區塊（batch-scope 對齊見 implement RD-4）。
3. **NER 修正通道 = HanLP dict_tags 全走（契約 3，T06 注入端 + T08 產出）**：
   `[TARGET contract：NER pipeline 屬 T08 未完成]`——現碼 POS-only；NER parser /
   validator / test 皆未落地，勿視為現有。下列為 target 契約：
   - 手動白名單 + corrections `ner_dict_tags` 合流，注入 MTL pipe ner task
     （`pipe.tasks["ner/..."].dict_tags = {...}`）。
   - key = N-gram tuple（2 prefix + target 或 target + 2 suffix）；value = 等長
     BMESO tuple（官方例 `{('名字','叫','金华'): ('O','O','S-PERSON')}`）。
   - **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching）。
   - **失效觸發（主上裁示 A 案，2026-08-13）**：dict identity = hash(手動白名單
     + corrections `ner_dict_tags` revision/內容)，由 T06 注入端計算，**併入
     `analyzer_id` 複合身分**（`"<mtl>|eos:<eos>|dict:<dict_identity>"`，空 dict →
     analyzer_id 與現況 byte 相同）——dict 變 → analyzer_id 變 → sidecar 重標註
     → NER 變 → nlp_digest 變 → 重譯窗口。
   - 注入時機 = **prepare-nlp 重跑**：sidecar 落 dict 修正後標注；**寫入者仍僅
     HanLP runner**（sidecar 只讀 raw 契約不破）。**無 NER overlay**。
4. **POS 修正通道 = corrections（契約 4，保持 v12）**：LLM 自動 → overlay 消費端
   即時純函數（refine.py:493）；POS **保留 from**（from-match 防錯位）。
   `[CURRENT code：POS-only 屬現碼已落地]`（T03 overlay + T05 schema-B）。
5. **corrections 結構（契約 5）**：頂層 `pos` 陣列 + `ner_dict_tags` 對映，取代
   `entries 帶 kind`。`kind` 欄位移除（頂層 key 當 hint）。`pos` = POS 修正條目
   （overlay 消費）；`ner_dict_tags` = LLM 生成的 NER dict_tags（prepare-nlp 注入）；
   手動白名單另存（同 dict_tags 形狀）。**JSON 序列化（on-disk SSOT）**：
   `ner_dict_tags` 為 **list-of-objects**
   `[{"tokens":["前詞1","前詞2","秀一くん"],"tags":["O","O","S-PERSON"]}]`
   （JSON key 不能是 tuple）；**load 時才轉 HanLP API 層 tuple dict**
   `{("前詞1","前詞2","秀一くん"): ("O","O","S-PERSON")}` 供注入。兩層表示勿混淆。
   `[CURRENT code：T05 schema-B APIs + tests 已落地]`——`load_corrections` /
   `upsert_pos` / `upsert_ner_dict_tag` / `ner_dict_tags_for_hanlp`（ledger.py）。
6. **失效機制 = nlp_digest per stance（契約 6，T04 機制 + T09 接線）**：
   `[部分 CURRENT：digest.py 純函數 T04 已落地；T06 dict seam / T09 對接 = TARGET]`：
   `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，N = config
   `pipeline.rolling_context_segments`（預設 6；**不新增 retranslate_context_sentences**，
   主上裁示 2026-08-13）。**翻譯輸入戳記**：digest 蓋「該句翻譯時 LLM 實際看到的
   輸入」窗口。改 NER dict → analyzer_id dict 段變 → sidecar 重標註 → NER 變 →
   digest 變；改 POS corrections → overlay 變 → digest 變 →
   **失效範圍 = k..k+N**。skip 判定（orchestrator:1452 擴展）：`target 非空 AND
   nlp_digest == 重算值` → 保留，不符 → 重譯窗口。**避免全書重翻**（主上核心約束）。

   **N 值三階段演進（勿只留最新版）**：

   | 階段 | 主上裁示（一字不改） | 語意 |
   |---|---|---|
   | ① 初議 | 「yes  nlp_digest should include -N + target_stance + +N stances NLP output?」 | 窗口 = 前 N + 自身 + 後 N |
   | ② 改議 | 「2. Yes, but I changed my mind, only +N, no -N.」 | 只蓋 [i-N..i]；失效範圍 k..k+N（後文受影響、前文不受）|
   | ③ 定案 | 「2. No `retranslate_context_sentences` config, use `rolling_context_segments` config instead」 | N 直接用既有 key（預設 6），不新增 |

   出處：master-quotes §7/§8。③ 的語境閉合因果（N=2 < 前文譯文窗口 6 →
   語境不閉合 → 主上改用既有 `rolling_context_segments`）見 prd.md 契約 6。
7. **EOS 降級 + 語義擴散不可得（契約 7）**：段已≈句 → EOS 降「長段細分」可選優化
   `[TARGET contract / 可延後，不綁首版]`；HanLP 2.1.3 無 ja 語義模型（實測
   introspect：SDP zh/en、
   coref 不存在、SRL zh、AMR en/zho、STS zh）→ 自動擴散不可行，
   N 窗口 config（`pipeline.rolling_context_segments`）取代。

**落地要點補（2026-08-13 審查定案，P0/P1/P2 收斂）**：

- **P0-3 補：dict identity 端到端契約（T06，必閉合）**：定唯一 resolver
  `resolve_dict_state(corrections_path, nlp_dir) -> (ner_dict_tags, tok_dict,
  pos_dict_tags, dict_identity)`（**Q7-B 2026-08-15 更新：由舊
  `resolve_ner_dict_state(store) -> (dict_tags, dict_identity)` 擴為 4-tuple
  三通道**；orchestrator `_resolve_ner_dict_state` 委託）；**同一
  `dict_identity` 必須傳入四 consumer**：① `HanLPRunner(source_lang,
  nlp_config, dict_identity=..., dict_tags=, tok_dict=, pos_dict_tags=)`
  （runner 建立處 `_run_nlp_annotate`）；② `_load_lexical_evidence`；③
  `_nlp_digest_map`；④ `_load_overlay_annotations`（T09 標注通道）。**實測缺口
  （2026-08-14）**：tests/test_nlp_digest.py 曾重現 `digest_map is None`。
  **接受準則（已達 2026-08-14 + Q7-B 更新）**：改 dict → sidecar 重跑 →
  四 consumer 皆以同一 identity 判有效 → digest 變 → 僅 `k..k+N` 重譯
  （非 None；seam test `test_dict_augmented_sidecar_consumed_after_t06_wiring`
  閉合）。
- **P1-6 補：POS-only overlay 收斂（T03/T05）**：資料 API 收斂為
  `apply_pos_overlay(sidecar, corrections, *, threshold, text_segment_indices)`
  ——**函式內只讀 `corrections["pos"]`**；caller **禁止自行篩 `entries`**
  （orchestrator.py:439-442 現行「手動 filter `kind==pos`」應由 apply_pos_overlay
  取代，不殘留 caller 篩選）；`text_segment_indices` 列為**必要參數**。NER 不走
  overlay（契約 3）。
- **P2-4 補：手動白名單定案（T06，Q7-B/Q9 2026-08-15/16 更新）**：單檔
  `state/<book>/nlp/nlp_dict.manual.json`，頂層三 key
  `{"ner": [...], "tok": [...], "pos": [...]}`（on-disk list-of-objects，load
  轉 HanLP API 層 tuple dict；tok 條目 = 錯切 N-gram → 期望切分，pos/ner 沿
  dict_tags 語意等長 tuple）。**merge rule**：manual-over-generated（manual 與
  corrections `ner_dict_tags` 同 key 時 manual 勝）/ **canonical sort**（三通道
  合流後依 canonical bytes 排序）。**identity hash 涵蓋三通道 canonical
  bytes**（供 `analyzer_id` dict 段與四 consumer 共用）。**Q9（2026-08-16 主上
  裁示：直接刪，不遷移不併讀）**：舊 `ner_dict_tags.manual.json` **不讀、不
  遷移**——主上原話：「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我沒有要
  併讀/遷移 呀? 我不是叫你直接刪嗎?」（master-quotes §14）；真書舊檔已刪，
  代價 = 「小熙/的/白领男 → S-PERSON」一筆丟失。
  > **merge rule 來源標記 [INFERRED]**：manual-over-generated / canonical sort
  > 為設計收斂結論，**非主上原話 verbatim**（review-2026-08-13-prd-design.md:61
  > 只證明舊規格缺 owner，不證明「manual 勝」是主上明示）。推導與否決軌跡：
  > - **被否決：generated-over-manual**——若生成勝，LLM 新建議（80 分草稿）會覆寫
  >   主上手動白名單（100 分續修入口），主上逐條人工判定被機器草稿遮蔽；代價 =
  >   人工工作白費 + 無法確定性撤銷。manual 勝的代價是人工舊判定可遮蔽新生成結果
  >   （須人工改 manual 檔才能撤銷）——但主上續修（100 分）優先於 LLM 草稿（80 分）
  >   是價值排序（§1），代價可接受。
  > - **被否決：同 key 一律 fail-fast**——manual 內重複 key 才報錯（conflict error）；
  >   同 key 不同 tags 若一律拒絕會阻塞主上續修入口（新判定無法寫入），代價 = 續修
  >   卡死；保留既有 + conflict 回報（沿 upsert_ner_dict_tag 語意）讓主上看到衝突
  >   但不靜默覆寫。
  > 若未來有主上原話反證，以此標記為準更正。
  - **人工白名單的 CLI 入口 = `fix-nlp` 命令（2026-08-15 主上定案，T08 落地）**：
    主上三點確認 verbatim（HANDOFF_0815_0041.md §2）——① 命令名 `fix-nlp`，
    人工修正命令，屬 T06 手動白名單通道的 CLI 入口；② `--type` 用 IOBES
    （`[BMESI]-TYPE` 含 I，如 `S-PERSON`）；**或依 HanLP white_dict 設計（主上：
    看 HanLP 實際設計再定）**——落地查證後採 IOBES（官方 ner_stl.ipynb 實錘
    `S-PERSON` + tagger.py:205-231 setter 接受 BMESO tuple；white_dict 為另一
    注入通道語意不同，未採）；③ **LLM 自動通道（review-nlp）也應同機制**
    （全書共享語境擴散，非取首個）。精確語意：`fix-nlp <book> --chapter N
    --stance M --term X --type TAG [--token-index I]` → 錨段定位 → 全書掃描
    「與錨共享相同 N-gram 語境」的出現 → 全部寫入 manual 檔 → 重跑 prepare-nlp
    注入。**segment index 是消歧錨不可省略**（混淆詞案例：人名「未來」vs 語義
    「未來」——無錨點 = 全書全部出現都標 = 混淆詞必誤標）；P1-2 再升一維
    token index（同段重複 token 需 `--token-index`）。**門檻不可降到 1-token**
    （真書實錘「美佳は」5 標 8 不標；門檻 1 → 「美佳が/の/を/に」全誤標）。
    完整契約（含主上原話 verbatim、真書實錘、錨定位規則、error codes）見
    `.trellis/spec/backend/flow-diagrams.md` 契約 3「fix-nlp 命令 + 錨定消歧
    契約」。
  - **manual JSON read/write 收斂至 ledger（ora-1 二輪 P1-b + Q7-B 更新）**：
    `load_manual_dicts(path)` / `write_manual_dicts(path, data)`（ledger.py）——
    頂層 `ner/tok/pos` 三通道整檔經 `_validate_manual_dicts_shape` 驗證（未知
    key / 畸形條目拒絕）+ `write_json_atomic`；畸形三通道檔（如
    `{"ner": [{}], "tok": [], "pos": []}`）在 fix-nlp 當下報錯（Exit 1），
    **不延遲到 T06 注入才炸**。
    > **DEPRECATED by Q7-B（2026-08-15）**：舊 `load_manual_ner_dict_tags` /
    > `write_manual_ner_dict_tags`（僅 ner 通道、`ner_dict_tags.manual.json` 形狀）
    > 已由上述三通道版取代，不得作現行實作依據。因果軌跡保留：原 CLI 只驗頂層
    > list（cli.py:954）、`existing = loaded` 原樣寫回畸形 item → T06 注入端才炸
    > （ledger.py `_validate_ner_tag_item`）；否決「靜默過濾」（沿用 legacy
    > migration 的「資料不靜默丟失」政策 [INFERRED]，出處 P0-2 共享表
    > flow-diagrams.md:145-180）與「保留到注入端」（延遲失敗 + fix-nlp 假成功），
    > 採當下 fail-fast。[出處：ora-1 二輪發現，非主上裁示]

**REDESIGN 對 v12 設計的取代對照**：

| 面向 | v12（被取代） | REDESIGN（現行） |
|---|---|---|
| NER 修正通道 | corrections entries（kind=ner）+ overlay | **HanLP dict_tags 全走**（無 kind/from，prepare-nlp 注入 sidecar；無 NER overlay）|
| corrections 結構 | `entries:[{kind,...}]` | **頂層 `pos` 陣列 + `ner_dict_tags` 對映**（kind 移除）|
| NER label space | msra span label（PERSON/...） | **BMESO（S-TYPE）**（dict_tags）|
| NER from | 必填（P1-1） | 無 from（dict_tags 純覆寫）|
| 失效重譯 | 無（v12 只靠 refined digest 跳過 refine，不判譯句失效）| **nlp_digest per stance**（標注變 → 重譯窗口 k..k+N）|
| translator | 吃 overlay 後標注（POS+NER）| 吃 sidecar（NER 已 dict 修正，不需 overlay NER）+ POS overlay；+ nlp_digest 接線 |

**不衝突的 v12 基底（保持不變）**：sidecar 只讀 raw（寫入者僅 HanLP runner）、
corrections.json 單檔載體、POS overlay 即時純函數（refine.py:493）、POS from-match
（Oracle #3）、refined 綁 source_digest、occurrences 雙 key 定位、P1-5 load 嚴格校驗、
C1′ cloud allowlist、`--show-low` COMMENT 機制。

---

## 1.6 架構 C（2026-08-15）：每 phase 不同模型 + 各自 dict 串接

> **主上 2026-08-15 裁示（模型架構擴展，取代 REDESIGN 的「單一 MTL 整包」前提）**：
> 每 phase（tok/pos/ner）用不同模型 + 各自 dict 修正，一個接一個呼叫
> （pipeline 串接）。zh/en 全單任務模型；**ja 因無官方單任務 pos/ner 模型
> fallback 京都 MTL 整包**（實錘限制，見下）。REDESIGN 的修正通道契約
> （NER=dict_tags、POS=corrections overlay、nlp_digest 失效重譯）不變——本段
> 只改**模型選擇層**。

**主上原話 verbatim（2026-08-15，一字不改，唯一依據）**：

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

**模型可用性實錘（2026-08-15 下載實測 + hanlp docs 官方數字）**：

| 任務 | ja 單任務模型 | zh 單任務模型（docs 官方準確率） |
|---|---|---|
| tok | **UD_TOK_MMINILMV2L6** ✅（mMiniLMv2，130 語含 ja） | COARSE_ELECTRA_SMALL_ZH **F1 98.36%**（docs 標「much higher than MTL」）；MSR_TOK_ELECTRA_BASE_CRF F1 98.68%（MSR 語料）；SIGHAN2005_PKU_BERT_BASE_ZH **F1 94.86%（base 反而低）** |
| pos | ❌ **無**（C863/CTB5/CTB9/PKU 全 zh，PTB en） | CTB9_POS_ELECTRA_SMALL（docs 預設） |
| ner | ❌ **無**（CONLL03 en，MSRA 三款 zh） | MSRA_NER_ELECTRA_SMALL_ZH（docs 預設） |

**關鍵實錘（2026-08-15 下載實測，dict 修正通道可行性）**：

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

**統一 config 設計（主上 via Langs 願景落地）**：

```yaml
nlp:
  models:
    ja:  { tok: null, pos: null, ner: null }   # null = MTL 整包 fallback
    zh:  { tok: COARSE_ELECTRA_SMALL_ZH, pos: CTB9_POS_ELECTRA_SMALL, ner: MSRA_NER_ELECTRA_SMALL_ZH }
    en:  { tok: UD_TOK_MMINILMV2L6, pos: PTB_POS_RNN_FASTTEXT_EN, ner: CONLL03_NER_BERT_BASE_CASED_EN }
```

**落地規則**：
- tok 有單任務 → 用其 **dict_force**（執行時有效 ✅）；pos/ner 有單任務 → 吃已
  分詞 token 列表（ner_stl.ipynb 契約）+ **dict_tags**（執行時有效 ✅）。
- **ja 全 null → 京都 MTL 整包** + runner 後處理重切（tok 修正，自研字元層
  規則）+ dict_tags 注入（pos/ner 修正）——**唯一對齊方案**（三欄位同一 tok
  序列）。tok 的 dict_force 對 MTL 無效（實錘），故 ja 的 tok 修正 = runner
  後處理，非 HanLP dict。
- 模型選擇讀 `config.yaml nlp.models[source_lang]`；缺省 = REDESIGN 現況
  （京都 MTL 整包）向後相容。

**被否決選項（實錘依據，勿復辟）**：

| 選項 | 否決原因 |
|---|---|
| ja 全單任務 pipeline | pos/ner 無官方 ja 模型（實錘清單） |
| ja tok=UD + pos/ner=京都（餵 token 列表） | MTL 內部重切，喂入 tok 被忽略 → 對齊死結（實錘） |
| ja 全 UD MTL 家族 | 品質實錘劣於京都（女史錯切、GPE/LOC、あやめ錯標） |
| zh 選「最大」模型 | BERT base F1 94.86 < ELECTRA small 98.36（docs 官方） |

**代價邊界**：ja 的 tok 修正通道是 runner 後處理（自研），非 HanLP dict_force；
zh/en 可用原生 dict_force（更省）。ja 是現行唯一書種，後處理規則從 NER 白名單
自動推導（Q1-A 設計不變）。**此段為 2026-08-15 新增，與 §1.5 修正通道契約並存
（模型層 vs 修正層），不衝突。**

---

## 1.7 三通道白名單 + glossary set（2026-08-15 Q&A 收斂）

> **主上 2026-08-15 Q&A 逐題裁示收斂**（問題編號沿 HANDOFF_0815_0041 之後的
> 設計問答輪；主上原話 verbatim 見 master-quotes，此處只列決策與落地）。

**決策清單（Q1–Q9，2026-08-15）**：

1. **Q1 = A（單一入口修 NER，自動推導 TOK/POS）**：`fix-nlp` 修 NER
   （`--type IOBES`，T08 已落地）後，**自動推導**出對應的 tok 白名單
   （錯切 N-gram → 期望切分）與 pos 白名單（實體 token → 詞性）——一手動修正
   三通道連動，不逐通道分開修。
2. **Q2 = B（dict identity 失效窗口重標注）**：沿用 §1.5 契約 3 的 dict identity
   機制——白名單變 → analyzer_id dict 段變 → sidecar 重標註 → nlp_digest 變 →
   只重譯失效窗口 k..k+N（rerun 很快，主上裁示）。
3. **Q3 = A（reuse sidecar，keep latest）**：`prepare-nlp -fix`（重跑注入）覆寫
   sidecar 標注（寫入者仍僅 HanLP runner），**只留最新產出**，不保留舊版 sidecar
   堆疊（drop unused）。
4. **Q4 = B（獨立 tok 白名單通道）**：tok 白名單獨立於 NER（tok 修正不只來自 NER
   推導——如「羽根田ゼミ」tok 錯切但 NER 可能沒標）——`fix-nlp --tok` 直接寫
   tok 白名單。
5. **Q5 = A + B（CLI 單一入口 + 獨立白名單）**：`fix-nlp` 單一命令，`--tok` /
   `--pos` / `--ner` 各自白名單（Q4-B），NER 修正同時自動推導 tok/pos（Q1-A）。
6. **Q6（glossary set 命令）**：`glossary set TERM --field value`（如
   `--gender 女`）；gender 值域 `男/女/未知`（存既有 `GlossaryTerm.gender`，
   store.py:46/74，不新增欄位）。**set 後手動重跑受影響章節**（glossary 不在
   nlp_digest 內 → 不自動觸發重譯；主上接受手動）。gender 下游注入翻譯 prompt
   （prompts.py:631-632）。
7. **Q7 = B（單檔 `nlp_dict.manual.json`）**：手動白名單收斂為**單檔**
   `state/<book>/nlp/nlp_dict.manual.json`，頂層三 key：
   ```json
   {"ner": [{"tokens": [...], "tags": [...]}],
    "tok": [{"tokens": ["羽根田","ゼミ"], "split": ["羽根田","ゼミ"]}],
    "pos": [{"tokens": [...], "tags": [...]}]}
   ```
   （tok 的 key = 錯切 N-gram、value = 期望切分——沿 UD dict_force 語意
   `{"羽根田ゼミ": ["羽根田","ゼミ"]}` 實錘；pos 沿 dict_tags 語意，單 token 可
   str。on-disk list-of-objects，load 轉 HanLP API 層 tuple dict——同契約 5
   表示法）。
8. **Q9（舊檔遷移，**2026-08-16 主上裁示定案：直接刪，不遷移不併讀**）**：
   主上原裁示「drop `ner_dict_tags.manual.json` right now」——**我反駁**（實錘：
   代碼 4 處引用 orchestrator.py:418 / cli.py:991,1020 / ledger.py load&write +
   真書 `state/那些年_属于我的校园女神_改写/nlp/ner_dict_tags.manual.json` 140B
   存在）→ 建議**格式遷移**（讀舊檔併入新檔 ner 段）——**被主上駁回**
   （「我沒有要 併讀/遷移 呀? 我不是叫你直接刪嗎?」）。**定案：直接刪**——
   移除併讀邏輯（`resolve_dict_state` 不讀舊檔，殘留亦被忽略）、刪真書舊檔
   （`state/那些年_属于我的校园女神_改写/nlp/ner_dict_tags.manual.json`，含
   「小熙/的/白领男 → S-PERSON」一筆，隨刪除丟失——如需保留可手動寫入新檔
   ner 段）。測試鎖定：`test_legacy_manual_ner_file_ignored`。

**落地要點**：
- `fix-nlp` 擴展：`--tok X --split Y`（tok 通道）、`--pos X --tag T`（pos 通道）
  獨立寫入 `nlp_dict.manual.json`；`--ner` 沿用 T08 錨定語境擴散 → 寫 `ner` 段
  + 自動推導 tok/pos 段。
- 注入端（T06）讀三 key 合流：tok → runner 後處理（ja）/dict_force（zh/en 單
  任務）；pos → MTL pos task dict_tags / 單任務 pos dict_tags；ner → MTL ner
  task dict_tags / 單任務 ner dict_tags（§1.6 落地規則）。
- `prepare-nlp` 重跑注入；`prepare-nlp -fix` 語意 = 重跑 + 覆寫 sidecar
  （Q3-A，keep latest）。
- glossary set：新 CLI 子命令（glossary_app），`upsert_term` 現有 COALESCE
  gender 語意**不覆寫**（store.py:416）→ set 需新路徑（顯式覆寫，非 upsert）。

---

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

---

## 2. 命令面設計（v12）

### 2.1 `prepare-nlp <input> [--confidence X]`

- CLI：`trans-novel prepare-nlp <book> [--confidence X]`（fork 自 `prepare --nlp`，cli.py:559）
- **流程**：
  1. HanLP tok/pos/ner per chapter（現有 runner 邏輯，`HanLPRunner.run_document`
     runner.py:141-178，不改）→ 寫 **sidecar raw（只讀，不覆寫）**
  2. LLM 修正 pass（全書，per chapter batch，**kinds=["pos"]**——Oracle #4：
     prepare 只修 POS；tier = config `refine_tier`；輸入 = source text + HanLP
     pos/ner + tok + tagset 白名單提示（CTB/npcmj）；輸出 = 修正建議 fixes[]
     必帶 occurrence 定位）：
     ```json
     {"fixes": [
       {"kind": "pos", "target": "ペニス", "from": "NN", "to": "NR",
        "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
        "scope": "global", "comment": "專名（器官）", "confidence": 0.97},
       {"kind": "pos", "target": "橋", "from": "NN", "to": "NR",
        "occurrences": [{"chapter": 1, "text_index": 3, "segment_index": 3, "token": 2}],
        "scope": "local", "comment": "此處為人名，僅本處", "confidence": 0.85}
     ]}
     ```
  3. 套用規則（全自動，C5，見 §3「套用規則」）→ 寫 **corrections.json**
     （conf ≥ 門檻自動寫、低 confidence 留 key）：
      - confidence ≥ 門檻（config `confidence_upper` 或 `--confidence` 覆蓋）
        → 寫 corrections（upsert，revision+1；**REDESIGN 結構 B：同
        `(target, scope, occurrence)` 衝突** → 高 confidence 勝，低者記
        comment——v12 的 `target+kind+occurrence` 語已隨 `kind` 移除）
     - confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 可掃，C6）
      - scope=global 且無歧義 → 全域條目（T06 升 dict_tags 投影）；scope=local
        → 僅列舉 occurrence 套用（Oracle #3）
      > **[REDESIGN（2026-08-13，契約 3/5）]**：step 3 的 POS 套用規則不變；NER
      > 不再走 corrections entries/overlay。prepare-nlp 另須注入 **NER dict_tags**
      > （手動白名單 + corrections `ner_dict_tags` 合流 → MTL ner task
      > `pipe.tasks["ner/..."].dict_tags`），於 HanLP 重跑時落 sidecar（契約 3）。
      > corrections 結構改頂層 `pos` 陣列 + `ner_dict_tags` 對映（契約 5，取代
      > entries 帶 kind）。
  4. **不 overlay 寫回 sidecar**（**v12 硬改①**：刪除 v9 的
     `save_nlp_chapter(apply_pos_ner_overlay(...))`，cli.py 608-610 位址已清）
  5. 冪等（**兩層**，Oracle review 2026-08-12）：
     - **HanLP 標注層**：sidecar digest 未變 → 跳過該章重標註（runstore.py:304
       既有模式）
     - **LLM refine 層**：以 **corrections `refined[chapter]`（kinds +
       source_digest 全匹配，P1-2）**判斷，**不是 sidecar digest**——既有有效
       sidecar（如 `prepare --nlp` 產出、未跑過 refine）digest 不變仍須完成全書
       LLM pass；源文變更 → HanLP 重跑 sidecar → digest 變 → 舊 record 不匹配
       → LLM refine 重跑；缺 digest 的舊 record 亦視為未 refined；`--force`
       強制重跑 refine（P1-3，cli.py:712 `skip_refined=not force`）
  6. **零 sidecar 硬報錯（2026-08-15 真書實錘，契約 8）**：標注完成後、refine
     前，`_raise_if_no_nlp_sidecar(store, config)`（cli.py）glob `nlp_dir` 下
     `ch*.nlp.json`——**零 sidecar = 標注層失敗**（hanlp 缺失 / 語言不支援），
     讀 events.jsonl 尾端 `nlp_parse_skipped` 判因，raise RuntimeError →
     `typer.Exit(1)`。**prepare-nlp 是顯式 NLP 命令，不得「处理 0 章」假成功**
     （修復前：`_run_nlp_annotate` 靜默吞 RuntimeError → refine 全 skip →
     exit 0，主上真書實錘）。RuntimeError 必須在 except 清單
     `(IngestError, ImportError, OSError, ValueError, RuntimeError)` 內
     （修復前不在 → raw traceback + exit 0 雙缺陷）。
  7. **refine_enabled 開關（2026-08-15 主上需求，契約 8）**：
     `config.nlp.refine_enabled: bool = True`（config.py）——`false` → step 2-5
     （LLM 修正 pass）整段跳過：標注完成後直接印「標注完成（refine_enabled:
     false，跳過 LLM 修正）」return，**不寫 corrections.json、不呼叫
     `_refine_nlp_flow`**。主上原話（一字不改）：「It's doing `NLP 修正：`
     and cost run time. Can skip `NLP 修正` via config?」——省 provider 用量。
     **僅影響 prepare-nlp**；review-nlp 語義就是 LLM 審校，不受影響。
     代價：後續 translate 吃不到 POS 修正（overlay 無資料 = 原樣標注），
     採「先標注、後 review-nlp 補修正」工作流（主上接受）。
- **安全守則**：
  - **C1′ cloud allowlist（Oracle P1）**：refine 執行前校驗 `llm.provider` 為
    cloud provider（deepseek/openai/openrouter/gemini）；ollama/vllm/fake 跑
    refine 須 `--force` 才允許，否則拒絕——`refine_tier: strong` 是品質等級，
    非 provider；不得以 tier 隱含 cloud 保證。
  - **無正文章跳過（v10 沿用）**：表紙/目次/版權頁等無實質正文章（無 tok 段），
    sidecar 仍產（HanLP 層），僅跳過 LLM refine pass（省 token）。
  - 沿用 `.run.lock` 跨進程鎖。
- **與 r18-resume-nlp 介面（[定] 已落地；T05 2026-08-13 簡化）**：sidecar 契約
  （source_digest/analyzer_id 校驗兩項——schema_version/source_lang 已移除，
  `RunStore.nlp_chapter_is_valid` runstore.py:304-340 為單一校驗 SSOT，含舊
  欄位檔仍判有效）；舊 `aggregate` key 檔視為缺失重跑。
- **與 nlp-config-params 介面**：模型選擇（token_mtl/token_eos/覆寫）讀
  `config.yaml` `nlp:` 區段；無區段 = 現狀。v12 另需 `confidence_upper` /
  `refine_tier` / `refine_batch_size` 三 key（T03 已落地）。

### 2.2 `review-nlp <input> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`

- CLI：`trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
- **範圍（可組合，缺省 = 全書）**（定案 1A+1B）：
  - `--chapter N` 單章
  - `--sentence S` 單句（segment_ref **`ch{N}:text{M}:seg{K}`**，沿
    review_evidence.py:140 segment_ref / SegmentRef.ref :56；text M =
    text_segments 過濾後序、seg K = chapter JSON 原始 segment.index，雙 key 皆需）
  - `--paragraph P` 段落（章內 text_segments 連續塊，沿 _pack_contiguous L2929
    包裝；CLI 顯示段落序）
    > **Oracle review 2026-08-12 修正（心智模型防漂移）**：`--paragraph P` 指
    > 「章內第 P 個**連續塊**（text_segments 依序包進 token 上限的批次）」，
    > **不是自然段**——`_pack_contiguous` 是字數驅動的批處理（L2929），與源文
    > 自然段邊界無關。① CLI 文案用「塊 (chunk)」不稱「段」；② 若有穩定自然段
    > 資訊（源文空行分隔），後續可升級為真自然段映射（T04 EOS 之後的候選），
    > 首版以批次語義為準。
- **`--confidence X`** 覆蓋 config 門檻；**`--show-low`** 掃 **corrections.json**
  列 confidence < 門檻條目（COMMENT 機制，同 glossary conflicts → resolve）
- **流程**：載入範圍 chapters（+ sidecar raw，只讀）→ LLM refine
  （**kinds=["pos"]**——現行實作 POS-only，2026-08-13 審查收斂；NER dict_tags
  pipeline 屬 T08，未落地前 review-nlp 不得宣稱處理 NER，防 NER fix 資料黑洞）
  → apply_fixes（同 §2.1 套用規則，只寫 corrections）→ 印 diff（from → to +
  confidence + comment + occurrence）
  > **[REDESIGN（2026-08-13，契約 3/5）]**：review-nlp 修 **POS** → `pos` 條目
  > （overlay 消費，保留 from）；修 **NER** → 產 **`ner_dict_tags`**（dict_tags
  > 形式，契約 3），不再產 `kind=ner` 的 corrections 條目。修 NER 後需觸發
  > prepare-nlp 重跑（dict_tags 注入 sidecar）才有生效，見 §2.1 REDESIGN 註記。
  > **現行實作狀態（2026-08-13）**：NER 產出 pipeline 未落地 → review-nlp
  > `kinds=["pos"]` 只審 POS；T08 落地 `ner_dict_tags` 產出後才恢復 POS+NER。
- **review-nlp 不讀寫 sidecar、不讀寫 chapters**（**v12 硬改**：只 append/upsert
  corrections.json）
- **與現行 review 的差異**：無「全書翻譯完成」gate、無 shadow overlay
  （不產 changes/patch）、不審譯文（C4）——只 refine 源文標注

### 2.3 translate 吃標注（定案 B：translator 直接吃 nlp）

- 通道：`prepare-nlp`/`review-nlp` → corrections.json（修正 SSOT）→
  `translate` 時 orchestrator 載入 sidecar raw + corrections →
  **`apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)`**
  （**消費端即時純函數，不落盤、不寫 sidecar**）→ 傳 translator。
  **> 移交 T09（08-12-translator-nlp-consume）：overlay 純函數已在 T03 落地
  （含 threshold kwarg）；orchestrator 接線 + translator prompt 區塊由 T09
  承擔，T09 接線須傳 `threshold=config.nlp.confidence_upper`。**
- translator 改動（assemble/translator.py，**T09 owns**）：
  - `_call_batch` 加 `nlp_annotations: str | None = None`（**render 後字串，
    非 list[dict]**——T09 design §2.2 定案：render 職責單一化，orchestrator
    端產字串、translator 純消費，沿既有 extractor `render_nlp_annotations
    -> str` 模式（extractor.py:34）；T03 §3.3 早期 list[dict] 屬早期設計，
    T09 以 str 為準）；
  - user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文
    譯文】前，沿 prompts.py:10 靜態→動態排列；None → 區塊省略，輸出與現況
    byte 相同）；
  - system 加規則（**僅有標注時動態加入**，None 時 byte 相同承諾——ora-1
    review 2026-08-12 定案）：源文 NLP 標注（tok/pos/ner）是理解輔助——
    專名、器官、人名、地點等按標注辨識，避免因詞義多義/分詞分歧誤譯；
    標注與語境衝突時以語境為準，不機械照搬。
- orchestrator 改動（**T09 owns**）：翻譯步驟載入 sidecar raw + corrections →
  overlay 即時套用（無 sidecar → None 原路退化，向後相容）。
  > **[REDESIGN（2026-08-13，契約 2/3/6）]**：T09 吃 sidecar 時 **NER 已是 dict
  > 修正後標注**（dict_tags 注入 sidecar，契約 3）——translator 只需 POS overlay
  > 即時套用；並接線 **nlp_digest per stance**（契約 6）：
  > `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，N = config
  > `pipeline.rolling_context_segments`（預設 6，**不新增 key**）；skip 判定擴展
  > （orchestrator:1452：target 非空 AND digest==重算 → 保留，不符 → 重譯窗口
  > k..k+N；**避免全書重翻**）。

---

## 3. 資料契約（v12）

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| **corrections.json（修正 SSOT）** | `state/<book>/nlp/corrections.json` | JSON 單檔合一：`{schema_version:1, revision:N, refined:{chapter:{kinds,revision,source_digest,updated_at}}, entries:[{kind, target, from, to, occurrences[{chapter,text_index,segment_index,token}], scope, confidence, comment, source, updated_at}]}` `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：**結構改頂層 `pos` 陣列 + `ner_dict_tags` 對映，取代 `entries 帶 kind`**（見 §1.5） | T03（已 v12 落地，ledger.py corrections API）+ T05 資料層確認 |
| nlp sidecar（只讀 raw） | `state/<book>/nlp/ch{N}.nlp.json` | V1：source_digest + analyzer_id + segments + lexical_evidence（**T05 移除 schema_version/source_lang**；**segments 與 chapter JSON 同構、消費端以 index 值配對**；不遷移、不寫 confidence；寫入者僅 HanLP runner） | T01（[定]） |
| dict_tags 投影 | 運行期傳 HanLP（不落盤） | word→tag 純映射（T06 由 corrections 生成，**NER 用 BMESO + N-gram key**，POS 用 pos tag）`[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：**NER dict_tags 升級為修正主通道**（手動白名單 + corrections `ner_dict_tags` 合流注入 MTL ner task，prepare-nlp 重跑落 sidecar） | T06 |
| config 區段 | `config.yaml` | nlp 區段：token_mtl/token_eos/覆寫（T02 已落地）+ confidence_upper/refine_tier/refine_batch_size（T03 已落地）；**digest 窗口 = 既有 `pipeline.rolling_context_segments`（預設 6；不新增 retranslate_context_sentences，主上裁示 2026-08-13）** | T02 + T03 |
| glossary.db | `state/<book>/glossary.db` | sqlite3 翻譯對照（SSOT；**corrections 不觸**） | 既有通道（extractor/refine/resolve/seed）|

**corrections.json 條目必帶（v12，P1-1/P1-2/P1-5）+ REDESIGN 契約 5**：
- `kind` ∈ {pos, ner}（**v12 合一關鍵**：POS+NER 同檔，靠 kind 區分）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：kind 欄位移除，頂層 `pos` /
  `ner_dict_tags` 兩 key 當 hint；NER 移出 corrections 條目（走 dict_tags，契約 3）。
- `occurrences`（Oracle #3，**雙 key**）——**chapter/text_index/segment_index/
  token 四元定位**。text_index = text_segments 過濾後序（models.py:55-57，
  不連續）、segment_index = chapter JSON 原始 `segment.index`；與
  `SegmentRef.ref = ch{N}:text{M}:seg{K}`（review_evidence.py:40-57）同構。
  **from-match 驗證**（現標注 == from 才套用，防錯位）。**P1-1：pos 的 from 必填**
  （REDESIGN 後 NER 無 from——走 dict_tags 純覆寫，契約 3；POS 仍保留 from，
  契約 4）。`[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：v12「ner 的 from
  必填」語僅適用 POS。
- `to`（目標標注）：POS 用 pos tag；**NER label space = sidecar 現有 msra span
  標籤**（PERSON / LOCATION / ORGANIZATION / DATE / TIME / GPE，實測 HanLP 輸出），
  **不是 BIO token 標籤（B-ORG/I-ORG 不得使用）**
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER 改走 dict_tags 的 **BMESO**
  label（S-TYPE），非 msra span label；此語僅適用 POS。
- `scope`：`global`（全書一致，T06 升 dict_tags 投影）/ `local`（僅列舉
  occurrence）；
- `confidence` + `from` + `to` + `comment` + `source` + `updated_at`（provenance，
  Oracle #1：不寫 sidecar，V1 不遷移）；
- `revision`（每次寫入 +1；overlay 重跑判斷 + 收斂判斷）；
- `refined`（per-chapter refine provenance）：`{chapter: {kinds, revision,
  source_digest, updated_at}}`——refine 層冪等判斷用。**P1-2：kinds +
  source_digest 全匹配才視為已 refined**；源文變更（digest 變）或缺 digest 的
  舊 record → 未 refined → LLM refine 重跑（`ledger.is_refined` / `mark_refined`）。

**套用規則**（prepare-nlp 與 review-nlp 共用，全自動 C5）：
- confidence ≥ 門檻（config `confidence_upper`，default 0.9；`--confidence X`
  覆蓋）→ 寫 corrections（upsert，revision+1；**REDESIGN 結構 B：同
  `(target, scope, occurrence)` 衝突** → 高 confidence 勝，低者記 comment，
  同 store.py upsert_term 模式——v12 的 `target+kind+occurrence` 語已隨 `kind`
  移除）；
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 掃描，C6）；
- scope=global 且無歧義 → 全域條目（T06 生成 dict_tags 投影）；scope=local →
  僅列舉 occurrence 套用；
- **load_corrections 嚴格校驗（P1-5，REDESIGN 結構 B）**：對已存在檔一次驗證
  **`revision` / `refined` / `pos` / `ner_dict_tags`** 型別，任一不符立即
  `ValueError("invalid_corrections:<reason>")`，**不做 setdefault 寬容補值**
  （此檔是主上人工續修入口，隱性型別漂移會延遲到 overlay 才炸）。
  **結構 B 不含 `schema_version`**——v12 的 `schema_version / revision / refined /
  entries` 校驗語 `[DEPRECATED by REDESIGN（2026-08-13）]`（`entries` 已改
  `pos` + `ner_dict_tags`）。

**T06 dict_tags 投影契約（主上 2026-08-12 定案：NER 用 BMESO + N-gram key）**：

> 主上原話：「I want NER's dict_tags with BMESO 標注集……dict_tags 是 N-gram
> to target NER，better **2 prefix + target NER** 或 **target NER + 2 suffix**。」
> 證據（HanLP 官方）：`Tagger.dict_tags` setter（tagger.py:205-225，key 支援
> str 或 tuple、value 支援 str 或等長 tuple）、`TupleTrieDict.parse_longest`
> （dictionary.py，trie 連續 n-gram 最長前綴匹配）、demo_ner_dict.py /
> ner_stl.ipynb cell 9：`{('名字','叫','金华'): ('O','O','S-PERSON')}`。

- **key**：`tuple[str, ...]`（分詞後 token 序列，連續相鄰才匹配；單 token 亦可
  為 `str`）。**主上建議形狀（二選一）**：2 prefix + target 或 target + 2 suffix，
  帶前後文避免同詞異義全書誤覆寫。
- **value**：與 key 等長 tag tuple。**NER 用 BMESO 標注集**（Begin/Middle/End/
  Single/Outside；HanLP 內部稱 IOBES，等價）——單 token 實體標 `S-{TYPE}`、
  非實體 `O`、多 token 實體才用 `B/I/E` 拆分。**不是** corrections 的 msra
  span label，T06 投影時要轉。
- **from 的用法**：`from`（現標注）的 from-match 驗證只在 apply_fixes/overlay
  消費端；**dict_tags 投影不需要 from**（HanLP 按 n-gram 匹配即覆蓋）。POS 投影
  value 直接用 pos tag（無 BMESO）。
- **來源**：scope=global 且 confidence ≥ threshold（同 overlay 門檻語意）；
  local 不入投影；同 target 多條保留首見（確定性）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER dict_tags 來源改為
  「手動白名單 + corrections `ner_dict_tags`」合流（prepare-nlp 注入），非 v12 的
  「scope=global corrections 條目投影」；無 confidence/scope 門檻語意。
- **T06 交接**：`ledger.to_dict_tags_projection`（含 threshold kwarg）已就緒；
  NER 通道由 T06 依 BMESO + N-gram 定案組裝注入端
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：T06 改為實作 NER dict_tags
  注入端（手動白名單 + corrections `ner_dict_tags` → MTL ner task
  `pipe.tasks["ner/..."].dict_tags`），而非只做投影組裝。

---

## 4. 資料流（v12 一輪循環）

```
 ① prepare-nlp             HanLP 標注 → sidecar raw（只讀）→ LLM 修正 POS（kind=pos）
                            → corrections.json（不 overlay 寫回 sidecar）
                            [REDESIGN] + NER dict_tags 注入（手動白名單 +
                            corrections ner_dict_tags → MTL ner task）→ sidecar
                            落 dict 修正後 NER 標注（寫入者仍僅 HanLP runner）
 ② translate                overlay 即時純函數（sidecar raw + corrections）套用
                            → translator 直接吃標注（T09 接線）
                            [REDESIGN] + nlp_digest per stance 計算 → skip 判定
                            （target 非空 AND digest==重算 → 保留，不符 → 重譯窗口）
 ③ 主上讀 ZH 譯文，發現錯
 ④ review-nlp [範圍]        refine POS+NER → apply_fixes → corrections revision+1
                            → 印 diff（只寫 corrections，不碰 sidecar/chapters）
                            [REDESIGN] 修 POS → pos 條目；修 NER → ner_dict_tags
                            （dict_tags 形式）；修 NER 後觸發 prepare-nlp 重跑注入
 ⑤ translate                重譯（僅失效窗口 k..k+N）→ 主上再看
 ⑥ 收斂                     （§收斂準則：譯文對 / revision 無變化 /
                            連續 2 輪同建議仍不滿意 → 主上人工裁定）
```

**半自動定義**（沿 repo glossary conflicts + resolve 模式）：LLM fixer 全自動
跑（不逐步問主上）；confidence ≥ 門檻自動寫 corrections（主上無感）；
confidence < 門檻留 corrections 帶 key（可查）；`review-nlp --show-low` → 列
低 confidence 項轉主上檢視（COMMENT 機制，同 glossary conflicts → `glossary
resolve` 模式；主上可手改 corrections.json）。

---

## 5. 與 child tasks 的介面契約（v12 映射，2026-08-12）

> **拆分設計決策軌跡（geju/goudi 審查，2026-08-11）**：拆分時曾考慮引入
> `to-spec` / `to-ticket` 外部 issue tracker——**否決（第一性：Trellis task 系統
> 即 tracker，雙 tracker = SSOT 漂移）**。理由：本專案已以 `.trellis/tasks/` 為
> 唯一任務 SSOT（prd/design/implement/jsonl + 依賴 DAG 全在此）；再掛外部 tracker
> 會產生「哪邊是權威」的同步成本與漂移風險。決策：child 任務與依賴關係全寫在
> `.trellis/tasks/` 內，meta 保留整合與最終審查所有權。
>
> **v12 關鍵（2026-08-12）**：T03 已 v12 落地核心碼（ledger.py corrections
> API / refine.py / cli.py prepare-nlp+review-nlp / config / cloud allowlist /
> --force / test_corrections/refine/overlay）。其餘 child 在 v12 下的分工如下。
>
> **REDESIGN 關鍵（2026-08-13）**：T04 收斂為「per-stance 標注進 translator +
> nlp_digest 失效重譯」；NER 修正全走 dict_tags。下方表 v12 狀態欄各 child 標
> `[REDESIGN]` 處為職責變化（詳見 prd.md §子任務分解）。

| Child | 提供 | meta 消費 | v12 狀態 |
|---|---|---|---|
| T01 08-10-r18-resume-nlp | nlp sidecar 契約（[定]：digest/analyzer id 校驗兩項；T05 2026-08-13 移除 schema_version/source_lang）+ 補跑語意 | overlay 的 raw baseline 基底 + digest 冪等判斷 | **必等（已落地，T05 簡化）**；REDESIGN：sidecar 契約不變（dict_tags 注入在 runner 內部）|
| T02 08-10-nlp-config-params | config.yaml `nlp:` 區段（token_mtl/token_eos/覆寫） | prepare-nlp 模型選擇 | 必等（已落地）；[REDESIGN] digest 窗口沿用 `pipeline.rolling_context_segments`（不新增 key）|
| T03 08-10-glossary-llm-loop | ★ **v12 核心已落地**：corrections API（load/upsert/refined/low-conf/投影）、refine.py（apply_fixes + apply_pos_ner_overlay 純函數）、prepare-nlp/review-nlp 命令主體、config 三欄位、cloud allowlist、--force | 本 meta 全部核心 | **已 v12 落地（in_progress → 收尾）**；[REDESIGN] corrections 結構 kind → 頂層 pos/ner_dict_tags；NER 移出 overlay |
| T04 08-10-nlp-sentence-split | [REDESIGN] ★ 收斂：per-stance 標注進 translator + nlp_digest 失效重譯（契約 1-7）；EOS 降「長段細分」可選優化 | nlp_digest 機制契約（契約 6）+ EOS 降級（契約 7） | [REDESIGN] 收斂（現行契約 SSOT）|
| T05 08-11-nlp-lexicon | ★ **corrections 資料層模組**（load_corrections/upsert_entry/mark&is_refined/list_low_confidence/to_dict_tags_projection/write；與 T03 ledger.py 同模組，T05 收斂/確認該層契約 + threshold kwarg） | 命令層共用地基（T06/T08 消費） | RE-SCOPE（v9 標頭，v12 同步）；[REDESIGN] 支援頂層 pos 陣列 + ner_dict_tags（on-disk list-of-objects `[{tokens,tags}]`，load 轉 HanLP API 層 tuple dict）|
| T06 08-11-prepare-nlp-cmd | ★ **prepare-nlp 命令**（HanLP + LLM pos 修正 + corrections 寫入 + dict_tags 投影注入端：**BMESO + N-gram key 定案，2026-08-12**） | 本 meta 的 b 需求落地 | RE-SCOPE（v9 標頭，v12 同步；依 BMESO 定案實作注入端）；[REDESIGN] NER dict_tags 注入端實作（手動白名單 + corrections ner_dict_tags → MTL ner task；prepare-nlp 重跑落 sidecar）|
| T07 08-11-prepare-nlp-set | ✗ **DEPRECATED**：TSV set 命令不實作（v9 無人工 set；低 confidence 走 review-nlp --show-low） | — | 作廢（REDESIGN 不變）|
| T08 08-11-prepare-nlp-review | ★ **review-nlp 命令**（pos+ner refine + 範圍 + --confidence 覆蓋 + --show-low；**只寫 corrections，不碰 sidecar/chapters**） | 本 meta 的 c 需求落地 | RE-SCOPE（v9 標頭，v12 同步）；[REDESIGN] 修 NER → 產 ner_dict_tags（dict_tags 形式）；修 POS → pos 條目 |
| T09 08-12-translator-nlp-consume | ★ **translator 消費標注**（overlay 即時套用接線：`apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)` + translator `$nlp_annotations` 區塊 + test_translator_nlp） | 本 meta 的 d 需求落地 | **必等（v12 接線）**；[REDESIGN] 吃 sidecar（NER 已 dict 修正）+ POS overlay + nlp_digest 接線 + skip 判定 |

依賴順序（DAG，寫入各 child prd）：
- **可獨立並行**：T01、T02（無前置）、T03（無前置，已落地）、T05（無前置，命令
  層地基）
- **匯流點**：T06 必等 T01/T02/T03/T05；T08 必等 T05 + T01（sidecar 輸入格式）
- T04（EOS 句界）可延後，不阻塞命令層；**REDESIGN 後 T04 為現行契約 SSOT（收斂，
  契約 1-7）**；T07 不實作
- **T09 必等 T03**（overlay 純函數已落地）——T09 接線須傳 threshold kwarg；
  **REDESIGN 後 T09 另依 T04 nlp_digest 機制契約（契約 6）**
- 最終 meta 整合在 T06/T08/T09 完成後

---

## 6. 關鍵實作點與風險（v12 + REDESIGN）

1. **SSOT 唯一性**：corrections.json 是修正 SSOT；sidecar 是 raw 衍生（只讀）、
   overlay 不落盤。任何「直接改 sidecar / overlay 覆寫 sidecar / 拆回
   pos.json+ner.json 雙檔」的路徑都是 **v9 復辟**（Oracle geju：三份可寫真相是
   錯誤目標）
2. **occurrence 定位 + from-match**：fix 套用前驗證現標注 == from，防錯位
   （Oracle #3）；**POS 的 from 必填**（REDESIGN 後 NER 無 from——走 dict_tags
   純覆寫，契約 3）；僅 scope=global 升 dict_tags 投影
   `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：v12「pos 與 ner 的 from 皆
   必填」語中 NER 部分被取代。
3. **LLM 重跑隨機漂移**：corrections revision + overlay 確定性純函數重建
   （Oracle #5；v12 不落盤，每次 translate 由 corrections 確定性重建）；
   同 target+kind+occurrence 衝突 → 高 confidence 勝，低者記 comment
   `[REDESIGN]`：衝突 key 中 `kind` 改頂層 `pos` 陣列語意（契約 5）；NER 走
   dict_tags 無此衝突。
4. **confidence 門檻**：config `confidence_upper` default 0.9；`--confidence`
   覆蓋；低 confidence 留 corrections 不套用（--show-low 掃描）
5. **translator prompt 變長**：nlp 區塊僅每段 tok/pos/ner 壓縮格式
   （`0: ペニス/NR`，無 ner 時省略），批上限 `refine_batch_size` 控制
6. **`_PIPE_CACHE` dictionary 污染**（**REDESIGN 後 NER dict_tags 全走，此風險
   更關鍵**）：cache key 含 dictionary 身份（glossary-llm-loop spike 已識別）；
   dict_tags 注入 MTL ner task 後必須納入 cache 身份，避免跨書污染
7. **LLM 輸出契約**：JSON schema 化 `{fixes:[{kind,target,from,to,occurrences,
   scope,comment,confidence}]}`；`_ask_json` parse 失敗回退預設值（Agent 契約，
   不中斷）；結構驗證沿 reviewer.py:96-131 ReviewOutputError 模式
   `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：fixes 中 `kind` 欄位移除；
   NER 修正輸出 `ner_dict_tags`（dict_tags 形狀），POS 輸出 `pos` 條目。
8. **舊 `aggregate` key 檔**：讀取視為缺失重跑（r18-resume-nlp 遷移策略）
9. **C1′ cloud allowlist**：`refine_tier: strong` 是品質等級非 provider；cloud
   保證 = 操作前提（llm.provider 須為 cloud；ollama/vllm/fake 須 --force）
10. **load_corrections 嚴格校驗（P1-5）**：對已存在檔一次驗證，不 setdefault
    寬容（主上人工續修入口的防護）

---

## 7. 相容性與遷移（v12 + REDESIGN）

- `prepare --nlp` 舊行為保留（不刪除），`prepare-nlp` 新命令並存
- **sidecar V1 schema 不遷移**（confidence/provenance 留 corrections，不寫
  sidecar）；舊 `aggregate` key 檔不主動刪，讀取層視為缺失
- **translator 向後相容**：無 sidecar / nlp_annotations=None → 既有 translator
  測試不破（對齊保證等長數組 + 逐段兜底不變，translator.py:61-64,107-123）；
  **[REDESIGN]** nlp_digest 不存在/標注未變 → skip 判定保留原譯（契約 6）
- glossary.db 完全不受影響（無 schema 變更、無新寫入口）——v3 的「錨點增量
  同步」整條取消（見 Appendix A）
- **overlay 不落盤**：overlay 結果只在記憶體消費端使用；corrections 變 →
  translate 時即時套用 → translator 吃新標注
- **[REDESIGN] corrections 結構遷移（契約 5 / 契約 5.1，主上 2026-08-13 定案：禁止
  「或捨棄」）**：v12 `entries 帶 kind` 舊檔 → 頂層 `pos`/`ner_dict_tags`。
  **P0-2 migration decision record（SHARED，全書同一份）**：

  > ⚠️ **此決策表為共享，勿各自壓縮改寫**——T05 / T06 / meta design / spec
  > （`.trellis/spec/backend/flow-diagrams.md:145-180`）引用**同一份**；任何一檔
  > 改動須同步全體，不得只改本地（診斷報告「跨檔一致性錯誤 #3」）。完整高熵版
  > （主上原話全文 + 決策演進鏈）見 flow-diagrams.md:145-180。

  **主上反空想原話（master-quotes §9.1 / AGENTS.md 2026-08-13 定案，一字不改）**：

  > 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你
  > 掰出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出
  > 來，我才決定。」

  **決策鏈（P0-2，出處 review-2026-08-13-prd-design.md:34-40）**：
  1. 舊 NER entry 只存 `target/from/to/occurrence`（T05 prd:218-227），**缺 N-gram
     context** → 無法安全自動轉成 `ner_dict_tags`（需 2 prefix/suffix 或 target）。
  2. **否決自動猜 N-gram**——兼容 loader 只能猜，會重新引入錯誤資料模型（依主上
     反空想裁示：無實證不猜）。
  3. **分工**：T05 fail-fast + 落清單；T06 sidecar-assisted 重建 + 人工 review。
  4. **代價**：舊 NER 修正不自動進新管線，需人工 review 一輪——**但資料不丟**
     （落清單保留出處），這是「禁止或捨棄」下唯一可接受的代價。

  **落地（T05 / T06 分工）**：
  - **T05**：load 舊檔偵測到 legacy `entries`（含 `kind`）→ **fail-fast** 報錯
    （`invalid_corrections:legacy_entries_requires_manual_migration`，沿 error
    階層），**不自動猜 N-gram**。同時**落遷移清單**
    `state/<book>/nlp/legacy_ner_migration.json`，每條含**出處欄位**
    （`occurrence`/`target`/`from`/`to`/原 `occurrences`）。
  - **T06**：讀清單 → 依 sidecar token context **重建 N-gram** 產候選
    `ner_dict_tags` → **人工 review 後寫入**（不自動落盤）。
  - **原子備份**：遷移前對舊檔原子備份（時間戳副本）；**可重跑**：migration 冪等，
    重跑不重複落清單/重建；**測試 fixtures**：`legacy entries` 與遷移後結構皆有
    fixtures 用例。

---

## 8. 回滾（v12 + REDESIGN）

- 所有寫入走既有原子寫（`write_json_atomic` / sqlite3 transaction）
- corrections.json = SSOT：誤套用 → 編輯 corrections 條目（或降 confidence）→
  translate 時 overlay 即時重建即恢復；**sidecar 為只讀 raw，重跑 HanLP 即
  恢復**（raw 非資產，貴的是 LLM——主上原話）；corrections 為 SSOT 可手動編輯
- **[REDESIGN] NER dict_tags 誤注入**：編輯 corrections `ner_dict_tags`（或
  手動白名單）→ 重跑 prepare-nlp 重新注入 sidecar 即恢復（寫入者仍僅 HanLP runner）
- 翻譯無標注退化：`nlp_annotations=None` 原路，不影響既有書；**[REDESIGN]**
  nlp_digest 失效窗口重譯誤觸 → 重算 digest 不符即重譯，撤回 corrections 標注
  變更後 digest 回復 → 原譯保留

---

## 9. 警示（給未來 AI）

- **不把 HanLP 當貴資源**：raw 可重跑、可棄；貴的是 LLM（cloud）（主上原話）。
- **不設計 overlay 覆寫 sidecar**：sidecar 只讀；修正只在 corrections.json +
  NER dict_tags 注入；overlay 是消費端（translate）即時純函數，不落盤。
- **corrections.json 單檔合一**：**REDESIGN 後頂層 `pos` 陣列 + `ner_dict_tags`
  對映（契約 5），非 entries 帶 kind**；不要再拆 pos.json/ner.json
  （spec 已同步，違者 = v9 復辟）。
- **NER 全走 dict_tags**（契約 3）：無 kind、無 from；label 用 BMESO（S-TYPE），
  **不是** corrections msra span label——兩層別混。v12「NER 用 msra span label
  / NER from 必填」語已 DEPRECATED（僅 POS 保留）。
- **NLG 失效機制 = nlp_digest per stance（契約 6）**：標注變 → digest 變 →
  只重譯失效窗口 k..k+N，**避免全書重翻**（主上核心約束）。
- **refined 綁 source_digest**：kinds+digest 全匹配才視為已 refined。
- **先讀 repo code 再問主上**：glossary conflicts/resolve loop 是人工裁決參考
  範本。
- **主上續修（100 分）是設計核心**：`--show-low` 列低信心項 → 主上手改
  corrections.json（同 glossary resolve 精神）。
- **勿自行 commit**（AGENTS.md 硬門檻）：準備 commit message 寫
  `./git_commit_msg`，主上確認後才執行。

---

## Appendix A（DEPRECATED，2026-08-12）：v9 設計全文

> **Deprecated by v12（2026-08-12，主上定案 A + Oracle P0）**。本附錄為 v9
> 設計**完整保留（決策軌跡，不刪）**。v9 已作廢，被 v12（本文檔主體）取代。
> **任何未來 AI session 讀到本附錄時必須知道：這是歷史設計，不是現行設計。**
>
> v9 作廢原因一句話：**Oracle 裁 P0（overlay 覆寫唯一 raw baseline → 無法由
> ledger 確定性重建 sidecar、from-match 失效）+ 主上否決「Why must splited to
> so many json?」（pos.json/ner.json 雙檔過多）**。v12 改 sidecar 只讀 +
> corrections.json 單檔合一 + overlay 消費端即時純函數解此。
>
> v9 與 v12 關鍵分歧對照：
> | 分歧 | v9（DEPRECATED） | v12（CURRENT） |
> |---|---|---|
> | SSOT 載體 | pos.json + ner.json 雙檔 | corrections.json 單檔（entries 帶 kind）|
> | sidecar 角色 | 可被 overlay 覆寫重建 | 只讀 raw baseline（寫入者僅 HanLP runner）|
> | overlay | 落盤重建 sidecar | 消費端（translate）即時純函數不落盤 |
> | refined | per-chapter kinds+revision | kinds + source_digest 全匹配（P1-2）|
> | NER from | 可為 null（假支援） | 必填（from:null 由 RefineOutputError 拒絕，P1-1）|

### v9 目的與邊界

**Why**：源文 POS/NER 標注錯（HanLP 對 R-18 語料不可信）→ 譯文錯。主上不懂 JA、
只看最終 ZH 譯文（C3）→ 需要「譯文錯誤 → 源文標注修正 → 重譯」回饋迴路。
**目標是讓 LLM 自動修正源文標注並讓 translator 直接吃修正後標注**，不是
「人工 review → set → freeze → dict 注入」的斷詞清洗循環（那是 v3，作廢）。

**What（2 命令 + translate 掛鉤）**：`prepare-nlp`（HanLP 標注 + LLM 自動修正 POS
寫 ledger）、`review-nlp`（範圍 refine POS/NER + confidence 覆蓋 + --show-low）、
`translate` 改為讀 overlay 後標注直接吃。

**核心模型（單一 SSOT，Oracle 審查定案）**：
- **correction ledger**（`state/<book>/nlp/pos.json` + `ner.json`）= **唯一 SSOT**
  ——帶 revision / occurrences / confidence / provenance
- **nlp sidecar**（`nlp/ch{N}.nlp.json`，V1 schema 不遷移）= **衍生投影（只讀）**
  ——寫入者限兩類（Oracle review 2026-08-12 閉合）：**HanLP runner**（寫 raw
  baseline：未套 ledger 的原始標注）與 **overlay**（覆寫為 baseline + 已套用
  修正的確定性結果）；任何其他路徑寫 sidecar 都是違約
- **dict_tags 投影**（T06 從 ledger 生成 word→tag 純映射）= HanLP 輔助投影，
  非修正主通道

**Not（Out of Scope）**：不訓練模型、不換引擎、LLM 不審譯文（C4）、ledger 不觸
glossary store、source-lexicon.tsv / prepare-nlp-set / freeze 不實作（v3 作廢）、
全書翻譯審校不動、EOS 句界不綁首版（--sentence 用現有 segment_ref）。

### v9 命令面

- **2.1 `prepare-nlp <input> [--confidence X]`**：HanLP tok/pos/ner per chapter
  （現有 runner 邏輯不改）→ LLM 修正 pass（全書，per chapter batch，kinds=
  ["pos"]，Oracle #4）→ 套用規則（conf ≥ 門檻寫 ledger pos.json upsert、revision+1；
  conf < 門檻留 ledger 帶 key 不套用；scope=global 升 dict_tags 投影）→
  **overlay 重建：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)` 從
  ledger 確定性重建 sidecar 標注（Oracle #5）；lexical_evidence 重聚**。冪等：
  HanLP 層 digest skip ≠ LLM refine 已跑（以 per-chapter refine provenance
  判斷）；`--force` 強制重跑 refine。
  - 安全守則：兩個不可混稱的 digest 值（T01 `source_digest` source-only
    SHA-256 僅驗源文沒變；`rebuild_fingerprint` = hash(source_digest +
    analyzer_id + dict_identity) 只供判斷「dict 變了才重跑」）；沿用 `.run.lock`。
- **2.2 `review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
  [--confidence X] [--show-low]`**：範圍（可組合，缺省全書；--sentence 用
  segment_ref `ch{N}-text{M}`，沿 review_loop.py:751 segment.ref；--paragraph
  章內 text_segments 連續塊沿 _pack_contiguous L2929）→ LLM refine
  （kinds=["pos","ner"]）→ apply_fixes → 印 diff（from → to + confidence +
  comment + occurrence）。與現行 review 差異：無「全書翻譯完成」gate、無 shadow
  overlay（不產 changes/patch）、不審譯文（C4）。
- **2.3 translate 吃標注（定案 B）**：`prepare-nlp`/`review-nlp` → ledger 修正 →
  **確定性 overlay 重建 sidecar** → `translate` 時 orchestrator 從 sidecar 讀
  標注 → 傳 translator（`_call_batch` 加 `nlp_annotations: list[dict] | None`；
  user prompt 加 `$nlp_annotations` 區塊；system 加標注理解輔助規則）。

### v9 資料契約

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| **correction ledger（SSOT）** | `state/<book>/nlp/pos.json` + `ner.json` | JSON：`{schema_version:1, revision:N, entries:[{target, pos|ner, from, occurrences[{chapter,segment,token}], scope(global|local), confidence, comment, source, updated_at}]}` | T03（資料層 T05）|
| nlp sidecar（投影） | `state/<book>/nlp/ch{N}.nlp.json` | V1：source_digest + analyzer_id + segments + lexical_evidence（**不遷移、不寫 confidence**；v9 當時曾列 schema_version——T05 2026-08-13 移除，歷史狀態 [DONE]） | T01（[定]）+ overlay 重建（T03/T06）|
| dict_tags 投影 | 運行期傳 HanLP（不落盤） | `word→tag` 純映射（由 ledger 生成） | T06 |
| config nlp 區段 | `config.yaml` | token_mtl/token_eos/覆寫（T02 已落地）+ confidence_upper/refine_tier/refine_batch_size（T03） | T02 + T03 |
| glossary.db | `state/<book>/glossary.db` | sqlite3 翻譯對照（SSOT；**ledger 不觸**） | 既有通道（extractor/refine/resolve/seed）|

**v9 ledger 條目必帶（Oracle #3/#1）**：`occurrences`（chapter/segment/token 定位 +
from-match 驗證——現標注 == from 才套用，防錯位）；`scope`（global 全書一致升
dict_tags 投影 / local 僅列舉 occurrence）；`confidence` + `from` + `comment` +
`source` + `updated_at`（provenance）。**--show-low 掃 ledger**（sidecar 不寫
confidence）。

### v9 資料流（一輪循環）

```
 ① prepare-nlp             HanLP 標注 → LLM 修正 POS（kind=pos）→ ledger pos.json
                            → overlay 重建 sidecar（確定性）
 ② translate               讀 overlay 後 sidecar 標注 → translator 直接吃
 ③ 主上讀 ZH 譯文，發現錯
 ④ review-nlp [範圍]        refine POS+NER → apply_fixes → ledger revision+1
                            → overlay 重建 → 印 diff
 ⑤ translate                重譯 → 主上再看
 ⑥ 收斂                     （譯文對 / revision 無變化 /
                            連續 2 輪同建議仍不滿意 → 主上人工裁定）
```

### v9 與 child tasks 介面

| Child | 提供 | meta 消費 | v9 狀態 |
|---|---|---|---|
| T01 08-10-r18-resume-nlp | nlp sidecar 契約（[定]）+ 補跑語意 | overlay 重建的基底格式 + digest 冪等判斷 | **必等（已落地，不變）** |
| T02 08-10-nlp-config-params | config.yaml `nlp:` 區段 | prepare-nlp 模型選擇 | 必等（已落地）|
| T03 08-10-glossary-llm-loop | ★ **correction ledger + LLM 修正 POS/NER + overlay 重建 + translator 吃標注**（v9 主體） | 本 meta 全部核心 | **必等（in_progress）** |
| T04 08-10-nlp-sentence-split | HanLP EOS 句界能力 | 不綁首版；--sentence 用現有 segment_ref | 可延後 |
| T05 08-11-nlp-lexicon | ★ RE-SCOPE：**correction ledger 資料層模組**（pos.json/ner.json 讀寫/upsert/revision/confidence/原子寫） | 命令層共用地基（T06/T08 消費） | 必等（命令層前置）|
| T06 08-11-prepare-nlp-cmd | ★ RE-SCOPE：**prepare-nlp 命令**（HanLP + LLM pos 修正 + ledger 寫入 + overlay 重建 + dict_tags 投影） | 本 meta 的 b 需求落地 | 必等 T01/T02/T03/T05 |
| T07 08-11-prepare-nlp-set | ✗ **DEPRECATED**：TSV set 命令不實作（v9 無人工 set；低 confidence 走 review-nlp --show-low） | — | 作廢 |
| T08 08-11-prepare-nlp-review | ★ RE-SCOPE：**review-nlp 命令**（pos+ner refine + 範圍 + --confidence 覆蓋 + --show-low） | 本 meta 的 c 需求落地 | 必等 T05 + T01 |

### v9 關鍵實作點與風險

1. **SSOT 唯一性**：ledger 是修正 SSOT；sidecar / dict_tags 投影皆衍生（確定性
   重建）。任何「直接改 sidecar」的路徑都是違約
2. **occurrence 定位 + from-match**：fix 套用前驗證現標注 == from，防錯位；
   僅 scope=global 升 dict_tags 投影
3. **LLM 重跑隨機漂移**：ledger revision + overlay 確定性重建；同
   target+occurrence 衝突 → 高 confidence 勝，低者記 comment
4. **confidence 門檻**：config `confidence_upper` default 0.9；`--confidence`
   覆蓋；低 confidence 留 ledger 不套用（--show-low 掃描）
5. **translator prompt 變長**：nlp 區塊僅每段 tok/pos/ner 壓縮格式
   （`0: ペニス/NR`，無 ner 時省略），批上限 `refine_batch_size` 控制
6. **`_PIPE_CACHE` dictionary 污染**（若 dict_tags 投影注入）：cache key 含
   dictionary 身份
7. **LLM 輸出契約**：JSON schema 化 `{fixes:[{kind,target,from,to,occurrences,scope,comment,confidence}]}`；
   `_ask_json` parse 失敗回退預設值（Agent 契約，不中斷）
8. **舊 `aggregate` key 檔**：讀取視為缺失重跑（r18-resume-nlp 遷移策略）

### v9 相容性與遷移

- `prepare --nlp` 舊行為保留（不刪除），`prepare-nlp` 新命令並存
- sidecar V1 schema 不遷移（confidence/provenance 留 ledger）；舊 `aggregate`
  key 檔不主動刪，讀取層視為缺失
- **translator 向後相容**：無 sidecar / nlp_annotations=None → 既有 translator
  測試不破（對齊保證等長數組 + 逐段兜底不變，translator.py:61-64,107-123）
- glossary.db 完全不受影響（無 schema 變更、無新寫入口）——v3 的「錨點增量
  同步」整條取消（見下方 v9 的 Appendix A）

### v9 回滾

- 所有寫入走既有原子寫（`write_json_atomic` / sqlite3 transaction）
- ledger = SSOT：誤套用 → 編輯 ledger 條目（或降 confidence）→ 重跑 overlay
  重建即恢復；`nlp/` sidecar 為投影——重跑即恢復，無需備份
- 翻譯無標注退化：`nlp_annotations=None` 原路，不影響既有書

---

### v9 的 Appendix A（DEPRECATED，2026-08-12）：v3 設計全文

> **本附錄為 v3 設計完整保留（決策軌跡，不刪）**。v3 已於 2026-08-12 作廢
> （主上第三次方向糾正），被 v9 取代。**任何未來 AI session 讀到本附錄時必須
> 知道：這是歷史設計，不是現行設計**。
> v3 作廢原因一句話：主上要的是「LLM 自動修正標注 + translator 直接吃」，
> 不是「人工 review → set → freeze → dict 注入重標註」的資料清理循環。
> v3 完整命令/契約/流程細節見各 child prd.md 的 DEPRECATED appendix。

#### v3 目的與邊界

**Why**：現行 `prepare --nlp` 單一入口、無法人工介入、無法迭代改善分詞品質。
目標是給無 NLP 背景的主上一個「review → set → freeze → 重標註」的資料清洗循環，
循環**只改善斷詞品質**（source lexicon），不碰翻譯對照（glossary.db）。

**What（3 命令）**：`prepare-nlp`（重標註）、`prepare-nlp-review`（LLM 候選）、
`prepare-nlp-set`（人工確認 TSV）。

**核心模型（雙 SSOT，Oracle 定案）**：
- **SSOT #1 source lexicon**（`state/<book>/source-lexicon.tsv`）——原文側詞界/詞性
- **SSOT #2 glossary.db**（source→target 翻譯對照）——**不可重建**
- **HanLP dictionary = 兩者的唯讀投影**；nlp/ch*.json sidecar 是可丟棄派生

#### v3 命令面

- **2.1 `prepare-nlp <book> [--force]`**：重建語意（清空 nlp/ 全量重標註 +
  glossary.db 錨點增量同步，逐條守則：不存在 insert / target 空 merge /
  target 非空 SKIP）；dict 組裝 = global 資產 ∪ per-book 凍結 lexicon
  （唯讀投影，per-book set 不回寫全域資產）；`rebuild_fingerprint` 判斷重跑
- **2.2 `prepare-nlp-review <book> [--chapter N]`**：LLM（cheap tier）逐章讀
  nlp json → 候選 `{source, type, reason}`（type ∈ noun/person/honorific/verb/adj）
  合併入 source-lexicon.tsv 標 pending；取證存 nlp/review-<ts>/；不寫回 json
- **2.3 `prepare-nlp-set`**：`list|confirm|freeze|unfreeze`；TSV 3 欄
  `source<TAB>type<TAB>status`；freeze 後全表視為 confirmed；永不直接寫 glossary.db

#### v3 資料契約

| 契約 | 位置 | 格式 | owner |
|---|---|---|---|
| source-lexicon | `state/<book>/source-lexicon.tsv` + `.frozen` | TSV 3 欄 | 本 meta |
| nlp json | `state/<book>/nlp/ch{N}.nlp.json` | sidecar（v9 沿用） | T01 |
| review 取證 | `state/<book>/nlp/review-<ts>/ch{N}.json` | 候選 + reason + 章節 + fingerprint | 本 meta |
| glossary.db | `state/<book>/glossary.db` | sqlite3（不可重建；錨點例外） | 既有通道 + prepare-nlp 錨點 |
| dict 資產 | `assets/glossary/{lang}.json` | `{"source": null}` 併集 | T03（v9 已 re-scope）|
| config nlp 區段 | `config.yaml` | token_mtl/token_eos + 覆寫 | T02 |

#### v3 資料流（一輪循環）

```
 ① prepare-nlp            → nlp/ch*.json（sidecar）
 ② prepare-nlp-review     LLM 逐章讀 → 候選合併入 source-lexicon.tsv (pending)
 ③ prepare-nlp-set        list → confirm → (repeat ②③)
 ④ prepare-nlp-set freeze → source-lexicon.frozen
 ⑤ prepare-nlp            清空 nlp/ → dict = 資產 ∪ 凍結 lexicon → 全量重標註
 ⑥（翻譯流程）extractor 從原文 LLM 抽 source→target 入 glossary.db（現狀不變）
```

#### v3 與 child tasks 介面（8 個）

> T01（sidecar 契約）、T02（config nlp 區段）、T03（dump 資產 + C 通道 spike）、
> T04（EOS 句界）、T05（source-lexicon.tsv 模組 + upsert_term 契約小改）、
> T06（prepare-nlp 命令：重建 + dict 組裝 + runner dictionary 注入 + 錨點同步）、
> T07（prepare-nlp-set）、T08（prepare-nlp-review）——完整表格見 2026-08-11
> 版本（git history）。v9 映射見上述 v9 段。

#### v3 關鍵實作點與風險

1. SSOT 位置：source-lexicon.tsv 在書根（nlp/ 之外）；任何命令不得刪除
2. glossary 只增不刪：錨點同步用 upsert_term；契約小改「existing.target 空 →
   直接填充不記 conflict」（store.py:428 前加判斷）
3. `_PIPE_CACHE` dictionary 污染：cache key 含 dictionary identity
4. 舊 `aggregate` key 檔：視為缺失重跑
5. review 取證與 TSV 分離：TSV 三欄 SSOT；reason 存 review-<ts>/
6. freeze 語意：一輪版本凍結，unfreeze 可解
7. LLM 輸出契約：`{candidates:[{source,type,reason}]}`；`_ask_json` 回退

#### v3 相容性與回滾

- `prepare --nlp` 舊行為保留；舊 `aggregate` key 檔不主動刪
- glossary.db 完全不受影響；source-lexicon.tsv + `.frozen` 為 SSOT，
  unfreeze/編輯即可回到上輪；nlp/ 與 review 取證為派生——重跑即恢復

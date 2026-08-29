# 主上原話語料庫（SSOT — 高熵契約重寫的唯一依據）

> 用途：本專案所有 NLP 相關任務（T03/T04/T05/T06/T07/T08/T09/meta/spec）的
> DESIGN/PRD 重寫時，主上原話與決策因果一律以此檔為準（**一字不改，含錯拼**）。
>
> 來源：HANDOFF_0812_1738 / 0812_2151 / 0812_2351 / 0813_1708 / 0813_1808 +
> `archive/08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`（意圖原典）。
>
> ⚠️ 禁止把主上意圖壓成 low-entropy 結論（主上 2026-08-13 批判：
> 「You always summary my context into low entropy text. you bad always.」）。
> 引用本檔時保留：原話全文 → 因果鏈 → 被否決選項 → 實錘出處。

---

## 1. 價值排序（所有設計的地基）

> 「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入 nlp，就是他
> 很快，還比較好。fuck you」
> 「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。以 nlp 為主，
> LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過才 80 分，我還能續修才
> 重要，才 100 分。」
> 「我高估了機器的品質」

推導：HanLP 便宜可重跑 → raw 不是資產；LLM 修正 80 分、主上續修 100 分 →
設計核心目標 = 讓主上能續修（低信心可查、修正可持久、修正後能觸發重譯）。
[出處：HANDOFF_0812_1738 §1.1-1.2, §1.7]

## 2. 引爆點：斷句不重譯 = 假閉環（T04 REDESIGN 起因）

> 「等等，我不懂 ja，所以我只能看譯出來的 zh_TW 對照上下文，猜測是不是譯錯了。
> 所以回來修正 ner，來重跑整個 PIPELINE。當然要重譯。改了斷句，不重譯，如何
> apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」

[出處：HANDOFF_0813_1708 §1.1]

## 3. per-sentence 標注需求（T09 消費端）

> 「我再重申一次，TOK / POS / NER 的 per santance output 要跟 source santance
> 一起餵給 LLM translator，以增進翻譯正確率」

[出處：HANDOFF_0813_1708 §1.2]

## 4. 方法論教訓（先 dig code / Reference 真實 API / 先讀 code 再問）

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

[出處：HANDOFF_0813_1708 §1.3/§1.6、HANDOFF_0812_1738 §1.4]

## 5. corrections 結構（kind → pos/ner_dict_tags 頂層 key）

> 「1. 全走 HanLP dict_tags, （手動白名單 + corrections 自動生成 dict_tags 形式）
> => yes, kind, from 移除 => yes
>  2. POS 修正：保持 corrections（LLM 自動，POS 無 dict_tags 手動通道） => yes
>  3. dict_tags 注入時機：prepare-nlp 重跑時注入（sidecar 直接落修正後標注） => yes」
> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

[出處：HANDOFF_0813_1708 §1.7/§1.8]

## 6. BMESO dict_tags 定案（key = N-gram，value = BMESO）

> 「I want NER's dict_tags with BMESO 標注集……dict_tags is N-gram to target NER.
> better **2 prefix + target NER** or **target NER + 2 suffix**」

[出處：HANDOFF_0812_2351 §5]

## 7. nlp_digest 窗口（三階段演進，勿只留最新）

> 「yes  nlp_digest should include -N + target_stance + +N stances NLP output?」
> （後改）「2. Yes, but I changed my mind, only +N, no -N.」

[出處：HANDOFF_0813_1708 §1.5 —— 初議 -N..+N → 改議只 +N]

> 「2. No `retranslate_context_sentences` config, use `rolling_context_segments`
>    config instead」

[出處：HANDOFF_0813_1808 §1 裁示 2 —— N 直接用既有 key（預設 6）]

## 8. 2026-08-13 三點裁示（A 案 / rolling / 翻譯輸入戳記，一字不改）

> 「1. A：dict identity（手動白名單 + corrections ner_dict_tags 的 revision/hash）
>    併入 analyzer_id_for 複合身分
>  2. No `retranslate_context_sentences` config, use `rolling_context_segments`
>    config instead
>  3. Fix and make sure nlp_digest 是「翻譯輸入戳記」 in upcoming tasks」

[出處：HANDOFF_0813_1808 §1 —— 本輪 SSOT 變更的唯一依據]

## 9. EOS 排版線索裁示（u3000 佔位保護，重排願景）

> 「[2026-08-13 主上裁示：無效舉證 + 重排願景] \u3000 是排版字符（小段落分隔 ≈ 重排
> <br/>），無關翻譯語義；『\u3000 是翻譯錯誤』為無效舉證。排版線索要保留（重排資產），
> 不是丟棄——EOS 吞掉 \u3000 是缺陷。」
> 「[主上裁示：無效舉證] …（省略號）是標點符號、也是排版，無關翻譯——EOS 拆出獨立
> … 句是正確行為（『我也覺得拆的是對的』），非雜訊。」

[出處：.trellis/tasks/08-10-T04-nlp-sentence-split/research/eos-real-corpus-evidence.md]

### 9.1 重排願景原話全文（zh-tw-full-reflow task 逐字，2026-08-13）

> 「很好，但是 `\u3000` 是排版，無關翻譯。`\u3000` 是翻譯錯誤是無效舉證。它應該被
> 斷句。開一個排版相關的 task，加入 `\u3000` 是排版的相關 todo test」

> 「`「……って言われて…」 → ['「…', '…', 'って言われて…」']` 我也覺得拆的是對的。
> 他是標點符號，也是排版，無關翻譯。排版相關的 task，加入 「…', '…', 排版的相關
> todo test」

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是小段落
> 的分隔，可以視為以後重新排版的 `<br/>`。幫我以『以後要做 zh-tw 全書重新排版』來
> 思考，盡量保留排版線索呢?」

> 「OK, rename typography task as final result 的 zh_TW 要全文重排版(可選)，所以
> 修正 T04（\u3000 保護策略 C'）並把『重排願景 + 排版線索分層』寫入 typography
> task / spec」

> 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你掰
> 出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出來，
> 我才決定。」
> （2026-08-13 13:36，msg_ff99ee038；本 task 所有「會壞」聲稱的實證基準——324 段
> join-fail、C' 5/5 實測皆由此裁示而生）

> 「Forget it, only i need is maybe mtl eos tok pos ner」
> （NLP 標注範圍收斂裁示——L5 重排語義輔助只消費這 5 種）

> 「to use 第一性原則、對抗性審查，以及 `.opencode/skills/*` propoer skills +
> global proper skills to prepare commits message……And make sure comments 通過
> 語言認知學的團隊成員 review，沒有把我在 context 對話中的意圖，太過精減，變成
> low entropy text。你應該改寫並擴展我的 context，變成 high entropy context」
> （2026-08-13 全域元指令——**寫作契約**：每一條 to-do/契約必含主上原話 verbatim
> + 推理鏈 + 否決軌跡 + 代價，禁止壓縮成單行結論）

[出處：.trellis/tasks/08-13-zh-tw-full-reflow/prd.md:94-115]

## 10. EOS 延後 / --sentence 定位（6 步規格 + 定案 1A+1B）

> 「Use `review-nlp` command to review/refine POS /NER by chapter or by stance with
> arg to override confidence level upper.」
> 「by stance = by sentence + by paragraph 都要」

[出處：T04 prd 主上原話段 / meta prd 定案 —— EOS 不綁首版，--sentence 用 SegmentRef]

## 11. v12 三硬改（sidecar 只讀 / corrections 單檔 / overlay 即時）— 決策脈絡

> 「Q1. I take A」→ v12 定案 A（保留 sidecar raw 快取，prepare-nlp 產、review/translate 只讀）
> 「Why must splited to so many json? Keep source, final update state in one json?」
> 「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」
> 「不用實證，還沒寫的 code。所以你寫不出來不會蓋掉 source key 的 code 是不是?」

[出處：HANDOFF_0812_1738 §1.3/§1.5/§1.6、HANDOFF_0812_2151 §1.1]

## 12. 架構 C：每 phase 不同模型 + 各自 dict 串接（2026-08-15 主上裁示，RD-7 地基）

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

**推導（2026-08-15 下載實測 + docs 官方數字，勿只留結論）**：
- 單任務 tok 執行時 `dict_force` **有效** ✅（UD 模型錯切「羽根/田/ゼミ」→ 強制
  重切「羽根田/ゼミ」）；對比 **MTL 的 dict_force 推理無效**（tag_tok.py
  `transform_batch` no-op 實錘）→ tok 修正通道 = 單任務 dict_force（zh/en 用）；
  **ja 走 runner 後處理**（`_apply_tok_dict`）。
- 單任務 NER 吃**已分詞 token 列表** ✅（ner_stl.ipynb 官方 pipeline 範例
  `tok → pos(input_key='tok') → ner(input_key='tok')`）→ pipeline 串接可行。
- **京都 MTL 吃外部 token 列表 → 內部重切，喂入 tok 被忽略** ❌（實錘：
  pos/kyoto 22 個 vs UD tok 21 個）→ **ja 無法「UD tok 修正後餵京都 pos/ner」**
  （對齊死結）→ **ja 全 null = 京都 MTL 整包**是唯一對齊方案（三欄位同一 tok 序列）。
- zh 選模型依 **docs 官方 F1**：COARSE_ELECTRA_SMALL_ZH 98.36%（docs 標
  「much higher than MTL」）、MSR_TOK_ELECTRA_BASE_CRF 98.68%、SIGHAN2005_PKU_
  BERT_BASE_ZH **94.86%（base 反而低）**——**大 ≠ 準**，選 ELECTRA small 系列。
- **被否決選項**（實錘依據，勿復辟）：ja 全單任務 pipeline（pos/ner 無官方 ja
  模型）/ ja tok=UD + pos/ner=京都 餵 token 列表（MTL 內部重切 → 對齊死結）/
  ja 全 UD MTL 家族（品質實錘劣於京都：羽根田女史錯切「羽根/田/女史」、ner 用
  GPE/LOC 體系、羽根田あやめ ner 錯標）/ zh 選「最大」模型（BERT base 94.86 <
  ELECTRA small 98.36）。

**落地（2026-08-15 主上 via Langs 願景）**：`config.yaml nlp.models[source_lang]`
per-phase dict；缺省 = 京都 MTL 整包（向後相容）。主上另指示（本 session）：
「You should call tok()/pos()/ner(), not pipeline」——單任務模型分開呼叫
（tok(source) → pos(tokens) → ner(tokens)）。

[出處：2026-08-15 主上原話（RD-7 session）+ 2026-08-15 下載實測 + hanlp docs 官方數字]

## 13. glossary set + gender 快捷 flag（2026-08-16 主上裁示，Q6 落地）

> 「Hey Hey, glossary --set term give it an gender aliases, like `--female` as
> `--gender 女` and other genders ?」

**推導**：主上要 `glossary set` 有 gender 快捷 flag（`--female` = `--field gender
--value 女`、`--male` = 男、`--unknown` = 未知）——不是每次都要打 `--field
gender --value 女`。**落地**：cli.py `glossary_set` 加 `--female/--male/--unknown`
三 flag（互斥，不可與 `--field/--value` 并存）；store.py `set_term_field` 顯式
覆寫（不 COALESCE、gender 值域 男/女/未知、BEGIN IMMEDIATE + rollback）。
set 後提示手動重跑受影響章節（glossary 不在 nlp_digest 內，不自動觸發重譯，
主上接受手動）。

[出處：2026-08-16 主上原話（本 session）]

## 14. Q9：舊 ner_dict_tags.manual.json 直接刪（2026-08-16 主上裁示定案）

> 「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我沒有要 併讀/遷移 呀? 我不是叫
> 你直接刪嗎?」

**決策鏈**：主上原裁示「drop `ner_dict_tags.manual.json` right now」→ AI 反駁
（實錘：代碼 4 處引用 + 真書 140B 檔存在）建議格式遷移併讀 → **被主上駁回
（直接刪）**——AI 不得自作主張把「刪」改成「併讀遷移」；主上說刪就是刪。
**落地**：移除 `resolve_dict_state` 併讀邏輯 + 刪真書舊檔
（`state/那些年_属于我的校园女神_改写/nlp/ner_dict_tags.manual.json`，含
「小熙/的/白领男 → S-PERSON」一筆隨刪除丟失）+ 測試鎖定
`test_legacy_manual_ner_file_ignored`（舊檔殘留亦被忽略，僅
`nlp_dict.manual.json` 生效）。

[出處：2026-08-16 主上原話（本 session）]

## 15. 高熵寫作契約（2026-08-16 主上再次強調，全 task 通用）

> 「You'r previous update are useless and let other AI session always misleaded.
> you bad always. And make sure update diff 通過語言認知學的團隊成員 review,
> 沒有把我在 context 對話中的意圖，太過精減，變成 low entropy text. 你應該改寫
> 並擴展我的 context，變成 high entropy context. You always summary my context
> into low entropy text. you bad always.」

**推導**：spec/prd/design 更新不得把主上原話精減成「一句結論 + 引用設計文檔」式
low entropy 摘要（誤導後續 AI session）——**必須內嵌 verbatim 原話全文 + 推理鏈
+ 被否決選項 + 代價**，並通過語言認知學 review。本 session 教訓：先前 flow-diagrams
架構 C 段寫成「主上原話見 design.md §1.6」的引用式，被主上判 useless——spec 必須
自足（verbatim 內嵌，不指涉別檔）。

[出處：2026-08-16 主上原話（本 session）]

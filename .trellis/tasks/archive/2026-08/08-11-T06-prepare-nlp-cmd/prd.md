# PRD — prepare-nlp 命令 v12：標注 + LLM 修正 POS + corrections.json 寫入 + dict_tags 投影（RE-SCOPED）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-13）：REDESIGN CURRENT / v12 historical / v9 RE-SCOPE, v3 DEPRECATED**。
> **現行契約 = 下方 [REDESIGN 影響（2026-08-13）](#redesign-影響2026-08-13) 段**（主上
> 2026-08-13 redesign 後 SSOT，見 T04 prd「REDESIGN 定稿」段）；v12 全檔（§1-§9
> + Appendix A/B）標 `[DEPRECATED by REDESIGN（2026-08-13）]` historical snapshot，
> 保留決策軌跡不刪，**不得視為現行可執行契約**。
> 原 v3 職責「清空 nlp/ 全量重建 + HanLP dict 注入 + glossary.db 錨點同步」已
> 作廢（v3 方向整條被 v9 取代）；v9 把本任務 re-scope 為 prepare-nlp 命令
> （HanLP 標注 → LLM 修正 POS → correction ledger 寫入 → overlay 重建 sidecar）；
> **v12 再改三處**：sidecar = **只讀 raw**（不覆寫）、correction ledger =
> **corrections.json 單檔**（POS+NER 帶 kind）、overlay = **消費端即時純函數
> 不落盤**（本命令**不 overlay 寫回 sidecar**，cli.py 原 608-610 已刪）。本任務
> 並**承接主上 BMESO dict_tags 投影契約**（2026-08-12 定案，T06 實作注入端）。
> v9 原 PRD 全文保留於 **Appendix A（DEPRECATED，Deprecated by v12）**；v3
> 全文保留於 **Appendix B（DEPRECATED）**。不刪決策軌跡。
>
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （意圖原典 §8 v12 + 主上原話 + §8.6 BMESO dict_tags 定案）+ meta design.md
> §2.1 + `flow-diagrams.md` 圖 2/圖 3（v12）+ HANDOFF_0812_2351.md §2/§5。

---

## REDESIGN 影響（2026-08-13）

> 主上 2026-08-13 多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進
> translator + nlp_digest 失效重譯機制**」。本任務（prepare-nlp 命令）契約
> 同步更新。**SSOT = `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段**。
> 本段為現行契約；下方 v12 語（NER 走 corrections ner entry）標
> `[DEPRECATED by REDESIGN（2026-08-13）]`，保留軌跡不刪。

### 本任務對應契約（照抄 SSOT，HIGH-ENTROPY 不精減）

**契約 3：NER 修正通道 = HanLP dict_tags（全走）**

**主上方法論原話（為何全走 dict_tags、勿猜格式——本段是因果根）**：

> 「Why from? I don't need `from`」
> 「Why `["O","O","O","O","S-PERSON","O","O","O","O","O","O","O","O"]`?
>    Maybe -2, target or target +2」
> 「FUCK, can you reference HanLP usage, don't guess and adding suck keys usless.
> `https://github.com/hankcs/HanLP/blob/doc-zh/plugins/hanlp_demo/hanlp_demo/zh/ner_stl.ipynb`
> It's only `ner.dict_tags = {('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`」

[出處：master-quotes.md §4（HANDOFF_0813_1708 §1.3/§1.6、HANDOFF_0812_1738 §1.4）]

**因果拆解（勿精減為「用 dict_tags」結論，缺一步都誤判）**：
1. 主上先質疑 **`from` 欄位**——「Why from? I don't need `from`」。NER
   dict_tags 是 N-gram 覆寫，無「現標注 == from 防錯位」需求（那是 **POS**
   LLM 全書自動修正才要的，見契約 4）；`from` 是 POS 通道的欄位，NER 不要。
2. 主上再質疑 **全句 13 元素陣列**（`["O",...]`）——「Maybe -2, target or
   target +2」：不需要全句長度對齊，只要 **target 帶局部前後文**的 N-gram
   就夠（帶前後文是為避免 target 單詞在全書其他位置被同詞異義誤覆寫）。
3. 主上要求 **reference HanLP 官方 usage，勿猜 + 勿加無用 key**——官方
   ner_stl.ipynb 只有 `ner.dict_tags = {('名字', '叫', '金华'): ('O','O',
   'S-PERSON')}`：**key = N-gram tuple、value = 等長 BMESO tuple**，別無其他
   欄位。自造 `from` / 全句陣列 = 「guess and adding suck keys usless」。

**實錘出處（勿猜格式，先 reference 官方）**：`Tagger.dict_tags` setter
（tagger.py:205-225，key 支援 str/tuple、value 支援 str/等長 tuple）、
`TupleTrieDict.parse_longest`（trie 連續 n-gram 最長前綴匹配，tagger.py:185-191
純覆寫）、官方 ner_stl.ipynb cell 9 `{('名字','叫','金华'): ('O','O','S-PERSON')}`、
本地 MTL tasks dict `multi_task_learning.py:111` + `tag_ner.py:110`。

- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`）。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案：
  「dict_tags is N-gram to target NER. better 2 prefix + target NER or target
  NER + 2 suffix」，出處 master-quotes.md §6）；value = 與 key 等長 BMESO
  tuple（`{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- **無 kind、無 from**（見上因果 1/3；dict_tags 純覆寫，
  longest-prefix-matching，tagger.py:185-191）。
- 注入時機 = **prepare-nlp 重跑時**（sidecar 落 dict 修正後標注；寫入者仍僅
  HanLP runner，sidecar 契約不破）。

**失效觸發（主上裁示 A 案，2026-08-13）——dict identity 計算職責 = 本任務**：

> 「1. A：dict identity（手動白名單 + corrections ner_dict_tags 的 revision/hash）
>    併入 analyzer_id_for 複合身分」

[出處：master-quotes.md §8 裁示 1（HANDOFF_0813_1808 §1）]

- **dict identity 計算職責 = T06 注入端**：`dict_identity = hash(手動白名單 +
  corrections `ner_dict_tags` revision/內容)`，**由本任務計算並提供** T04
  runner `analyzer_id_for` 併入 `analyzer_id` 複合身分
  （`"<mtl>|eos:<eos>|dict:<dict_identity>"`；空 dict → 不附加、analyzer_id
  與現況 byte 相同、向後相容，既有 sidecar 不失效）。
- **T04 已落地（2026-08-13 實作完成，本任務接縫端確定）**：T04 runner
  `analyzer_id_for` 已收 `dict_identity` 參數併入複合身分（`trans_novel/nlp/
  runner.py`，含空 dict byte 相同單測）——**本任務只需計算 dict_identity 值並
  傳入**，不再需要改 runner 簽名。dict 失效鏈端到端（dict 變 → analyzer_id 變
  → sidecar 重標註 → nlp_digest 變 → 重譯窗口）在 T04 側的 consumer wiring
  （config-derived aid 感知 dict）仍屬本任務，T04 以
  `test_dict_augmented_sidecar_requires_t06_consumer_wiring` 明示接縫未閉合。

**A 案狀態表（2026-08-13 實證，勿混淆「簽名已就緒」與「接線未閉合」）**：

| 狀態 | 項目 | 出處（實錘） |
|---|---|---|
| **DONE** | runner 簽名已接受 `dict_identity`（`analyzer_id_for` 併入複合身分，空 dict byte 相同） | `trans_novel/nlp/runner.py:97-136,174-237` |
| **TODO** | **resolver injection into 三 consumer**——同一 `dict_identity` 必須傳入 ① HanLPRunner（orchestrator.py:694-697 未傳）② `_load_lexical_evidence`（orchestrator.py:403-405 只算無 dict 的 aid）③ `_nlp_digest_map`（orchestrator.py:427-431 未傳） | orchestrator.py:694-697,403-405,427-431 |
| 實測 | `digest_map is None` 明確重現斷鏈 | tests/test_nlp_digest.py:407-427（`uv run pytest tests/test_nlp_digest.py -q` → 19 passed） |

- **A 案的歷史脈絡（勿當新機制看待——這是被丟掉的失效鏈起點找回來）**：v9
  曾有 `rebuild_fingerprint = hash(source_digest + analyzer_id + dict_identity)`
  （見本檔 Appendix A v9 Background、Appendix B v3 Requirements 3），但被
  **v12 作廢時一起丟掉**——A 案 = 把這個失效鏈起點**復活**，不是新發明。
  **P0 審查發現**（舊契約下的假閉環）：改 NER dict → prepare-nlp →
  `nlp_chapter_is_valid`（source_digest + analyzer_id 不變）→ 章節被 skip
  （runner.py:363-366）→ sidecar NER 原樣 → digest 不變 → 重譯永不觸發
  （**主上引爆點場景做無用功**，見 T04 契約 3 A 案歷史脈絡）。
- **失效鏈（本任務提供起點，T04 收尾）**：dict 變 → analyzer_id 的 dict 段變
  → `nlp_chapter_is_valid` 判無效 → sidecar 重標註 → NER 變 → nlp_digest 變
  → 重譯窗口（T04 契約 6 失效鏈起點）。
- NER 修正不需 overlay（dict_tags 已落 sidecar）。

**契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind**
```json
{"revision": 7, "refined": {"3": {"kinds":["pos","ner"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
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

### 本任務職責變化（REDESIGN）——★ NER dict_tags 注入端 = T06 職責

- ★ **NER dict_tags 注入端 = T06 職責**（主上原話）——**手動白名單 +
  corrections `ner_dict_tags` 合流** → `pipe.tasks["ner/..."].dict_tags` 注入
  （MTL tasks dict 實錘 `multi_task_learning.py:111`、`tag_ner.py:110`、
  `tagger.py:185-231`）。
- **BMESO + N-gram key**（主上原話：「I want NER's dict_tags with BMESO
  標注集……dict_tags is N-gram to target NER. better 2 prefix + target NER 或
  target NER + 2 suffix」）。
- **注入時機 = prepare-nlp 重跑時**：sidecar 落 dict 修正後標注；寫入者仍僅
  HanLP runner，sidecar 契約不破。
- **來源 = corrections `ner_dict_tags`（頂層 key）**，非 v12 的 corrections
  ner entry（kind=ner）。T05 產 `ner_dict_tags` 形狀資料，T06 合流手動白名單
  後注入。
- ★ **dict identity 計算 = T06 職責**：`hash(手動白名單 + corrections
  `ner_dict_tags` revision/內容)`，計算後提供 T04 runner `analyzer_id_for`
  併入複合身分（契約 3 A 案，完整因果見上）。
- NER 修正不需 overlay（dict_tags 已落 sidecar）——本命令的 dict_tags 注入
  是唯一 NER 修正通道。

### dict identity 端到端契約（唯一注入 API，P0-3 三 consumer 接縫，2026-08-13）

> 審查 P0-3（review-2026-08-13-prd-design.md §2 P0-3）：`runner/analyzer_id_for`
> 已接受 dict_identity（runner.py:97-136,174-237），但 runner 建立未傳入
> （orchestrator.py:694-697）；兩個 consumer validity check 只算無 dict 的
> analyzer_id（orchestrator.py:403-405,427-431）。實測 tests/test_nlp_digest.py:407-427
> 明確重現 `digest_map is None`。本段寫死**唯一注入 API**，閉合端到端接縫。

**唯一注入 API = `resolve_ner_dict_state(store) -> (dict_tags, dict_identity)`**
（T06 注入端提供），涵蓋五項：

1. **載入 `ner_dict_tags` list → tuple dict**：讀 corrections `ner_dict_tags`
   （on-disk list-of-objects `[{tokens, tags}]`）→ 轉 HanLP API 層
   `dict[tuple[str,...], tuple[str,...]]`
   （`{('前詞1','前詞2','秀一くん'): ('O','O','S-PERSON')}`）。load 與
   projection 兩層表示不可混（P1-1 兩層 API——load 回 on-disk shape，
   projection 才轉 tuple dict）。
2. **合併手動白名單**：`state/<book>/nlp/ner_dict_tags.manual.json`（同
   `ner_dict_tags` 形狀 list-of-objects）併入 generated。**相同 token tuple
   衝突規則 = manual-over-generated**（人工白名單為最高權威）；canonical sort
   後產 dict identity（identity hash 涵蓋 canonical bytes，P2-4）。
   > **merge rule 來源標記 [INFERRED]**：manual-over-generated / conflict error
   > （manual 內重複 key → 報錯，不靜默覆寫）/ canonical sort 為設計收斂結論，
   > **非主上原話 verbatim**（review-2026-08-13-prd-design.md:61 只證明舊規格缺
   > owner，不證明「manual 勝」是主上明示）。推導與否決軌跡：**被否決
   > generated-over-manual**——LLM 新建議（80 分草稿）覆寫主上手動白名單（100 分
   > 續修入口），人工判定被機器遮蔽且無法確定性撤銷；manual 勝代價 = 人工舊判定
   > 可遮蔽新生成結果（須人工改 manual 才撤銷），但 100 分 > 80 分價值排序
   > （master-quotes §1）可接受。**被否決同 key 一律 fail**——阻塞主上續修入口
   > （新判定無法寫入）；改保留既有 + conflict 回報（沿 upsert_ner_dict_tag 語意）。
   > 若未來有主上原話反證，以此標記為準更正。
   **manual 檔 read/write 收斂至 ledger（2026-08-15 ora-1 二輪 P1-b）**：
   `load_manual_ner_dict_tags(path)` / `write_manual_ner_dict_tags(path, entries)`
   （ledger.py，逐條 `_validate_ner_tag_item` 驗證 + `write_json_atomic`）。
   **因果鏈**：原 CLI（`fix-nlp`）只驗證 manual 檔頂層是 list、`existing = loaded`
   原樣保留——`[{}]` 等畸形 item 通過頂層檢查後被原子寫回，`fix-nlp` 回報成功；
   直到本注入端 `_validate_ner_tag_item` 才炸 `invalid_ner_dict_tags:tokens`
   （錯誤延遲、命令卻已說成功）。**否決的替代方案**：① 靜默過濾畸形 item → 否決
   （沿用 legacy migration「資料不靜默丟失」政策 [INFERRED]，出處 P0-2 共享表
   flow-diagrams.md:145-180——資料不得無聲丟棄）；② 保留到注入端再炸 → 否決（延遲
   失敗 + fix-nlp 假成功，主上續修入口須當下可知）。採 **fail-fast 當下驗證**：
   畸形檔在 fix-nlp 當下 ValueError 中文訊息 + Exit(1)；T06 合流前仍先經 load
   驗證（缺檔 → 空清單）。
   [出處：ora-1 二輪高階審查發現（2026-08-15），**非主上裁示**——agent 發現不得
   偽裝成主上原話；修補已由 tre-1 落地並測試鎖定。人工白名單的 CLI 入口 =
   `fix-nlp` 命令（T08 落地；錨定消歧 + 全書共享語境擴散，契約見
   flow-diagrams.md 契約 3「fix-nlp 命令 + 錨定消歧契約」）。]
3. **NER task setter 注入**：`pipe.tasks["ner/..."].dict_tags = {...}`（MTL
   tasks dict 實錘 `multi_task_learning.py:111`、`tag_ner.py:110`、
   `tagger.py:185-231`）。
4. **cache key 含 dict identity**：pipe/analyzer cache key 附加
   `dict:<dict_identity>`，防跨書/跨 dict 污染（空 dict → 不附加、與現況 byte
   相同、向後相容，既有 sidecar 不失效）。
5. **同一 identity 傳給 runner 與所有 `analyzer_id_for` consumer**：
   `HanLPRunner(..., dict_identity=...)`、`_load_lexical_evidence`、
   `_nlp_digest_map` 三處共用同一個 `dict_identity`，併入 `analyzer_id`
   複合身分（`"<mtl>|eos:<eos>|dict:<dict_identity>"`）。

**端到端 acceptance**：改 dict → sidecar 重標註（`nlp_chapter_is_valid` 命中新
analyzer_id）→ consumer 判有效 → digest 非 None（`_nlp_digest_map` 不再回
None）→ 僅 `k..k+N` 重譯（T04 契約 6 窗口）。

### Legacy NER migration（T06 職責，2026-08-13 主上裁示）

> **主上「空想 error 不參與決策」原話（verbatim，一字不改）**：
>
> > 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是
> > 你掰出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。
> > 找出來，我才決定。」
>
> [出處：review-2026-08-13-prd-design.md:34-40（引 master-quotes.md §9，主上
> 2026-08-13 13:36）——本 migration 政策的一切「不自動猜」裁示皆由此立]

**P0-2 決策鏈（high-entropy，勿精減為「不猜 N-gram」結論）**：

1. **審查發現**：舊 NER entry 只存 `target/from/to/occurrence`（T05
   prd.md:218-227），**缺 N-gram context**——新 dict_tags 需要 `2 prefix +
   target` 或 `target + 2 suffix` N-gram（T05 prd.md:35-43,69-85）。
2. **否決自動猜**：因「空想 error 不參與決策」，任何自動猜 N-gram 轉換都是無
   實證的空想——現無真實 corrections 語料（state/ 未見 corrections.json），
   無需為未證實資料做兼容轉換。審查硬性門檻：缺出處標 `[INFERRED]` 不參與決策。
3. **分工**：**migration 執行者 = T06**（非 T05）——T05 只落「可人工轉換清單」
   `state/<book>/nlp/legacy_ner_migration.json`，T06 讀清單 + **以 sidecar token
   序為實錘出處**重建 N-gram（sidecar raw 是唯一可信 context 來源）。
4. **人工 review 成本代價**：舊 NER 修正進新 dict_tags 通道需人工重核
   （review-nlp / 手改 `ner_dict_tags.manual.json`），**代價 = 主上/人工逐條
   review 時長**；相較自動猜轉換的「瞬間完成」是**正確但較貴**的路——因自動猜
   會把無出處的錯誤資料模型重引入，長期代價更高（假閉環、重譯永不觸發）。

**流程**：
1. 讀 T05 落的遷移清單 `state/<book>/nlp/legacy_ner_migration.json`（含
   chapter/text_index/segment_index/token 定位）。
2. 讀對應 sidecar raw 輸出，在 occurrences 位置的 token 序列取 **2 prefix +
   target**（或 **target + 2 suffix**）重建 N-gram（以 sidecar token 序為出處）。
3. 產候選 `ner_dict_tags`（BMESO tuple）→ 人工 review（`review-nlp --show-low`
   / 手改 `ner_dict_tags.manual.json`）後寫入。
4. 不接受任何自動猜 N-gram 轉換；無 sidecar 出處的 entry → fail-fast
   （`invalid_corrections:legacy_entries_requires_manual_migration`）。

**驗收**：migration 後 `ner_dict_tags` 命中 sidecar NER 改變的實證——該 occurrence
側 sidecar NER 由 dict 覆寫、analyzer_id dict 段變、digest 非 None、窗口重譯。

### 衝突舊語標記（v12 → REDESIGN）

- **[DEPRECATED by REDESIGN（2026-08-13）]** §0.4/§1/§2.2/§2.3/§3/§5 之「NER
  dict_tags 來源 = corrections ner entry（kind=ner，to 為 msra span label，
  投影轉 BMESO）」→ NER 來源改為 corrections `ner_dict_tags`（頂層 key，
  本身就是 N-gram → BMESO 映射，直接注入，無 kind/from）。
- **[DEPRECATED by REDESIGN（2026-08-13）]** §5「來源條目 scope=global 且
  confidence ≥ threshold」之 NER 過濾語意 → `ner_dict_tags` 是等長 tuple
  映射、**無 confidence 語意、全注入**（POS `pos` 條目仍保留 confidence
  門檻過濾）。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「review-nlp 才修 NER」→ REDESIGN
  後 prepare-nlp 的 NER dict_tags 注入**正是 NER 修正主通道**（手動白名單 +
  corrections ner_dict_tags 合流）；v12「prepare 只修 POS」語意已不復存在。

---

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是
> 小段落的分隔，可以視為以後重新排版的 `<br/>`。」（主上原話，一字不改）
>
> NLP 產物是**全書重排資產**：tok/pos/ner（L5）在重排時作語義輔助。契約 SSOT：
> `.trellis/spec/backend/layout-clues-reflow.md`（排版線索分層 L0-L5）。

**對本 task 的意義**：CLI 命令面。主上對 `--paragraph P` 的定義原話（Oracle review
2026-08-12 修正）——「章內第 P 個連續塊（text_segments 依序包進 token 上限的批次），
不是自然段」：重排願景下「真自然段 = 源文空行分隔」是 L1 段落層的升級點（T04 EOS
之後的候選），CLI 文案用「塊 (chunk)」不稱「段」。NER dict_tags 主上裁示 BMESO
標注集 + N-gram（2 prefix + target NER / target NER + 2 suffix）——L5 標注格式
（HANDOFF_0812_2351，主上原話）。

## 0. 主上原話（v12 決策依據，勿再犯——high-entropy 意圖，非轉述）

> 主上批評過去 AI：「You always summary my context into low entropy text.
> you bad always.」——本檔目的 = 讓未來 AI 重演主上思考，非只看結論。

### 0.1 為何 sidecar 只讀（價值排序，主上原話）

> **「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
> nlp，就是他很快，還比較好。fuck you」**
>
> **「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。
> 以 nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過
> 才 80 分，我還能續修才重要，才 100 分。」**

[出處：master-quotes.md §1（HANDOFF_0812_1738 §1.1-1.2, §1.7）——逐字全文，含錯拼
「fuck you」]

**推導（非原話，價值排序）**：NLP(60) < LLM auto-fix(80) < 主上續修(100)。
HanLP 快、便宜、本地、可隨時重跑；**raw（sidecar baseline）不是資產，貴的是
LLM（cloud）**。所以 prepare-nlp 不必保護 raw、不必 overlay 覆寫 sidecar——
修正只落在 corrections.json，sidecar 保持只讀 raw baseline。

### 0.2 為何 corrections.json 單檔（主上原話）

> **「Why must splited to so many json? Keep source, final update state in
> one json?」**

——prepare-nlp 寫入的修正載體 = **corrections.json 單檔**（POS+NER 靠 kind），
不是 pos.json/ner.json 雙檔。

### 0.3 為何 NER dict_tags 用 BMESO + N-gram（主上定案，T06 交接核心）

> **「I want NER's dict_tags with BMESO 標注集……dict_tags is N-gram to
> target NER. better 2 prefix + target NER 或 target NER + 2 suffix」**

——**本命令承接此定案實作注入端**（見 §5 完整契約）。

### 0.4 對 T06 的直接含義

- prepare-nlp = HanLP 標注 → **sidecar raw（只讀，不覆寫）** → LLM 全書修正
  POS（filter kind=pos）→ **corrections.json**（高 confidence 自動寫、低
  confidence 帶 key 留）。
- **不 overlay 寫回 sidecar**（cli.py 原 608-610 已刪）；overlay 是 translate
  消費端即時純函數（T09 接線）。
- **dict_tags 投影注入是 T06 的職責**——從 corrections 生成 HanLP dict_tags
  （POS 用 pos tag；NER 用 BMESO N-gram）。

---

## [DEPRECATED by REDESIGN（2026-08-13）] v12 historical snapshot（§1-§9）

> **⚠️ historical：以下 §1-§9 為 v12 契約 snapshot（2026-08-12 定案），已整體被上方
> [REDESIGN 影響（2026-08-13）](#redesign-影響2026-08-13) 段取代，保留決策軌跡不刪。
> **未衝突的 POS 基底（維持現行）**：LLM 全書修正 POS（filter kind=pos）、
> `corrections.json` 單檔、sidecar 只讀 raw 不覆寫、refine 冪等（kinds +
> source_digest 全匹配）、overlay 消費端即時純函數——這些在 REDESIGN 下**仍然成立**，
> 未來實作以此為基。
> **已廢 NER 內容（dict_tags 取代）**：v12「corrections ner entry（kind=ner，
> to 為 msra span label，投影轉 BMESO）」「NER 也走 corrections overlay/refined」
> 「prepare 只修 POS、review-nlp 才修 NER」——REDESIGN 後**全部作廢**，NER 唯一通道
> = HanLP dict_tags 注入（手動白名單 + corrections `ner_dict_tags` 頂層 key，等長
> N-gram → BMESO tuple，無 kind/from，見上方契約 3）。§5 dict_tags 投影契約中的
> **POS word→tag 注入路徑亦作廢**（P0-1：第二條注入路徑製造雙重真相；POS 只走 overlay）。

## 1. Goal（v12）

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令
`trans-novel prepare-nlp <book> [--confidence X]`：HanLP tok/pos/ner per
chapter（現有 runner 邏輯不改——**註（T04，2026-08-13）：runner 已由 T04 擴充
EOS 句界投影；EOS 停用（預設 `token_eos: auto`）輸出與先前 byte 相同，T06
測試不受影響**）→ **寫 sidecar raw（只讀 baseline）** → LLM
全書自動修正 POS（filter kind=pos）→ 套用規則寫入 **corrections.json**（conf ≥
門檻自動寫；低 conf 留 key 不套用）→ **從 corrections 生成 HanLP dict_tags 投影
（NER BMESO N-gram；`[DEPRECATED by REDESIGN（2026-08-13，P0-1）]` POS word→tag
基底——POS 只走 corrections overlay（meta prd.md 契約 4），僅 NER 走 dict_tags）**。
**不 overlay 寫回 sidecar**。
冪等（兩層，Oracle review 2026-08-12）：HanLP 層 sidecar digest 未變 → 跳過
重標註；**LLM refine 層以 corrections `refined[chapter]`（kinds + source_digest
全匹配）判斷**——既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass
（見 Requirement 6）；`--force` 強制重跑 refine。

**不做（v3 舊職責作廢）**：glossary.db 錨點同步、source-lexicon.tsv、freeze、
HanLP dict 注入重標註、清空 nlp/ 全量重建、overlay 覆寫 sidecar。

---

## 2. Background（證據 / 約束）

### 2.1 v9→v12 為什麼改（決策軌跡核心，Oracle P0 + 主上原話）

| # | v9（被推翻） | v12（主上定案 A） | 為何改 |
|---|---|---|---|
| ① | overlay 確定性重建並覆寫 sidecar | **sidecar = 只讀 raw**；本命令不 overlay 寫回 | Oracle P0：overlay 覆寫唯一 raw baseline → 無法由 corrections 確定性重建、from-match 失效；主上「HanLP 跑一次很貴 => no true」——raw 非資產不需保護 |
| ② | 寫 correction ledger pos.json/ner.json 雙檔 | 寫 **corrections.json 單檔** | 主上「why so many json」 |
| ③ | dict_tags 投影 = word→tag 純映射（NER 也 word→tag） | POS 用 pos tag 基底；**NER 用 BMESO + N-gram** | 主上 2026-08-12 定案（§0.3） |

### 2.2 主上 6 步規格第 2-3 步（意圖原典 §0.3，一字不改）

> 「Use HanLP to token / POS / NER. use LLM to 修正/回寫 POS 標注（POS.json
> 可能是 nlp JSON 的側車檔，或 HanLP 的 POS 詞典）by all book。with default
> confidence level upper (should be in config.yaml)」

——v12 下「POS.json 側車檔」已由主上定案改為 **corrections.json 單檔**
（§0.2）；prepare-nlp 只修 POS（kind=pos），review-nlp 才修 POS+NER。

### 2.3 Oracle 審查（意圖原典 §2 + HANDOFF §2）

| # | Oracle finding | 裁定 | 對 T06 的含義 |
|---|---|---|---|
| ① | confidence 不進 sidecar（V1 不遷移） | 接受 | confidence/provenance 只寫 corrections |
| ② | metadata 不能直接作 dict_tags | 接受 | corrections = SSOT；T06 生成投影 |
| ③ | fix 必帶 occurrence + from-match | 接受 | 修正條目帶四元定位 |
| ④ | prepare 只 filter kind=pos | 接受 | prepare-nlp 不修 NER（review-nlp 才 pos+ner）|
| ⑤ | LLM 重跑隨機 | 接受 | corrections revision + 消費端確定性 overlay |
| ⑥ | implement 全 mock 無真實驗證 | 接受 | 真 HanLP + 真 provider smoke |
| P1-3 | `--force` 名實不符 | 接受（主上 A 案） | cli.py:712 `skip_refined=not force`（--force 強制重跑 refine）|
| P1-4 | 投影丟失 kind | 降級 P2 | kind 語意由 T06 定義注入端（本任務）|

### 2.4 套用規則（prepare-nlp 與 review-nlp 共用，全自動 C5）

- confidence ≥ 門檻（config `confidence_upper` default 0.9 或 `--confidence`
  覆蓋）→ 寫 corrections（upsert，revision+1；同 target+kind+occurrence 衝突
  → 高 confidence 勝，低者記 comment）
- confidence < 門檻 → 留 corrections 帶 key，**不套用**（`--show-low` 可掃，C6）
- scope=global 且無歧義 → 全域條目（**升 dict_tags 投影**）；scope=local →
  僅列舉 occurrence 套用

### 2.5 corrections.json 產物契約（完整，from flow-diagrams 圖 2）

`state/<book>/nlp/corrections.json`（單檔，POS+NER 帶 `kind`）：

```json
{"schema_version": 1, "revision": 7,
 "refined": {"3": {"kinds": ["pos"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
 "entries": [
  {"kind": "pos", "target": "ペニス", "to": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."}]}
```

- `occurrences`：chapter/**text_index**/segment_index/token 四元（與 SegmentRef
  同構）；from-match 驗證；**P1-1：pos 與 ner 的 from 皆必填**。
- `refined[chapter]` 綁 **source_digest**（P1-2）：kinds + source_digest 全匹配
  才視為已 refined；源文變更 → digest 變 → LLM refine 重跑；缺 digest 舊
  record → 重跑。
- **load_corrections 嚴格校驗（P1-5）**：對已存在檔一次驗 schema_version /
  revision / refined / entries，不符 `ValueError("invalid_corrections:<reason>")`
  ；**不做 setdefault 寬容**（主上人工續修入口）。

### 2.6 舊「prepare-nlp-set / source-lexicon / freeze」為何作廢（v3 → v9）

- v3 方向：人工 refine glossary → dump source-lexicon.tsv → freeze → HanLP dict
  注入反哺斷詞。
- 主上第三次糾正把方向改為「LLM 自動修正 POS/NER 標注 + translator 直接吃」
  （意圖原典 §0.3 6 步規格）。prepare-nlp-set / source-lexicon / freeze /
  HanLP dict 注入重標註全部作廢。
- **注意**：本任務的「dict_tags 投影」是給 HanLP 的**輔助注入**（主上 BMESO
  定案），不是 v3 的 lexicon 凍結反哺——兩者語意不同，勿混淆（見 §5）。

---

## 3. Requirements（v12）

1. CLI：`trans-novel prepare-nlp <book> [--confidence X]`；沿用 `.run.lock`
   跨進程鎖
2. **HanLP 標注**：per chapter tok/pos/ner（現有 runner 邏輯不改——**註
   （T04，2026-08-13）：runner 已由 T04 擴充 EOS 投影，`token_eos: yes` 時
   sidecar 增 `segments[].sentences` 可選欄位；停用時 byte 不變**，
   `HanLPRunner.run_document` runner.py:141-178）→ **寫 sidecar raw baseline
   （只讀，不覆寫）**
3. **LLM 修正 pass**（全書，per chapter batch，**kinds=["pos"]**——Oracle #4；
   tier = config `refine_tier`；輸入 = source text + HanLP pos/ner + tok +
   tagset 白名單提示（CTB/npcmj）；輸出 = fixes[] 必帶 occurrence）：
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
4. **套用規則**（全自動）：conf ≥ 門檻寫 corrections（T05 模組 upsert）；< 門檻
   留 corrections 帶 key 不套用；scope=global 升 dict_tags 投影（見 §5）
5. **dict_tags 投影注入**（主上 BMESO 定案，T06 實作注入端）：從 corrections
   生成 HanLP dict_tags——**僅 NER**（`ner_dict_tags` → BMESO + N-gram tuple
   key，§5 完整契約）→ `hanlp.load(dictionary=...)` / Tagger.dict_tags setter
   注入。**`[DEPRECATED by REDESIGN（2026-08-13，P0-1）]` POS word→tag 基底
   （T05 `to_dict_tags_projection`）**——POS 只走 corrections overlay（meta
   prd.md 契約 4），不經 dict_tags 注入；第二條注入路徑製造雙重真相。
6. **冪等**（Oracle review 2026-08-12 修正——**digest skip ≠ LLM refine 已跑**）：
   - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註
   - **LLM refine 層：以 corrections `refined[chapter]`（kinds + source_digest
     全匹配）判斷**，非 sidecar digest——既有有效 sidecar（如 `prepare --nlp`
     產出、未跑過 refine）digest 不變**仍須完成全書 LLM pass**；缺 digest 舊
     record → 重跑；`--force` 強制重跑 refine（cli.py:712
     `skip_refined=not force`，P1-3）
   - 無 sidecar / 舊 `aggregate` key → 視為缺失重跑（baseline + refine 皆跑）
7. **安全守則**：**sidecar 寫入者僅 HanLP runner**（寫 raw baseline）——
   apply_fixes / overlay / review-nlp **不得寫 sidecar**（cli.py 原 608-610
   已刪）；V1 schema 不遷移、不寫 confidence；glossary.db / chapters /
   manifest 一律不動
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段（T02 產物）+ confidence_upper
   /refine_tier/refine_batch_size（T03 擴充）；無區段 = 現狀（auto）

---

## 4. 技術決策（v12）

- **D1（sidecar 只讀 raw，主上定 A）**：sidecar = HanLP runner 唯一寫入的 raw
  baseline；本命令**不 overlay 寫回**（cli.py 原 608-610 已刪）；overlay 由
  translate 消費端即時純函數（T09 接線）。raw 非資產，貴的是 LLM。
- **D2（修正載體單檔）**：寫 **corrections.json**（POS+NER 帶 kind），非
  pos.json/ner.json 雙檔。回應主上「why so many json」。
- **D3（半自動）**：confidence ≥ 門檻自動寫 corrections；< 門檻帶 key 留
  corrections（不套用）；`--show-low` 轉主上檢視。沿 repo glossary
  conflicts/resolve 模式。
- **D4（LLM fixer）**：`nlp/refine.py` 共用核心（prepare/review-nlp 同用），
  per chapter batch，`_ask_json` 結構驗證，失敗回退不中斷；fix 必帶 occurrence
  （四元 + from-match）。`apply_fixes` 只寫 corrections。
- **D5（冪等兩層）**：HanLP 層 digest 未變跳過重標註；refine 層以
  `refined[chapter]`（kinds + source_digest 全匹配）判斷；`--force` 強制重跑。
- **D6（dict_tags 注入，主上 BMESO 定案）**：從 corrections 生成 HanLP
  dict_tags——POS word→tag 基底 + **NER BMESO N-gram**（§5）。

---

## 5. T06 dict_tags 投影契約（主上 2026-08-12 定案，本任務實作注入端）

> 主上原話：「I want NER's dict_tags with BMESO 標注集……dict_tags is N-gram
> to target NER. better **2 prefix + target NER** 或 **target NER + 2 suffix**。」
> 證據（HanLP 官方）：`Tagger.dict_tags` setter（tagger.py:205-225，key 支援
> str/tuple、value 支援 str/等長 tuple）、`TupleTrieDict.parse_longest`
> （dictionary.py，trie 連續 n-gram 最長前綴匹配）、demo_ner_dict.py /
> ner_stl.ipynb cell 9 `{('名字','叫','金华'): ('O','O','S-PERSON')}`。

- **key = N-gram tuple**（分詞後 token 序列；trie 匹配要求**連續相鄰才命中**；
  單 token 亦可為 `str`）：
  - **2 prefix + target**：`{('前詞1', '前詞2', '實體詞'): ('O', 'O', 'S-TYPE')}`
  - **target + 2 suffix**：`{('實體詞', '後詞1', '後詞2'): ('S-TYPE', 'O', 'O')}`
  - 帶前後文是為避免同詞異義（target 單詞在全書其他位置被誤覆寫）。
- **value = 與 key 等長的 tag tuple**，每 token 一 tag。**NER 用 BMESO 標注集**
  （Begin/Middle/End/Single/Outside；HanLP 內部稱 IOBES，等價）——單 token
  實體標 `S-{TYPE}`、非實體標 `O`、多 token 實體才用 `B/I/E` 拆分。
- **label 來源與 from 的用法**：corrections ner 條目的 `to` 為 **msra span
  label**（PERSON/LOCATION/ORGANIZATION/...），投影時轉 BMESO `S-{to}`（或
  多 token 時 B/I/E 拆分）。**投影不需要 `from`**——from-match 驗證已在
  apply_fixes/overlay 完成；dict_tags 是注入建議，HanLP 只按 n-gram 匹配覆蓋，
  無 from-match 概念。**POS 投影 value 直接用 pos tag**（無 BMESO；
  `{('詞1','詞2'): ('tag1','tag2')}`）。
- **來源條目**：scope=global 且 confidence ≥ threshold（與 overlay 同一門檻
  語意）；local 不入投影；同 target 多條保留首見（確定性）。
- 實作：讀 corrections（T05 `to_dict_tags_projection` 出 POS word→tag 基底；
  NER 由本命令組 BMESO N-gram）→ `Tagger.dict_tags` setter 注入。
- 完整契約見 `flow-diagrams.md` 圖 2「T06 dict_tags 投影契約」+ research §8.6。

---

## 6. Acceptance Criteria（v12）

- [ ] `prepare-nlp` 產出 **sidecar raw**（V1 契約欄位，**只讀不覆寫**）+
      **corrections.json**（revision+1、kind、occurrence 四元、from-match）
- [ ] confidence ≥ 門檻 → 自動寫 corrections；< 門檻 → 留 corrections 帶 key
      不套用（--show-low 可掃）
- [ ] 只修 POS（kind=pos）：NER 不動（review-nlp 才修 NER）
- [ ] scope=global → 升 dict_tags 投影（**POS word→tag 基底 + NER BMESO
      N-gram**）；scope=local → 僅列舉 occurrence 套用
- [ ] **dict_tags 投影契約正確**：NER key = 2 prefix + target 或 target + 2
      suffix 的 N-gram tuple；value = BMESO（單 token S-{TYPE}、多 token
      B/I/E、非實體 O）；投影不需要 from；local 不入投影；同 target 保留首見
- [ ] **不 overlay 寫回 sidecar**：sidecar 寫入者僅 HanLP runner
      （驗證：apply_fixes/overlay/review-nlp 路徑不得寫 sidecar；
      cli.py 原 608-610 已刪，無殘留）
- [ ] 冪等：HanLP 層 digest 未變 skip 重標註；**LLM refine 層以
      `refined[chapter]`（kinds + source_digest 全匹配）判斷**——既有 sidecar
      未 refine 仍跑 LLM pass；`--force` 強制重跑 refine；重跑不重複套用
- [ ] **sidecar V1 不遷移**：無 confidence 欄位；寫入者僅 HanLP runner
- [ ] glossary.db 零變動（corrections 不觸 store）
- [ ] 舊 `aggregate` key nlp 檔 → 視為缺失觸發重標註，不靜默退化
- [ ] `prepare --nlp` 舊命令行為保留（並存，不刪除）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章、單一 span POS 修正
      → corrections → live 驗證
- [ ] 全套件測試綠（含 test_refine / test_corrections / test_ledger /
      test_dict_tags + CLI 路徑）

---

## 7. 依賴 / 關係（v12）

- **必等**：T01（sidecar 契約）、T02（config nlp: 區段）、T03（corrections
  契約 + overlay 函式語意，v12 已落地）、T05（corrections 資料層模組）
- 被消費：T08（review-nlp 讀/寫 corrections 共用資料層）；T09（translate 消費
  overlay，間接吃本命令產的 corrections）
- 可延後：T04（EOS 句界，不綁首版）

---

## 8. Out of Scope（v12）

- LLM refine 產出（→ T03 契約 / 本命令修正 pass）
- review-nlp 命令（→ T08）
- overlay 消費端接線（translate 即時套用 → **T09**；本命令不 overlay 寫回）
- EOS 句界（→ T04，可延後）
- glossary.db 清庫/重建（全域禁止）；`glossary-set` 命令（v3 已砍，仍不建）
- source-lexicon.tsv / 錨點同步 / freeze / HanLP dict 注入重標註（v3 作廢，
  見 Appendix B）
- 敬稱治理（→ 08-10-glossary-honorific-support）

---

## 9. 決策軌跡：v9→v12 對照（防誤讀）

| 項目 | v9（DEPRECATED） | v12（CURRENT） | 為何改 |
|---|---|---|---|
| sidecar | overlay 確定性重建並覆寫 | **只讀 raw**；不 overlay 寫回 | Oracle P0 + 主上「HanLP 貴 => no true」 |
| 修正載體 | ledger pos.json/ner.json 雙檔 | **corrections.json 單檔** | 主上「why so many json」 |
| dict_tags NER | word→tag 純映射 | **BMESO + N-gram tuple** | 主上 2026-08-12 定案 |
| refined | per-chapter provenance（缺 digest）| 綁 **source_digest**（P1-2）| 冪等正確性 |
| --force | 只繞 cloud gate | 強制重跑 refine（P1-3）| 名實相符 |
| load 驗證 | 寬容 | **嚴格（P1-5）** | 主上人工續修入口 |

---

## Appendix A（DEPRECATED，2026-08-12）：v9 原 PRD 全文

> **Deprecated by v12（主上定案 A + Oracle P0）**。本附錄為 v9 原 PRD 完整
> 保留（決策軌跡，不刪）。**任何「overlay 覆寫 sidecar / 拆回 pos.json+ner.json
> 雙檔 / NER word→tag（非 BMESO）」的設計都是 v9 復辟，不得重引入。** 任何
> 未來 AI session 讀到本附錄時必須知道：這是歷史方向，不是現行設計。

### v9 Goal

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令
`trans-novel prepare-nlp <book> [--confidence X]`：HanLP tok/pos/ner per
chapter（現有 runner 邏輯不改）→ LLM 全書自動修正 POS（filter kind=pos）→
套用規則寫入 correction ledger（conf ≥ 門檻自動寫；低 conf 留 ledger 帶 key
不套用）→ **從 ledger 確定性 overlay 重建 sidecar**（消 LLM 重跑隨機）。
冪等（兩層，Oracle review 2026-08-12）：HanLP 層 sidecar digest 未變 → 跳過
重標註；**LLM refine 層以 per-chapter refine provenance 判斷（非 digest）**——
既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass（見 Requirement 6）。

**不做（v3 舊職責作廢）**：glossary.db 錨點同步、source-lexicon.tsv、freeze、
HanLP dict 注入重標註、清空 nlp/ 全量重建。dict_tags 投影（word→tag 純映射）
仍由本命令從 ledger 生成（Oracle #2），但那是給 HanLP 的輔助投影，不是修正主通道。

### v9 Background（證據）

- **主上 6 步規格第 2-3 步**（意圖原典 §0.3，一字不改）：「Use HanLP to token /
  POS / NER. use LLM to 修正/回寫 POS 標注（POS.json 可能是 nlp JSON 的側車檔，
  或 HanLP 的 POS 詞典）by all book。with default confidence level upper
  (should be in config.yaml)」
- **Oracle 審查**（意圖原典 §2）：① confidence 不進 sidecar（V1 不遷移）→ 留
  ledger；② metadata word→{pos,...} 不能直接作 dict_tags → ledger = SSOT、
  T06 生成純映射投影；③ fix 必帶 occurrence + from-match 驗證、僅 scope=global
  升全域；④ **prepare-nlp 只 filter kind=pos**（review-nlp 才 pos+ner）；
  ⑤ ledger revision + 翻譯前確定性 overlay 重建（消重跑隨機）；⑥ 真 HanLP +
  真 provider smoke。
- **套用規則**（意圖原典 §3.3，全自動 C5）：
  - confidence ≥ 門檻（config `confidence_upper` 或 `--confidence`）→ 寫入
    ledger pos.json（upsert，revision+1；同 target+occurrence 衝突 → 高
    confidence 勝，低者記 comment）
  - confidence < 門檻 → 留 ledger 帶 key，不套用（`--show-low` 可掃，C6）
  - scope=global 且無歧義 → 全域條目（升 dict_tags 投影）；scope=local →
    僅列舉 occurrence 套用
- **overlay**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)` 從 ledger
  確定性重建 sidecar segments pos/ner 欄位（sidecar=投影，不寫 confidence，
  V1 schema 不遷移）；lexical_evidence 重聚供 extractor 用（extractor 間接
  通道保留，雙通道皆吃新標注）。
- **sidecar 契約 owner = T01**（[定]：source digest + analyzer id + segments +
  lexical_evidence；**T05（2026-08-13）[定]**：`schema_version` / `source_lang`
  已移除——主上裁示「不要 json schema version」+ 零讀者，Rerun 不影響）；舊
  `aggregate` key 檔視為缺失重跑。
- **digest 兩值**（Oracle review 2026-08-11 釐清）：T01 `source_digest`
  （sidecar 欄位，runstore.py:37-52）= source-only SHA-256，僅驗源文；
  `rebuild_fingerprint` = `hash(source_digest + analyzer_id + dict_identity)`
  只供判斷「dict 變了才重跑」。v9：ledger 變更由 `revision` 承擔（overlay
  重跑條件 = ledger revision 變 or sidecar digest 變）。

### v9 Requirements

1. CLI：`trans-novel prepare-nlp <book> [--confidence X]`；沿用 `.run.lock`
   跨進程鎖
2. **HanLP 標注**：per chapter tok/pos/ner（現有 runner 邏輯不改，
   `HanLPRunner.run_document` runner.py:141-178）
3. **LLM 修正 pass**（全書，per chapter batch，**kinds=["pos"]**——Oracle #4；
   tier = config `refine_tier`；輸入 = source text + HanLP pos/ner + tok +
   tagset 白名單提示（CTB/npcmj）；輸出 = fixes[] 必帶 occurrence）：
   ```json
   {"fixes": [
     {"kind": "pos", "target": "ペニス", "from": "NN", "to": "NR",
      "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
      "scope": "global", "comment": "專名（器官）", "confidence": 0.97},
     {"kind": "pos", "target": "橋", "from": "NN", "to": "NR",
      "occurrences": [{"chapter": 1, "segment": 3, "token": 2}],
      "scope": "local", "comment": "此處為人名，僅本處", "confidence": 0.85}
   ]}
   ```
4. **套用規則**（全自動）：conf ≥ 門檻寫 ledger（T05 模組 upsert）；< 門檻留
   ledger 帶 key 不套用；scope=global 升 dict_tags 投影（word→tag 純映射，
   傳 HanLP 輔助，Oracle #2）
5. **overlay 重建**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`
   確定性重建 sidecar；lexical_evidence 重聚（orchestrator `_load_lexical_evidence`
   :372-390 消費）
6. **冪等**（Oracle review 2026-08-12 修正——**digest skip ≠ LLM refine 已跑**）：
   - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註
   - **LLM refine 層：以 per-chapter refine provenance 判斷**（ledger 記錄該章
     已 refine 的 revision + 章指紋），非 sidecar digest——既有有效 sidecar
     （如 `prepare --nlp` 產出、未跑過 refine）digest 不變**仍須完成全書 LLM
     pass**；`--force` 強制重跑 refine
   - 無 sidecar / 舊 `aggregate` key → 視為缺失重跑（baseline + refine 皆跑）
7. **安全守則**：sidecar 寫入者限兩類（Oracle review 2026-08-12 閉合）——
   **HanLP runner**（寫 raw baseline）與 **overlay**（覆寫為修正後產物）；
   V1 schema 不遷移、不寫 confidence；glossary.db / chapters / manifest 一律不動
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段（T02 產物）+ confidence_upper
   /refine_tier/refine_batch_size（T03 擴充）；無區段 = 現狀（auto）

### v9 Acceptance Criteria

- [ ] `prepare-nlp` 產出 sidecar（V1 契約欄位）+ ledger pos.json（revision+1、
      occurrence 定位、from-match 驗證）
- [ ] confidence ≥ 門檻 → 自動寫 ledger + overlay 套用；< 門檻 → 留 ledger 帶
      key 不套用（--show-low 可掃）
- [ ] 只修 POS（kind=pos）：NER 不動（review-nlp 才修 NER）
- [ ] scope=global → dict_tags 投影生成（word→tag 純映射）；scope=local →
      僅列舉 occurrence 套用
- [ ] overlay 確定性：同 ledger + 同 sidecar → 同輸出（重跑不漂移，Oracle #5）
- [ ] 冪等：HanLP 層 digest 未變 skip 重標註；**LLM refine 層 per-chapter
      provenance 判斷（非 digest）**——既有 sidecar 未 refine 仍跑 LLM pass；
      `--force` 強制重跑 refine；重跑不重複套用
- [ ] **sidecar V1 不遷移**：無 confidence 欄位；寫入者限 HanLP runner（baseline）
      與 overlay（覆寫）（驗證：非此兩路徑不得寫 sidecar）
- [ ] glossary.db 零變動（ledger 不觸 store）
- [ ] 舊 `aggregate` key nlp 檔 → 視為缺失觸發重標註，不靜默退化
- [ ] `prepare --nlp` 舊命令行為保留（並存，不刪除）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章、單一 span POS 修正
      → overlay → 捕獲 prompt → live 驗證
- [ ] 全套件測試綠（含 test_refine / test_ledger / test_overlay + CLI 路徑）

### v9 依賴 / 關係

- **必等**：T01（sidecar 契約）、T02（config nlp: 區段）、T03（ledger 契約 +
  overlay 函式語意，in_progress）、T05（ledger 資料層模組）
- 被消費：T08（review-nlp 讀/寫 ledger 共用資料層 + overlay）
- 可延後：T04（EOS 句界，不綁首版）

### v9 Out of Scope

- LLM refine 產出（→ T03 契約 / 本命令修正 pass）
- review-nlp 命令（→ T08）
- EOS 句界（→ T04，可延後）
- glossary.db 清庫/重建（全域禁止）；`glossary-set` 命令（v3 已砍，仍不建）
- source-lexicon.tsv / 錨點同步 / freeze（v3 作廢，見 Appendix B）
- 敬稱治理（→ 08-10-glossary-honorific-support）

---

## Appendix B（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢，本任務
> re-scope 為 prepare-nlp 命令。**任何未來 AI session 讀到本附錄時必須
> 知道：這是歷史方向，不是現行設計。**

### v3 Goal

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令
`trans-novel prepare-nlp <book> [--force]`：以 HanLP dictionary（global 資產
∪ per-book 凍結 lexicon）全量重建 `nlp/` sidecar，並把凍結 set 的
noun/person/honorific 以 source-anchored 錨點（target 空）增量同步進
glossary.db——**只增不刪、冪等、任何書可跑**。

### v3 Background（證據）

- **Oracle P0-2**：空 target 全量清空/覆寫會刪真實翻譯決策 → 本命令「不清庫、
  不刪既有 target」；**P0-1**：set.tsv 在 nlp/ 內會被清空 → lexicon 在書根。
- 錨點同步逐條守則（meta design.md §2.1）：existing 不存在 → insert 錨點
  （target 空）；existing.target 空 → merge（冪等；T05 契約小改後直接填充）；
  **existing.target 非空 → SKIP**（防空 target upsert 走 conflict 分支把既有
  詞打成假衝突）。
- `upsert_term` 天生保留語意（store.py:380-437）；verb/adj 僅進 dict。
- dict 組裝：global 資產（`assets/glossary/{lang}.json`，T03 產物）∪ per-book
  凍結 lexicon——**唯讀投影**，per-book set 不回寫全域資產（Q6=C）。
- 已知 bug 動機：`aggregate` 舊 key 靜默不注入（orchestrator.py:372）；
  「クリトリ|ス」切散需 lexicon 修正驗證。

### v3 Requirements

1. CLI：`trans-novel prepare-nlp <book> [--force]`；沿用 `.run.lock`
2. **重建語意**：清空 `nlp/` → 以組裝 dict 全量重標註（含 dictionary）
3. **dict 組裝**：global 資產 ∪ per-book 凍結 lexicon → HanLP dictionary
   （C 通道）；`_PIPE_CACHE` key 含 dictionary 身份
4. **sidecar 寫入**：依 T01 契約；舊 `aggregate` 視為缺失重跑
5. **glossary 錨點增量同步**：凍結 set noun/person/honorific → upsert_term
   錨點（target 空），逐條守則；verb/adj 僅進 dict
6. **冪等**：無 `--force` 且 `rebuild_fingerprint` 未變 → skip
7. **安全守則**：source-lexicon.tsv / `.frozen` 永不被刪除或覆寫
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段

### v3 Acceptance Criteria

- 新書/已 prepared 書跑 prepare-nlp → 產出完整 sidecar；重跑 skip；
  `--force` 強制重建；dict 注入後「クリトリス」不再切散；錨點同步空 target
  入 glossary.db、既有非空 target SKIP；冪等；verb/adj 不入 glossary.db；
  source-lexicon.tsv 前後不變；舊 aggregate 觸發重標註；`prepare --nlp` 並存；
  全套件測試綠。

### v3 依賴 / Out of Scope

- 必等 T01/T02/T03/T05；被消費 T08（review 讀 nlp json）；可延後 T04
- Out of Scope：LLM 候選（→T08）、set CLI（→T07）、EOS（→T04）、
  glossary.db 清庫/重建（全域禁止）、`glossary-set`（已砍）、敬稱治理

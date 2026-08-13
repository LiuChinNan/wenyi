# PRD — corrections.json 資料層模組（v12：correction ledger，POS+NER 單檔合一）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-13）：REDESIGN CURRENT（唯一可執行，見下方「REDESIGN
> Requirements / Acceptance」段）/ v12 historical（標 `[DEPRECATED by REDESIGN]`
> 保留軌跡）/ v9 RE-SCOPE, v3 DEPRECATED**。
> 2026-08-13 主上 REDESIGN 裁示後，corrections 結構改頂層 `pos` / `ner_dict_tags`
> 取代 v12 `entries/kind`（契約 5）。下方 v12 段為 historical snapshot，**不作實作
> 依據**；現行契約以「REDESIGN Requirements / Acceptance」段為唯一可執行 SSOT。
> 歷史版本標記（2026-08-12）：v12 CURRENT / v9 RE-SCOPE, v3 DEPRECATED——
> 原 v3 職責「source-lexicon.tsv 讀寫模組 + upsert_term 空 target 填充契約
> 小改」已作廢（v3 方向整條被 v9 取代）；v9 把本任務 re-scope 為 correction
> ledger 資料層（pos.json/ner.json 雙檔）；**v12 再改為 corrections.json 單檔
> 合一（POS+NER 靠 `kind` 區分）**。本任務 = 命令層（T06 prepare-nlp /
> T08 review-nlp）的共用資料地基。v9 原 PRD 全文保留於
> **Appendix A（DEPRECATED，Deprecated by v12）**；v3 全文保留於
> **Appendix B（DEPRECATED）**。不刪決策軌跡。
>
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
>  （意圖原典 §8 v12 + 主上原話 + §8.6 BMESO dict_tags 定案）+ meta design.md
>  §3（資料契約）+ `flow-diagrams.md` 圖 2（corrections.json 契約）。

---

## REDESIGN 影響（2026-08-13）

> 主上 2026-08-13 多輪 redesign 裁示後，T04 收斂為「**per-stance 標注進
> translator + nlp_digest 失效重譯機制**」。本任務（corrections 資料層）契約
> 同步更新。**SSOT = `08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段**。
> 本段為現行契約；下方 v12 語（`kind` 欄位、NER 走 corrections ner entry）
> 標 `[DEPRECATED by REDESIGN（2026-08-13）]`，保留軌跡不刪。

### 本任務對應契約（照抄 SSOT，HIGH-ENTROPY 不精減）

**契約 4：POS 修正通道 = corrections（保持 v12）**
- LLM 自動 → overlay 消費端即時純函數（refine.py:493）。
- POS **保留 from**（from-match 防錯位，Oracle #3——LLM 全書自動修正需現標注
  == from 才套用，防同詞異義誤改）。

**契約 3：NER 修正通道 = HanLP dict_tags（全走）**
- **手動白名單 + corrections 自動生成**，合流注入 MTL pipe 的 ner task
  （`pipe.tasks["ner/..."].dict_tags = {...}`；本地 source 實錘：
  `multi_task_learning.py:111` tasks dict、`tag_ner.py:110` dict_tags）。
- key = N-gram tuple（**2 prefix + target** 或 **target + 2 suffix**，主上定案）；
  value = 與 key 等長 BMESO tuple（官方 ner_stl.ipynb 實錘：
  `{('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`）。
- **無 kind、無 from**（dict_tags 純覆寫，longest-prefix-matching，
  tagger.py:185-191）。注入時機 = **prepare-nlp 重跑時**。
- NER 修正不需 overlay（dict_tags 已落 sidecar）。

**契約 5：corrections 結構（主上裁示 B）——頂層 key 取代 kind**

**主上原話（一字不改，結構精簡的動機）**：

> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

[出處：master-quotes.md §5（HANDOFF_0813_1708 §1.7/§1.8）]

**因果拆解（勿精減為「移除 kind」結論）**：
1. 主上先要求 **載體極簡**——「keep only one from or like state/**/ch*.json
   keep only digest」：修正載體要**少欄位、少檔案**（呼應 master-quotes.md §11
   「Why must splited to so many json?」——keep source + final update state in
   one json 的精神），欄位越少、人工續修越容易。
2. 主上再質疑 **`kind` 欄位存在意義**——「why kind 欄位? keep pos / ner key
   as hint?」：既然 top-level 已經有 `pos` 跟 `ner_dict_tags` 兩個 key，各自
   語意自明，**不需要再用 `kind` 欄位區分通道**——頂層 key 本身就是 hint。
   kind 是 v12 單檔合一的殘留（POS+NER 靠 kind 區分），REDESIGN 後頂層拆分
   使 kind 變多餘，**被否決移除**。
3. 代價：`kind` 移除 → upsert identity 由 `(kind, target, scope, occurrence)`
   改為 `(target, scope, occurrence)`（見下方職責變化）；pos/ner 分流由頂層 key
   承擔。POS 條目**保留 from**（from-match 防錯位，Oracle #3——見契約 4）。

```json
{"revision": 7, "refined": {"3": {"kinds": ["pos","ner"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "專名（器官）"}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```

> **`refined[chapter]` 固定 shape（KEEP kinds，P2-1 定案；缺 kinds 會被
> `load_corrections` 拒絕，ledger.py:161-170 `invalid_corrections:refined_kinds`）**：
> `{"kinds":["pos","ner"],"revision":N,"source_digest":"...","updated_at":"..."}`。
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

- **資料層結構更新**：corrections.json 由「entries 帶 `kind ∈ {pos, ner}`」
  改為**頂層 `pos`（POS 條目陣列）+ `ner_dict_tags`（NER dict_tags 映射）**：
  - `kind` 欄位移除：`pos` 條目不再帶 kind；NER 不再以 ner entry 存在
    corrections 內（改為 `ner_dict_tags` 頂層 key）。
  - **upsert identity 對應調整**：v12 舊 `(kind, target, scope, occurrence)`
    → REDESIGN **`(target, scope, occurrence)`**（kind 移除）。
  - load 嚴格校驗 / revision 遞增 / low-confidence 查詢邏輯對應調整：
    校驗欄位由 `entries` 改為 `pos` + `ner_dict_tags`；`list_low_confidence`
    只掃 `pos`（NER 走 dict_tags，無 confidence 語意——`ner_dict_tags` 是
    等長 tuple 映射，全注入，無門檻過濾）。
- **`to_dict_tags_projection` 職責受影響**：
  - **NER 由 T06 注入端消化**——T05 不再產 NER 轉 BMESO 的投影（v12 §5 曾言
    NER 轉 BMESO 屬 T06，此語意**不變**，但**來源由 corrections ner entry 改
    為 `ner_dict_tags`**，且不再需要 T05 過濾 confidence 門檻）。
  - T05 產 `ner_dict_tags` **形狀資料**（N-gram tuple → BMESO tuple），供
    T06 合流手動白名單後注入 MTL pipe；T05 本身**不注入** MTL pipe。

### 衝突舊語標記（v12 → REDESIGN）

- **[DEPRECATED by REDESIGN（2026-08-13）]** 本檔 §1/§2.2/§3 之「entries 帶
  `kind ∈ {pos, ner}`」→ 改為頂層 `pos` + `ner_dict_tags`（主上裁示 B，
  無 kind 欄位）。
- **[DEPRECATED by REDESIGN（2026-08-13）]** 「NER 修正走 corrections ner
  entry（kind=ner）」→ 改為 `ner_dict_tags`（dict_tags 形式，無 kind/from，
  T06 注入）。
- **[DEPRECATED by REDESIGN（2026-08-13）]** `to_dict_tags_projection` 之
  「NER 不入 POS 基底」語意保留，但 NER 來源改為 `ner_dict_tags`（T05 產形狀
  資料、T06 注入）；POS 基底不變（`pos` 條目 → word→tag 純映射）。

---

## REDESIGN Requirements / Acceptance（2026-08-13，唯一可執行）

> **本段為現行契約（唯一可執行）**。下方 §1-§6（v12）已標 `[DEPRECATED by
> REDESIGN（2026-08-13）]`，僅保留決策軌跡，不作為實作依據。SSOT：
> `08-11-prepare-nlp-loop/design.md` §1.5（90-168）與 §3 資料契約（332-414）
> + meta prd.md「REDESIGN 定稿」段。

### 主上原話（REDESIGN corrections 結構定案，verbatim 一字不改含錯拼）

> 「1. 全走 HanLP dict_tags, （手動白名單 + corrections 自動生成 dict_tags 形式）
> => yes, kind, from 移除 => yes
>  2. POS 修正：保持 corrections（LLM 自動，POS 無 dict_tags 手動通道） => yes
>  3. dict_tags 注入時機：prepare-nlp 重跑時注入（sidecar 直接落修正後標注） => yes」
> 「1. OK, keep only one from or like state/**/ch*.json keep only digest」
> 「2. why kind 欄位? keep pos / ner key as hint?」

[出處：`master-quotes.md §5`（HANDOFF_0813_1708 §1.7/§1.8）——三點裁示 + kind 質疑]

**因果拆解（勿精減為「移除 kind」結論）**：

1. **三點裁示一次到位**：主上同時定 NER 全走 dict_tags（kind/from 移除）、
   POS 保持 corrections、注入時機 = prepare-nlp 重跑。kind 與 from 的移除
   是「NER 走 dict_tags」的**連帶後果**，不是獨立美化動作。
2. **載體極簡**：「keep only one from or like state/**/ch*.json keep only
   digest」——修正載體要**少欄位、少檔案**（呼應 master-quotes.md §11
   「Why must splited to so many json?」的單檔精神），欄位越少、人工續修越
   容易。
3. **kind 質疑**：「why kind 欄位? keep pos / ner key as hint?」——既然頂層
   已經有 `pos` 跟 `ner_dict_tags` 兩個 key，各自語意自明，**不需要再用
   `kind` 欄位區分通道**——頂層 key 本身就是 hint。

**kind 演進代價表**：

| 面向 | v12：kind 存在 | REDESIGN：頂層 key 取代 | 代價 / 理由 |
|---|---|---|---|
| kind 為何存在 | v12 單檔合一（pos+ner 同檔），需 `kind ∈ {pos, ner}` 區分通道 | 頂層 `pos` / `ner_dict_tags` 兩 key 各自語意自明，kind 多餘 | kind 是「單檔合一殘留」，REDESIGN 頂層拆分使其變多餘（主上原話 §5）|
| upsert identity | `(kind, target, scope, occurrence)` | `(target, scope, occurrence)`（kind 移除）| 衝突消解少一維度：同 target 的 POS 與 NER 不再可能混淆（通道已分流到不同頂層 key）|
| NER 載體 | corrections 條目（kind=ner，含 confidence/occurrence/from）| `ner_dict_tags` 等長 tuple 映射（無 confidence/provenance/kind）| NER 無 confidence 門檻語意（全注入）；dict_tags 純覆寫不需 from |

---

### 資料契約（on-disk JSON SSOT）

### 資料契約（on-disk JSON SSOT）

`state/<book>/nlp/corrections.json` 頂層固定為 `{revision, refined, pos,
ner_dict_tags}`：

- **無 `kind` 欄位、無 `schema_version`**（頂層 key 當 hint）。
- `pos` = POS 修正條目陣列（overlay 消費）；`ner_dict_tags` =
  list-of-objects `[{"tokens":[...],"tags":[...]}]`（on-disk SSOT，JSON key
  不能是 tuple）。
- 每條 `ner_dict_tags` 固定欄位 `tokens` / `tags`，**不帶 confidence /
  provenance / kind**。

```json
{"revision": 7,
 "refined": {"3": {"kinds": ["pos","ner"], "revision": 7, "source_digest": "...", "updated_at": "..."}},
 "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
          "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
          "scope": "global", "confidence": 0.97, "comment": "..."}],
 "ner_dict_tags": [{"tokens": ["前詞1","前詞2","秀一くん"], "tags": ["O","O","S-PERSON"]}]}
```

`refined[chapter]` 固定 shape：`{"kinds":["pos","ner"],"revision":N,
"source_digest":"...","updated_at":"..."}`（**KEEP kinds**——既有 consumer
依賴；P2-1 定案）。

### Requirements（REDESIGN）

1. **兩層 API（禁止 load 回傳型別切換）**：
   - `load_corrections()`：只回 on-disk JSON shape（`{revision, refined,
     pos, ner_dict_tags}`），含嚴格校驗。缺檔 → `empty_corrections()`
     （revision 0）；已存在檔一次嚴驗 `revision / refined / pos /
     ner_dict_tags` 型別，任一不符立即 `ValueError("invalid_corrections:<reason>")`；
     **不做 setdefault 寬容補值**（主上人工續修入口，隱性型別漂移延遲到
     overlay 才炸最糟）。
   - `ner_dict_tags_for_hanlp(corrections)`：純函數，把
     `list[{tokens,tags}] → dict[tuple[str,...],tuple[str,...]]` 轉換（HanLP
     API 層）；**轉換前逐條驗證 tokens/tags**（等長、非空、字串，共用
     `_validate_ner_tag_item`——ledger.py:272-274 實錘；違規拋
     `invalid_ner_dict_tags:*`）；不落盤。
   - `write_corrections()`：只接受 on-disk shape；原子序列化
     （`write_json_atomic`），**不遞增 revision**。
2. **POS mutation**：`upsert_pos(entry)`：identity = `(target, scope,
   occurrence)`（無 kind）；同 identity → 高 confidence 勝、低者記 comment；
   成功 mutation 才 revision +1。
3. **NER dict tags mutation**：`upsert_ner_dict_tag(tokens, tags)`：
   - identity = `tuple(tokens)`；
   - 同 tokens + 同 tags → `"unchanged"`（不 mutation、revision 不 +1）；
   - 同 tokens + 不同 tags → **保留既有**、回傳 `"conflict"`（revision
     不 +1）——**唯一語意**，無 `"dropped"` 雙回傳（現碼實作
     `ledger.py:341-413`）；
   - 成功寫入（新增）→ `"written"`、revision +1；
   - on-disk 固定 `{"tokens":[],"tags":[]}`，不帶 confidence/provenance/kind。
   出處：`ledger.py:341-413 upsert_ner_dict_tag`——同 tokens 同 tags →
   unchanged；同 tokens 不同 tags → 保留既有 + `"conflict"` + revision 不變
   （dict_tags 純覆寫，衝突由人工續修入口決定）。
4. **refine provenance**：`mark_refined(chapter, kinds, revision,
   source_digest, updated_at)` / `is_refined(chapter, *, kinds,
   source_digest)`：kinds + source_digest 全匹配才視為已 refined；缺 digest
   舊 record → 未 refined → LLM refine 重跑。
5. **revision 語意（P1-2 定案）**：**每個有效 domain mutation 恰 +1**；
   `write_corrections` 僅原子序列化、不 +1。mutation 判定：
   - `upsert_pos` 實際變更資料 → +1；
   - `upsert_ner_dict_tag` 成功**新增**（`"written"`）→ +1；`unchanged` /
      `conflict` 保留 → 不 +1；
   - `mark_refined` 為 metadata 記錄，**不遞增 revision**（alignment 判定靠
     `refined[chapter].revision` 自帶值）。
6. **`.run.lock` 所有權（P2-2 定案）**：**caller owns `RunStore.lock()`**；
   ledger 不自行猜 lock path。寫入前由 caller 取得 lock，ledger 只做原子
   序列化（原子 replace 不保證 read-modify-write 不遺失更新）。
7. **identity 正規化邊界（P2-3 定案）**：`pos` entry 的 `target` 保留 raw
   token；另以私有 normalized identity（NFKC + casefold）做 conflict
   lookup；from-match 仍比 raw token。
8. **模組邊界**：不寫 sidecar（overlay 屬 T09）、不寫 glossary.db（零耦合）、
   不產 CLI、不注入 HanLP（注入屬 T06）。
9. **owner 聲明（分歧 1 定案）**：**T05 持有並修改 `trans_novel/nlp/ledger.py`**
   （REDESIGN schema migration + 行為收斂）；T03 既有實作視為遷移基底，
   非平行 owner。

### Legacy NER migration policy（P0-2，主上 2026-08-13 裁示）

**主上原話（反空想定案，verbatim）**：

> 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你
> 掰出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出
> 來，我才決定。」

[出處：`master-quotes.md §9.1`（2026-08-13 13:36，msg_ff99ee038）——本 task 所有
「會壞」聲稱的實證基準。AGENTS.md「空想錯誤不參與決策」主上定案同源]

**P0-2 決策鏈（勿只留結論）**：

1. **審查發現**：舊 NER entry 只存 `target/from/to/occurrence`（缺 N-gram
   context）；新 `ner_dict_tags` 需 `2 prefix + target` 或 `target + 2 suffix`
   N-gram——舊檔無上下文無法安全轉換（出處：`review-2026-08-13-prd-design.md:34-40`；
   `prd.md` v12 §2.2 舊 entry shape `target/from/to/occurrences`）。
2. **否決「自動猜 N-gram」**：現無真實 corrections 語料（state/ 未見
   corrections.json），兼容 loader 只能猜——重新引入錯誤資料模型。
   「禁止『或捨棄』」：不得靜默丟棄既有 NER 修正（P1-7）。
3. **分工定案**：**T05 fail-fast + 落清單**（`load_corrections` 遇舊 `entries`
   欄位 → `ValueError("invalid_corrections:legacy_entries_requires_manual_migration")`
   + 落 `state/<book>/nlp/legacy_ner_migration.json`）；**T06 讀清單 + sidecar
   重建 N-gram**（能讀 sidecar token context 的是 T06，不是 T05）。
4. **代價**：資料不丟（清單保留完整舊條目含出處）但需**人工 review** 才能遷移；
   自動猜測被否決換來「不引入假資料」。

現碼落地：`ledger.py:210-251`——`load_corrections` 偵測 `entries` 欄位 →
`_write_legacy_migration` 落清單（含 chapter/text_index/segment_index/token
出處 + target/to）+ 拋錯；呼叫方必須持有 `RunStore.lock()`（清單寫入路徑）。

### Acceptance Criteria（REDESIGN，可觀測）

> 狀態標記：`[x]` = 已實作並測試落地（現碼 `ledger.py` + `tests/test_corrections.py`）；
> `[ ]` = 未完成接縫（跨 T06/T08 或待整合驗證）。

- [x] roundtrip：`write_corrections()` → `load_corrections()` 內容等價
      （revision / refined / pos / ner_dict_tags 完整保留）
      （test：`test_write_load_roundtrip` / `test_write_does_not_bump_revision`）
- [x] `ner_dict_tags_for_hanlp`：list→dict 轉換正確；`len(tokens)==len(tags)`
      不符 → 明確錯誤
      （test：`TestNerDictTagsForHanlp` 三例）
- [x] 空 token 規則：空 token / 空 tags 的處理確定性（拒絕，測試鎖定）
      （test：`test_empty_tokens_rejected` / `test_load_rejects_ner_tag_empty_tokens`）
- [x] 重複 token-key：`upsert_ner_dict_tag` 同 tokens 不同 tags → 保留既有、
      回傳 conflict；同 tokens 同 tags → unchanged；deterministic
      （test：`test_same_tokens_same_tags_unchanged` /
      `test_same_tokens_diff_tags_conflict_keeps_existing`）
- [x] `load_corrections` 嚴格校驗：`revision/refined/pos/ner_dict_tags` 任一
      型別不符 → `ValueError("invalid_corrections:<reason>")`；缺檔 → empty
      （revision 0）
      （test：`TestLoadCorrections` 系列，含 no-setdefault `test_load_rejects_missing_fields_no_setdefault`）
- [x] 舊 `entries` 檔 →
      `ValueError("invalid_corrections:legacy_entries_requires_manual_migration")`
      + 落 `legacy_ner_migration.json`（含 chapter/text_index/segment_index/
      token 出處）
      （test：`test_legacy_entries_fail_fast` / `test_legacy_entries_writes_migration_list`）
- [x] revision 語意：操作序列 → 預期 revision（mutation +1、write 不 +1、
      mark_refined 不 +1）
      （test：`test_operation_sequence_revision` / `test_write_does_not_bump_revision` /
      `test_mark_refined_does_not_bump_revision`）
- [x] `.run.lock`：兩個 writer 經同一 lock 串行化，無 lost update
      （test：`TestRunLockCallerOwned.test_two_writers_same_lock_no_lost_update`）
- [x] glossary.db 零耦合：模組不 import / 不寫 store 層
      （test：`TestGlossaryZeroCoupling.test_module_does_not_import_glossary_store`）
- [x] 單元測試（`tests/test_corrections.py`）覆蓋上述；全套件測試綠
      （`test_corrections.py` 52 個 test_ 方法；`test_ledger.py` 不存在——測試收在
      `test_corrections.py`）

### 實作完成摘要（2026-08-13）

**實作檔案**：`trans_novel/nlp/ledger.py`（REDESIGN schema-B 資料層）——
`load_corrections` / `write_corrections` / `empty_corrections` /
`ner_dict_tags_for_hanlp` / `upsert_pos` / `upsert_ner_dict_tag` /
`mark_refined` / `is_refined` / `list_low_confidence` / `normalize_occurrences`
+ 私有 `_write_legacy_migration` / `_validate_corrections` /
`_validate_ner_tag_item` / `_normalize_identity`。

**測試**：`tests/test_corrections.py`（52 個 test_ 方法，覆蓋 roundtrip /
strict 校驗 / legacy fail-fast+遷移清單 / upsert 衝突 / NER dict tags mutation /
tuple 轉換 / revision 語意 / refined / low-confidence / lock caller-owned /
glossary 零耦合）。

**驗證**：`uv run ruff check trans_novel` passed；`uv run pytest
tests/test_corrections.py -q` 全綠（審查實測 NLP/corrections/overlay suites
118 passed + digest 19 passed，見 `review-2026-08-13-prd-design.md:96`）。

**未完成接縫（跨任務，非 T05 缺陷）**：
- T06 注入端：`ner_dict_tags_for_hanlp` 產出的 tuple dict → MTL ner task
  `pipe.tasks["ner/..."].dict_tags` + dict identity 併入 `analyzer_id`（P0-3）。
- T08 產出端：review-nlp 產 `ner_dict_tags`（dict_tags 形式）的
  prompt/parser/derivation/integration tests。
- `.run.lock`：契約定案 + 單元測試落地（caller-owned）；完整 CLI 流程整合鎖
  驗證待 T06/T08 整合。

---

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是
> 小段落的分隔，可以視為以後重新排版的 `<br/>`。」（主上原話，一字不改）
>
> NLP 產物是**全書重排資產**：tok/pos/ner（L5）在重排時作語義輔助。契約 SSOT：
> `.trellis/spec/backend/layout-clues-reflow.md`（排版線索分層 L0-L5）。

**對本 task 的意義**：術語庫 / 詞典是 L5 標注與 glossary 的介面。重排語境下，
lexicon 供專名判讀（L5 語義輔助）——術語一致性同時服務翻譯品質與重排的專名結構。
全形/半形 identity 陷阱（NFKC/casefold matcher vs SQLite PK raw source）注意：
重排 L2 的 `\u3000` 是全形空格，與全形標點規範化（postprocess）互動時不得破壞
`"".join(sentences) == source` 逐字元等價（layout-clues-reflow.md §4.2）。

## 0. 主上原話（v12 決策依據，勿再犯——high-entropy 意圖，非轉述）

> 主上明確批評過去 AI 把 context 壓成結論：「You always summary my context
> into low entropy text. you bad always.」——**本檔的目的 = 讓未來 AI 重演主上
> 的思考，而非只看結論。**

v12 之所以把 v9 的 pos.json/ner.json 雙檔合一為 corrections.json，主上原話：

> **「Why must splited to so many json? Keep source, final update state in
> one json?」**

——修正載體必須**合一單檔**。POS 與 NER 都只是「同一份修正真相」的不同
`kind`，拆兩檔是無意義的複雜度。

> **「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
> nlp，就是他很快，還比較好。fuck you」**
>
> **「nlp，就是很快，還比較好，但又沒有那麼好 60 分而已。重新設計一次。
> 以 nlp 為主，LLM auto fix 為輔。NLP 初稿一點都不重要。LLM REVIEW 修過
> 才 80 分，我還能續修才重要，才 100 分。」**

[出處：master-quotes.md §1（HANDOFF_0812_1738 §1.1-1.2, §1.7）——逐字全文，含錯拼
「fuck you」]

**推導（非原話，價值排序）**：NLP(60) < LLM auto-fix(80) < 主上續修(100)。
raw 不是資產、可重跑可棄；貴的是 LLM（cloud）。**設計核心 = 讓主上續修順暢**
——而主上續修的入口就是 corrections.json（人工可改、可續修的單檔）。

> **「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」**

——人工裁決介面參考 glossary loop（extractor → term_conflicts → `glossary
resolve`）；v12 的 `--show-low` 列低信心 corrections 項 → **主上手改
corrections.json**。

> **「我高估了機器的品質」**

——接受「機器 80 分、要人工續修」現實，不設計假閉環。

### 對 T05 資料層的直接含義（本檔必須承載的意圖）

- corrections.json 是**主上人工續修的入口**——所以 `load_corrections` 必須
  **嚴格校驗、不寬容**：隱性型別漂移會延遲到 overlay 才炸，主上手改造成的
  錯誤必須在讀取當下就被發現（P1-5，見 §3）。
- 合一單檔讓主上「一份檔看到全部修正」，不需跨 pos/ner 兩檔理解。
- 資料層要支援「低信心列出」（主上續修清單）與「global 條目列舉」（T06
  dict_tags 投影），但**投影的 NER 轉 BMESO 是 T06 的事**，本模組只出
  POS word→tag 基底（見 §4）。

---

> **`[DEPRECATED by REDESIGN（2026-08-13）]`——下列 §1-§6（v12 Goal/Background/
> Requirements/技術決策/T06 投影契約/Acceptance）已作廢，僅保留決策軌跡，**
> **不作為實作依據。** 唯一可執行的現行契約見上方「REDESIGN Requirements /
> Acceptance」段（頂層 `{revision, refined, pos, ner_dict_tags}`、無 `kind`、
> 無 `schema_version`）。實作者不得從 v12 與 REDESIGN 兩份契約中任選——一律以
> REDESIGN 段為準。

## 1. Goal（v12）

建立 `state/<book>/nlp/corrections.json`（**correction ledger，修正 SSOT，
POS+NER 單檔合一，entries 帶 `kind`**）的讀寫模組
（`trans_novel/nlp/ledger.py`）：條目 upsert（帶 kind / occurrence /
confidence / provenance）、revision 遞增、同 identity 衝突消解（高
confidence 勝）、refine provenance（`refined[chapter]` 綁 source_digest）、
low-confidence 查詢（供 `review-nlp --show-low`）、POS dict_tags 投影基底
（供 T06）。本 task 是命令層（T06/T08）的共用基礎，**不包含任何 CLI 命令**。

核心轉變 vs v9：**不再是 pos.json + ner.json 雙檔**，而是** corrections.json
單檔**，POS+NER 靠 `kind ∈ {pos, ner}` 區分。回應主上「why so many json」。

---

## 2. Background（證據 / 約束）

### 2.1 v9→v12 為什麼改（決策軌跡核心，Oracle P0 + 主上原話）

| # | v9（被推翻） | v12（主上定案 A） | 為何改 |
|---|---|---|---|
| ① | pos.json + ner.json 雙檔 SSOT | **corrections.json 單檔合一** | 主上：「Why must splited to so many json? Keep source, final update state in one json?」 |
| ② | sidecar 可被 `apply_pos_ner_overlay` 覆寫 | sidecar = **只讀 raw** | Oracle P0：overlay 覆寫唯一 raw baseline → 無法由 ledger 確定性重建、from-match 失效 |
| ③ | overlay 落盤重建 sidecar | overlay = 消費端（translate）**即時純函數不落盤** | 同上 + 主上「HanLP 跑一次很貴 => no true」——raw 非資產，不需保護 |

**本 task 觸及 ①（資料層雙檔→單檔）**；②③ 是 sidecar/overlay 契約，
落在 T03/T06/T09 消費端，本資料層只需配合（見 §4 投影基底）。

### 2.2 v12 corrections.json 產物契約（完整，from flow-diagrams 圖 2）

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

| 欄位 | 語意（v12 資料層必須承載） |
|---|---|
| `kind` | `pos` \| `ner`（**v12 合一關鍵**：POS+NER 同檔，靠 kind 區分）|
| `occurrences` | **chapter/text_index/segment_index/token 四元定位**（雙 key，與 SegmentRef.ref `ch{N}:text{M}:seg{K}` 同構）；**from-match 驗證**（現標注 == from 才套用，防錯位，Oracle #3；**P1-1：pos 與 ner 的 from 皆必填**——NER from:null 由 RefineOutputError 拒絕）|
| `scope` | `global`（全書一致，供 T06 dict_tags 投影）/ `local`（僅列舉 occurrence 套用）|
| `confidence` / `from` / `to` / `comment` / `source` / `updated_at` | provenance（Oracle #1：不寫 sidecar，V1 不遷移）|
| `revision` | 每次寫入 +1；overlay 重跑判斷 + 收斂判斷（一輪無新修正）|
| `refined` | per-chapter refine provenance（kinds/revision/**source_digest**/updated_at），refine 層冪等判斷用——**P1-2：kinds + source_digest 全匹配才視為已 refined**；源文變更（digest 變）或缺 digest 的舊 record → 未 refined → LLM refine 重跑 |

> **v12 vs v10 差異**：v10 曾設計 `applied` 欄位；**v12 移除 `applied`**——
> overlay 是即時純函數，不落盤，「是否套用」由消費端當下決定，不是資料層
> 狀態。

### 2.3 原子寫 / 鎖

- 沿用 `write_json_atomic`（repo 既有）+ `.run.lock` 跨進程鎖。

### 2.4 upsert 語意參考

`store.py:380-437 upsert_term` 三路徑（insert / unchanged / conflict 保留舊值）
——ledger 沿用「保留語意」精神，但衝突消解規則不同：**同 identity → 高
confidence 勝，低者記 comment**。

---

## 3. Requirements（v12）

`LedgerStore`（`trans_novel/nlp/ledger.py`）提供：

1. **corrections.json 讀寫**（單檔合一，POS+NER 帶 kind）：
   - `load_corrections`：讀取 + 解析（schema_version / revision / refined /
     entries）。缺檔 → `empty_corrections()`（revision 0）；
     **對已存在的檔一次嚴驗 schema_version / revision / refined / entries
     型別，任一不符立即 `ValueError("invalid_corrections:<reason>")`**（P1-5，
     見 §2.4 Oracle）；**不做 setdefault 寬容補值**——此檔是主上人工續修入口，
     隱性型別漂移會延遲到 overlay 才炸。
   - `write_corrections`：原子寫（沿用 `write_json_atomic`）；revision+1。
   - `empty_corrections()`：空 ledger 起手式。
2. **upsert_entry**：identity = **`(kind, target, scope, occurrence)`**（見下
   Oracle 註）；同 identity → 合併（高 confidence 勝，低者記 comment）；不同
   occurrence → 各自保留。**回傳 `"written"` / `"dropped"`**（v12 移除 v10
   `applied` 欄位；「寫入成功」vs「因低信心/衝突被留待」由回傳值表達）。
3. **refine provenance**：
   - `mark_refined(chapter, kinds, revision, source_digest, updated_at)`：寫
     `refined[chapter]`（kinds/revision/source_digest/updated_at）。
   - `is_refined(chapter, *, kinds, source_digest)`：**kinds + source_digest
     全匹配才視為已 refined**（P1-2）；缺 digest 舊 record → 未 refined →
     LLM refine 重跑。
4. **查詢介面**：
   - `list_low_confidence(threshold)`：列 confidence < 門檻條目（供
     `--show-low`，COMMENT 機制，C6）。
   - `global_entries(kind)`：列 scope=global 條目（供 T06 dict_tags 投影基底）。
   - `by_occurrence(chapter, text_index, segment_index, token)`：供 overlay
     套用時 from-match 驗證。
5. **POS dict_tags 投影基底**：
   `to_dict_tags_projection(threshold=0.9)`：僅 scope=global 且
   confidence ≥ threshold 的 POS 條目 → word→tag 純映射（`{詞: pos tag}`）。
   **NER 不在本模組轉 BMESO**——NER 通道由 T06 依 BMESO + N-gram 定案組裝
   （主上 2026-08-12，見 §5）；本模組只出 POS 基底。
6. **from-match 驗證支援**：overlay 套用時現標注 == from 才套用（防錯位）；
   ledger 層提供條目→(kind, target, from, to) 讀取。
7. **模組邊界**：不直接寫 sidecar（overlay 屬 T03/T06/T09）；不寫 glossary.db
   （SSOT 治理，零耦合）；不產 CLI。
8. **key 正規化**：target 正規化與 glossary matcher 同（NFKC + casefold，
   意圖原典 §5 不變契約）。

> **Oracle review 2026-08-12 修正（upsert identity 與 global/local 合併語意閉合）**：
> - **upsert identity = `(kind, target, scope, occurrence)`**——`occurrences`
>   陣列內每一項都是獨立 identity；scope=global 條目若列多個 occurrence，
>   每個 occurrence 獨立判衝突（不同 occurrence 各自保留，合併 = 同一
>   occurrence 同 target 的新建議覆蓋舊建議）。
> - **global 條目的全域語意 = 列舉的 occurrences 之外，另標「全書一致」**：
>   T06 dict_tags 投影消費的是 `scope=global` 條目的 `target→to` 純映射
>   （不依 occurrence）；local 條目只消費列舉 occurrence。
> - 同 target 同時有 global 與 local 條目（如「ペニス」global NR + 某章
>   local 例外）→ **各自保留**（global 投影 dict_tags；local 列舉套用，
>   套用時以 local 優先——occurrence 命中 local 則用 local 的 to）。

---

## 4. 技術決策（v12 資料層）

- **D1（單檔合一）**：**corrections.json**（`state/<book>/nlp/corrections.json`），
  單一檔、POS+NER 合一，entries 帶 `kind ∈ {pos, ner}`。**回應主上「why so
  many json」**——修正真相一份檔，不拆 pos/ner 兩檔。
- **D2（嚴格載入）**：`load_corrections` 對已存在檔**一次嚴驗**
  schema_version / revision / refined / entries，不符立即
  `ValueError("invalid_corrections:<reason>")`；**不做 setdefault 寬容**
  （P1-5）。缺檔 → empty。
- **D3（upsert 回傳值）**：`upsert_entry` 回傳 `"written"` / `"dropped"`；
  **移除 v10 `applied` 欄位**——overlay 即時純函數不落盤，套用狀態由消費端
  當下決定，非資料層狀態。
- **D4（refined 綁 digest）**：`mark_refined`/`is_refined` 承載
  `refined[chapter]` 的 kinds + source_digest 全匹配（P1-2，最小版——**不加**
  analyzer_id 等多欄位，Oracle 裁定過度）。
- **D5（投影基底）**：`to_dict_tags_projection(threshold=0.9)` 只出 **POS**
  word→tag 基底；**NER 轉 BMESO 屬 T06**（主上定案，§5）。

---

## 5. T06 dict_tags 投影契約（v12，主上 BMESO 定案——資料層配合事項）

> 主上原話（2026-08-12）：「I want NER's dict_tags with BMESO 標注集……
> dict_tags is N-gram to target NER. better **2 prefix + target NER** 或
> **target NER + 2 suffix**。」

- **本模組只出 POS word→tag 基底**（§3.5）；**NER 通道由 T06 組裝**（BMESO +
  N-gram tuple key，value 用 BMESO 標注集 Begin/Middle/End/Single/Outside，
  非 corrections 的 msra span label）。
- 來源條目：scope=global 且 confidence ≥ threshold（同 overlay 門檻語意）；
  local 不入投影；同 target 多條保留首見（確定性）。
- **投影不需要 from**（from-match 只在 apply_fixes/overlay 消費端）。
- 完整契約見 `flow-diagrams.md` 圖 2「T06 dict_tags 投影契約」+ research
  §8.6。T06 依此實作注入端。

---

## 6. Acceptance Criteria（v12）

- [ ] corrections.json roundtrip：寫入 → 讀回內容等價（含 revision 遞增、
      kind / occurrences / confidence / provenance / refined 完整保留）
- [ ] upsert：同 (kind, target, scope, occurrence) 重複寫入 → 高 confidence 勝、
      低者記 comment；不同 occurrence → 各自保留；回傳 "written"/"dropped"
      正確
- [ ] **無 `applied` 欄位**（v12 移除）；upsert_entry 不寫該欄位
- [ ] global/local 並存（Oracle review 2026-08-12）：同 target 同時有 global 與
      local 條目 → 各自保留；`by_occurrence` 命中 local 時以 local 的 to 優先
      （overlay 套用語意）
- [ ] `load_corrections` 嚴格校驗：對已存在檔 schema_version/revision/refined/
      entries 任一不符 → `ValueError("invalid_corrections:<reason>")`；**不做
      setdefault 寬容**；缺檔 → empty（revision 0）
- [ ] `mark_refined`/`is_refined`：kinds + source_digest 全匹配才視為已 refined；
      缺 digest 舊 record → 未 refined
- [ ] revision 語意：每次寫入 +1；空 ledger 起始 revision 0；重建判斷正確
- [ ] `list_low_confidence(threshold)` 過濾正確（= 門檻邊界測試：等於門檻算過、
      小於算低）
- [ ] `to_dict_tags_projection(threshold=0.9)`：僅 scope=global 且 conf ≥ 門檻的
      **POS** 條目 → word→tag 純映射；NER 不入 POS 基底（由 T06 轉 BMESO）
- [ ] schema_version 不符 → 明確錯誤，不靜默遷移
- [ ] 原子寫：並發/崩潰模擬下檔案不損毀；`.run.lock` 生效
- [ ] **glossary.db 零耦合**：模組不 import / 不寫 store 層
- [ ] 新增單元測試（test_ledger.py / test_corrections.py）覆蓋上述；全套件測試綠

---

## 7. 依賴 / 關係（v12）

- **前置：無**（本 task 是命令層的地基，可最先進行）
- 被消費：T06（prepare-nlp-cmd：LLM fixes 寫 corrections + dict_tags 投影基底
  讀 global_entries / to_dict_tags_projection）、T08（review-nlp：refine 寫
  corrections + --show-low 掃 list_low_confidence）
- 上游契約：r18-resume-nlp（T01）的 sidecar 契約（overlay 套用時讀取 segments
  做 from-match）；與本模組無直接耦合
- 與 T03（glossary-llm-loop，v12 主體已落地）分工：**T03 定 corrections 契約
  與 overlay 函式語意**（意圖原典 §8 + flow-diagrams 圖 2），本任務實作資料層；
  若 T03 已含資料層實作，本任務縮為補測試/對帳（在 child prd 標記）

---

## 8. Out of Scope（v12）

- 任何 CLI 命令（prepare-nlp → T06；review-nlp → T08）
- overlay 純函式（`apply_pos_ner_overlay` → T03 定義 + T09 接線）
- NER dict_tags 投影生成（**BMESO + N-gram → T06**；本模組只出 POS 基底）
- LLM refine / fix 產生（→ T03/T06/T08）
- glossary.db 任何寫入/刪除語意（全域禁止，零耦合）
- source-lexicon.tsv / upsert_term 契約小改（v3 作廢，見 Appendix B）

---

## 9. 決策軌跡：v9→v12 對照（防誤讀）

| 項目 | v9（DEPRECATED） | v12（CURRENT） | 為何改 |
|---|---|---|---|
| 檔案 | pos.json + ner.json 雙檔 | **corrections.json 單檔** | 主上「why so many json」 |
| kind 區分 | 靠檔名區分 | entries 帶 `kind` | 合一後需要 |
| occurrences 定位 | chapter/segment/token（缺 text_index） | chapter/**text_index**/segment_index/token 四元 | 與 SegmentRef 同構（v10 實證修正） |
| refined | 無（v9 未落） | `refined[chapter]` 綁 source_digest | 冪等落點（P1-2） |
| applied 欄位 | 無 | **移除**（v10 曾有，v12 刪） | overlay 即時純函數不落盤 |
| load 驗證 | 寬容 | **嚴格（P1-5）** | 主上人工續修入口，延遲炸最糟 |

---

## Appendix A（DEPRECATED，2026-08-12）：v9 原 PRD 全文

> **Deprecated by v12（主上定案 A + Oracle P0）**。本附錄為 v9 原 PRD 完整
> 保留（決策軌跡，不刪）。v9 把本任務 re-scope 為 correction ledger（雙檔
> 資料層），v12 改為 corrections.json 單檔合一。**任何「拆回 pos.json/ner.json
> 雙檔」的設計都是 v9 復辟，不得重引入。** 任何未來 AI session 讀到本附錄時
> 必須知道：這是歷史方向，不是現行設計。

### v9 Goal

建立 `state/<book>/nlp/pos.json` + `ner.json`（correction ledger，修正 SSOT）
的讀寫模組（`trans_novel/nlp/ledger.py`）：條目 upsert（帶 occurrence /
confidence / provenance）、revision 遞增、同 target+occurrence 衝突消解
（高 confidence 勝）、low-confidence 查詢（供 `review-nlp --show-low`）、
scope=global 條目列舉（供 T06 dict_tags 投影）。本 task 是命令層（T06/T08）
的共用基礎，不包含任何 CLI 命令。

### v9 Background（證據）

- **v9 核心模型**（meta design.md §1）：correction ledger = 唯一 SSOT；nlp
  sidecar（V1）是衍生投影，由 overlay 確定性重建；ledger 不觸 glossary store。
  Oracle 審查（意圖原典 §2）：① confidence 不進 sidecar（V1 不遷移）；
  ② ledger = 唯一 SSOT，dict_tags 投影由 T06 從 ledger 生成；③ fix 必帶
  occurrence（from-match 驗證）；⑤ ledger revision + 確定性 overlay 重建
  （消 LLM 重跑隨機）。
- **ledger 產物契約**（意圖原典 §3.2）：
  ```json
  {"schema_version": 1, "revision": 7, "entries": [
    {"target": "ペニス", "pos": "NR", "from": "NN",
     "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
     "scope": "global", "confidence": 0.97,
     "comment": "專名（器官），pos 應為 NR",
     "source": "prepare-nlp|review-nlp", "updated_at": "..."}]}
  ```
  `ner.json` 同構（`"ner": "B-ORG"`）。每條必帶 occurrences / scope /
  confidence / from / comment / source / updated_at（provenance）。
- **原子寫模式**：沿用 `write_json_atomic`（repo 既有）+ `.run.lock` 跨進程鎖。
- **upsert 語意參考**（store.py:380-437 `upsert_term` 三路徑：insert / unchanged /
  conflict 保留舊值）——ledger 沿用「保留語意」精神，但衝突消解規則不同：
  **同 target+occurrence → 高 confidence 勝，低者記 comment**（意圖原典 §3.3 套用規則）。

### v9 Requirements

1. `LedgerStore`（`trans_novel/nlp/ledger.py`）提供 pos.json / ner.json 讀寫：
   - 讀：解析 ledger（schema_version / revision / entries）；缺檔 → 空 ledger
     （revision 0）；schema_version 不符 → 明確錯誤（不靜默遷移）
   - 寫：原子寫（沿用 `write_json_atomic` 模式）；revision+1（每次寫入遞增，
     供 overlay 重建判斷「ledger 變了才重跑」與收斂判斷「一輪無新修正」）
   - upsert：by `(kind, target, scope, occurrence)`（見下 Oracle 註）；同 identity
     → 合併（高 confidence 勝，低者記 comment）；不同 occurrence →各自保留
     > **Oracle review 2026-08-12 修正（identity 與 global 合併語意閉合）**：
     > - upsert identity = `(kind, target, scope, occurrence)`——occurrences
     >   陣列內每一項都是獨立 identity；scope=global 條目若列多個 occurrence，
     >   每個 occurrence 獨立判衝突（不同 occurrence 各自保留，合併 = 同一
     >   occurrence 同 target 的新建議覆蓋舊建議）
     > - global 條目的全域語意 = 列舉的 occurrences 之外，另標「全書一致」：
     >   T06 dict_tags 投影消費的是 scope=global 條目的 target→to 純映射
     >   （不依 occurrence）；local 條目只消費列舉 occurrence
     > - 同 target 同時有 global 與 local 條目（如「ペニス」global NR + 某章
     >   local 例外）→ 各自保留（global 投影 dict_tags；local 列舉套用，
     >   套用時以 local 優先——occurrence 命中 local 則用 local 的 to）
2. **查詢介面**：
   - `low_confidence(threshold)`：列 confidence < 門檻條目（供 `--show-low`，
     COMMENT 機制，C6）
   - `global_entries(kind)`：列 scope=global 條目（供 T06 dict_tags 投影）
   - `by_occurrence(chapter, segment, token)`：供 overlay 套用時 from-match 驗證
3. **from-match 驗證支援**：overlay 套用時現標注 == from 才套用（防錯位）；
   ledger 層提供條目→(target, from, to) 的讀取
4. 模組不直接寫 sidecar（overlay 屬 T03/T06）；不寫 glossary.db（SSOT 治理）；
   不產 CLI
5. **key 正規化**：target 正規化與 glossary matcher 同（NFKC + casefold，
   意圖原典 §5 不變契約）

### v9 Acceptance Criteria

- [ ] pos.json / ner.json roundtrip：寫入 → 讀回內容等價（含 revision 遞增、
      occurrences / confidence / provenance 完整保留）
- [ ] upsert：同 (kind, target, scope, occurrence) 重複寫入 → 高 confidence 勝，
      低者記 comment；不同 occurrence → 各自保留
- [ ] global/local 並存（Oracle review 2026-08-12）：同 target 同時有 global 與
      local 條目 → 各自保留；`by_occurrence` 命中 local 時以 local 的 to 優先
      （overlay 套用語意）
- [ ] revision 語意：每次寫入 +1；空 ledger 起始 revision 0；重建判斷正確
- [ ] `low_confidence(threshold)` 過濾正確（= 門檻邊界測試：等於門檻算過、
      小於算低）
- [ ] `global_entries` / `by_occurrence` 查詢正確
- [ ] schema_version 不符 → 明確錯誤，不靜默遷移
- [ ] 原子寫：並發/崩潰模擬下檔案不損毀；`.run.lock` 生效
- [ ] **glossary.db 零耦合**：模組不 import / 不寫 store 層
- [ ] 新增單元測試（test_ledger.py）覆蓋上述；全套件測試綠

### v9 依賴 / 關係

- **前置：無**（本 task 是命令層的地基，可最先進行）
- 被消費：T06（prepare-nlp-cmd：LLM fixes 寫 ledger + overlay 重建 +
  dict_tags 投影讀 global_entries）、T08（review-nlp：refine 寫 ledger +
  --show-low 掃 low_confidence）
- 上游契約：r18-resume-nlp（T01）的 sidecar 契約（overlay 套用時讀取
  segments 做 from-match）；與本模組無直接耦合
- 與 T03（glossary-llm-loop，v9 主體 in_progress）分工：T03 定 ledger 契約
  與 overlay 函式語意（意圖原典 §3.2/§3.5），本任務實作資料層；若 T03 已
  含資料層實作，本任務縮為補測試/對帳（在 child prd 標記）

### v9 Out of Scope

- 任何 CLI 命令（prepare-nlp → T06；review-nlp → T08）
- overlay 重建函式（`apply_pos_ner_overlay` → T03 定義 + T06 整合）
- dict_tags 投影生成（→ T06）
- LLM refine / fix 產生（→ T03/T06/T08）
- glossary.db 任何寫入/刪除語意（全域禁止）
- source-lexicon.tsv / upsert_term 契約小改（v3 作廢，見 Appendix B）

---

## Appendix B（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢（主上第三次
> 方向糾正——「LLM 自動修正標注 + translator 直接吃」取代「人工 review →
> set → freeze → dict 注入」），本任務 re-scope 為 ledger 資料層。
> **任何未來 AI session 讀到本附錄時必須知道：這是歷史方向，不是現行設計。**

### v3 Goal

建立 `state/<book>/source-lexicon.tsv` 的讀寫模組（SSOT #1 的資料層）：TSV 3 欄
解析/寫入、freeze 標記、去重；並完成 glossary `upsert_term` 契約小改——
「existing.target 為空 → 直接填充、不記 conflict」。本 task 是命令層
（T06/T07/T08）的共用基礎，不包含任何 CLI 命令。

### v3 Background（證據）

- SSOT #1 = source lexicon，僅原文側（哪些詞、什麼詞性），控制 NLP 分詞，
  可凍結、每輪迭代更新（meta prd.md §核心模型）。
- 契約（meta design.md §2.3）：`source<TAB>type<TAB>status`；`type` ∈
  `noun|person|honorific|verb|adj`；`status` ∈ `pending|confirmed`；第一行可選
  header；`#` 開頭為註解。
- 位置：`state/<book>/source-lexicon.tsv` + `state/<book>/source-lexicon.frozen`，
  **nlp/ 之外**（Oracle P0-1：防被 prepare-nlp 清空）。
- `upsert_term` 現行語意（store.py:380-437）：新 source 才 insert；既有 target
  相同 → unchanged；不同 → conflict 保留舊值。錨點同步（target 空）撞既有
  非空 target 會走 conflict 分支打成假衝突 → 契約小改：`existing.target` 為空
  → 直接填充（store.py:428 前加判斷）。現有庫無空 target 條目 → 零影響。

### v3 Requirements

1. `LexiconStore` 提供 TSV 讀寫：讀（3 欄 TSV、header/註解/UTF-8、非法值報錯）、
   寫（原子寫、保留註解與順序）、去重（by source+type）
2. freeze 標記：`.frozen` 寫入/判讀；freeze 後全表視為 confirmed
3. `rebuild_fingerprint` 計算：`hash(source_digest + analyzer_id + dict_identity)`
4. `upsert_term` 契約小改：existing.target 空 → 直接填充、不記 conflict；非空
   → 行為不變。附測試
5. 模組不直接寫 glossary.db（除 upsert_term 契約外零耦合）；不產 CLI

### v3 Acceptance Criteria

- TSV roundtrip（header + 註解 + 3 欄等價）；非法 type/status 明確錯誤；
  去重合併；freeze/unfreeze 判讀；rebuild_fingerprint 穩定；upsert_term 空
  target 填充無 conflict；既有 extractor/refine/seed 測試綠；新增單元測試。

### v3 依賴 / Out of Scope

- 前置無；被消費 T06（錨點同步）/T07（set CLI）/T08（候選合併）
- Out of Scope：CLI 命令（→T07）、dict 組裝/注入（→T06+T03）、錨點同步流程
  （→T06）、LLM 候選（→T08）、glossary.db 刪除/重建（全域禁止）

# PRD — JA NER 修正架構 A2：fix-nlp 改造 + apply-nlp + lexicon 拆分 + list-new

> **版本狀態**：A2 現行契約（2026-08-16 主上四連裁示定案 + 本 session P0/P1a 裁示）。
> SSOT = 本檔 + `design.md` + `implement.md` + `HANDOFF_0816_1041.md`（brainstorm 收斂）+
> `HANDOFF_0816_1241.md`（四連裁示）。主上原話 verbatim 一律以
> `.trellis/tasks/08-11-prepare-nlp-loop/research/master-quotes.md` 與 HANDOFF 為準
> （一字不改含錯拼），本檔內嵌引用，不指涉別檔。

## Goal

JA 書 NER 修正迴圈（主上 workflow 願景）落地：tok/pos 不再作為 NER 修正通道
（實錘：ja 無單任務 NER、MTL tok dict_force 搞壞輸出、`_apply_tok_dict` 不影響
NER），NER 修正全走 HanLP `dict_tags` 直通。

**主上 workflow 願景 verbatim（A2 案定案，HANDOFF_0816_1041.md:56-66，一字不改）**：

> 「A2:
> 1. MTL 京都 MTL 整包
> 2. keep tok/pos
> 3. keep extractor 高频名词（tok+pos 聚合）for me review,
>    prompt 只留 REVIEWED NER. and NER sequence I want to convert to strlen of orig stance or inject into like
>    "... <person>羽根田</person> ..."
>    for exclude "くんが/person" noise
> 4. fix-nlp --tok/--pos remove
> 5. fix-nlp --ner (自動推導 tok/pos 段 => but marking NER need TOK seq number?)
> 6. analyzer_id 五態 => only orig stance + NER」

**主上補充 verbatim（Q1/Q2/Q3 答，HANDOFF_0816_1041.md:68-73）**：

> 「Q1. Yes, keep fix-nlp existing 輸出 nlp.json
>     Yes, prompt 只剩 REVIEWED NER 注入段，名詞聚合退到 review 用。
> Q2. Find smarter way? use TOK[-1]TOK[n]TOK[n+1]...TOK[n+m]TOK[n+m+1] to string replace over orig string as 'TOK[-1]<PERSON>TOK[n]TOK[n+1]...TOK[n+m]</PERSON>TOK[n+m+1]'
>     per stance replace and save / overwrite into chapter.json with new command `apply-nlp`? naming suggesting?
> Q3. yes, Add key to nlp.json to mark reviewed?」

**主上最後一問 verbatim（C4，HANDOFF_0816_1041.md:84-88）**：

> 「C4. try 非實體文字原樣保留，空白/標點不受影響.
> but:
> Can I mark NER as PERSON:FEMALE?
> Can I mark NER as BODY (not MSRA tag?)」

**推導（為何 tok/pos 移除）** [KNOWN]：ja 無單任務 NER 模型（`hanlp.pretrained.ner`
全文僅 zh MSRA 3 款 + en CONLL03）→ NER 唯一來源 = 京都 MTL 內部 ner task；
tok 修正三路皆死（無單任務 NER / MTL tok dict_force 搞壞輸出 `波多江`→`江波多江` /
`_apply_tok_dict` 只改 tok/pos 不影響 NER）→ NER 修正全走 dict_tags 直通。
**代價**：tok 修正永遠幫不了 NER，兩者徹底脫鉤；`--to` 變體掃描需逐型態產 dict_tags
key（一個 key 只修一種錯切型態）。

主上理想迴圈（本 task 範圍 = 步驟 1-10）：

```
1.  prepare-nlp                       # 初始標注
2-3. fix-nlp term1/term2              # --idx 定位 --to 期望實體 --tag label
4.  prepare-nlp --apply               # 增量重標 + 套用 dict（reviewed 不丟失）
5.  fix-nlp --list-new                # 列 entities/nouns noreview 待辦
6-7. fix-nlp term3/term4
8.  prepare-nlp --apply
9.  fix-nlp --list-new
10. apply-nlp                         # REVIEWED NER → source_annotated
11. prepare                           # 舊 pipeline（analysis + glossary seed）
12. translate
13-14. fix-nlp term5/term6            # 翻譯途中新實體
15. prepare-nlp --apply
16. apply-nlp
17. prepare --update                  # ← 新 task（analyzer 吃 NER + seed_glossary）
18. translate
```

本 task 範圍：步驟 1-10（fix-nlp 改造 + prepare-nlp --apply + list-new + apply-nlp）。
步驟 17（prepare --update / analyzer 吃 NER）= **新 task**（主上 S3 定案拆新 task）。

## Requirements

1. **fix-nlp CLI 語法重造**：
   - `--idx <chapter>/<stance>/<tokN>`（0 起）取代 `--chapter/--stance/--term/--token-index`
   - ner 通道：`fix-nlp <book> --idx 3/5/7 --to 羽根田 --tag PERSON:FEMALE`
     - `--to` = 期望實體 surface（grep 錨）→ 掃全書所有錯切型態（羽根/田、羽根/田/先…）→ 逐型態產 dict_tags key
     - `--tag` 自由 label（PERSON:FEMALE / BODY 實錘可行）
   - tok 通道（zh/en；ja 移除）：`--idx 3/5/7 --tok 錯切NG --split a,b`
   - pos 通道（zh/en；ja 移除）：`--idx 3/5/7 --pos token --tag POS`
   - 三通道共用 `--idx` 語法（ja/zh/en）
2. **reviewed SSOT = manual dict**（主上裁示 2026-08-16 A 案）：fix-nlp 寫入 ner 條目（含 `surface/label/occurrences`）即 reviewed；**nlp.json 形狀不改**（真書實錘：ner 條目 100% list 形狀，全書 1533 條）——reviewed 判定一律以 manual dict occurrences 為源，consumer 讀取時比對；`prepare-nlp --apply` 重標不丟失（manual dict 不變）
3. **`prepare-nlp --apply`**：增量重標（只重標 dict 影響的章/段，跳過未變章）+ 套用 dict_tags
4. **`fix-nlp <book> --list-new`**：列 entities_noreview + nouns_noreview 待辦清單（console + `state/<book>/ner_candidates.csv`，每行 = 一個錯切出現，含 reviewed=false 供主上 review 校正）
5. **`apply-nlp` 新命令**：REVIEWED NER → **source string replace 渲染**（主上裁示 2026-08-16）——tokens-join length 定位（manual dict `tokens` N-gram 在 sidecar tok 匹配 → 累計 offset → 驗證 `src[off:off+len(surface)]==surface`）→ 包**完整 free label** `<PERSON:FEMALE>羽根田</PERSON:FEMALE>` → chapter.json `source_annotated`（不覆寫 source）；手動 + `--chapter`（default all）；**abs_off 降序逆向組裝**（同段多 NER 前面插入不偏移後續）；同段不足 occurrence 序號 → 跳過該 occurrence
6. **lexicon 拆分**：lexical_evidence 的 entities + nouns 各拆 `_reviewed`（進 prompt）/ `_noreview`（待辦）→ `entities_reviewed/entities_noreview/nouns_reviewed/nouns_noreview`
7. **extractor prompt 改造**：只吃 `*_reviewed`；`*_noreview` 退待辦（--list-new 顯示）
8. **analyzer_id（ja）**：維持純 MTL 格式（實錘現況已如此）即「orig stance + NER」語意；zh/en 五態不動
9. **zh/en 分流**：tok/pos 通道保留、--idx 語法統一；ja tok/pos 移除（A2-4）

### 渲染規則四連裁示 verbatim（HANDOFF_0816_1241.md，一字不改）

**source 為錨（非 NER tokens 渲染）**：

> 「Dont force on rendering source_annotated from NER tokens. Can we source_annotated
> from source? with string replace from splited NER TOKENS? Use COT to try can we cover this」

**joined token length 定位**：

> 「Maybe we still can reference joined NER TOKEN length to hit str_replace start from
> bytes? Use COT to try can we cover this」

**裁示 A（完整 free label）/ B（occurrence 全書錯切出現）**：

> 「A. 完整 free label / B. occurrence 記錄範圍 = 全書錯切出現 to make me review also」

**指正同段多 NER offset 偏移**：

> 「Notice that, one stance may have more than one NER; fix one NER will cause secord
> NER's place to swifted」

**reviewed A 案（nlp.json 形狀不改）**：

> 「OK, a」

**決策鏈（渲染規則收斂，SSOT = HANDOFF_0816_1241.md:46-56）**：

| # | 決策 | 定案 |
|---|---|---|
| D1 | apply-nlp 渲染來源 | **source 直接 string replace**（非 TOK context replace、非 NER span 渲染）——source 字元序永遠對，錯切只在 MTL token 層，surface 天然是 source 子字串，型態差異在 source 層全部抹平 |
| D2 | 定位演算法 | **tokens-join length**（主上提案）：manual dict `tokens` N-gram 在 sidecar tok 匹配（occurrence 消歧）→ `abs_off = sum(len(tok[:start])) + join(tokens).find(surface)` → 驗證 `src[off:off+len(surface)] == surface` 才 replace |
| D3 | inline label | **完整 free label**：`<PERSON:FEMALE>羽根田</PERSON:FEMALE>`（裁示 A，非主 label） |
| D4 | occurrence 範圍 | **全書錯切出現**（裁示 B，非只錨點）——apply-nlp 全標、csv/list-new 全列供主上 review 校正 |
| D5 | 組裝順序 | **abs_off 降序（由後往前 replace）**——同段多 NER 前面插入不偏移後續 offset（ch10 seg56 實錘） |
| D6 | reviewed 判定 | **A 案**：nlp.json 形狀不改（raw MTL list），reviewed SSOT = manual dict occurrences，consumer 讀取時比對判定，不寫回 nlp.json |
| D7 | csv 欄位 | `chapter,segment,occurrence,surface,label,reviewed`（每行 = 一個錯切出現） |

**否決軌跡（防未來 AI 重蹈，勿復辟）**：

- **否決「TOK context replace + join 保真」渲染**：型態 3/4（token 內二次錯切
  `田先生……`/`田先生、す`）無法以 NER dict_tags 乾淨修正（ja 無 tok 通道 + MTL
  內部重切 + dict_tags 不能拆 token = 結構性死結）→ source replace 直接繞過。
  主上原話：「ok, help me desgin rederning rule for emitting: - 型態 3：('羽根',
  '田先生……') → (B,E) → 產出 羽根田先生……/PERSON ❌ 把「先生……」（敬稱+省略號）
  包進實體。 - 型態 4：('羽根','田先生、す') → (B,E) → 產出 羽根田先生、す/PERSON
  ❌ 把「、す」... Make it clean <PERSON>羽根田</PERSON>先生 to annaotated stance
  without fixing NER tagging clear. Like add regex annotataion for token splitting
  to rendering?」（HANDOFF_0816_1241.md:25-26）
- **否決「純 str.find 第 k 次」定位**：同段同 surface 多出現（seg342 實錘 2 處
  羽根田）或前綴連體 token（`……羽根田` 單 token）會錯標；tokens 匹配定位只標
  「tok 層確認錯切且已 fix」的出現，與 reviewed = manual dict 語意一致。
- **否決「順向 replace」**：同段多 NER 前面插入 tag 使後續 offset 偏移（主上
  指正「secord NER's place to swifted」）→ 逆向組裝（abs_off 降序）。
- **否決「nlp.json 加 reviewed 欄位」**（B 案）：真書 ner 條目 100% list 形狀，
  破壞既有 sidecar 形狀需 migration → A 案不寫回（主上「OK, a」）。
- **否決「第一輪 plan review 5 個推演 P0」**（主上駁回「你這些都是猜測的錯誤。
  從我給的書找出實證來」）：ch2 垃圾 tag 量化把真名誤算（柊木/与野/波多江是
  正確實體）、--apply 增量失效是 [INFERRED] 推論非必然——空想不參與決策。
- **否決「外部 tok dict → NER 自動改善」**（HANDOFF_0816_1041.md 否決軌跡）：
  ja 結構性不存在（無單任務 NER + MTL 內部重切）。代價：tok 修正永遠幫不了 NER。
- **否決 MTL tok dict_force**：搞壞輸出（江波多江）。代價：ja tok 修正只能靠
  runner 後處理，且 NER 不受影響。
- **否決覆寫 chapter.json source**：那是原書 SSOT → 新欄位 `source_annotated`。
- **否決 review-nlp 命名**：主上明確「Sorry, use `fix-nlp`, no `review-nlp`」（C1）。

## Acceptance Criteria

- [ ] `fix-nlp --idx` 三通道語法正確（ner/tok/pos；ja tok/pos 報通道已移除）
- [ ] ner 通道 `--to 羽根田 --tag PERSON:FEMALE`：grep 全書錯切型態 → manual dict 逐型態 key（用實際錯切 token）+ occurrence 清單（全書錯切出現，非只錨點）+ csv 記錄
- [ ] 自由 label（PERSON:FEMALE / BODY）寫入生效（`_BMESO_TAG_RE` 放寬）
- [ ] reviewed SSOT = manual dict occurrences；`prepare-nlp --apply` 重標後判定結果一致，**不丟失**；nlp.json 形狀不變（raw MTL list）
- [ ] `prepare-nlp --apply` 增量：未變章不重標（analyzer_id/source_digest 未變跳過）
- [ ] `fix-nlp --list-new`：entities_noreview + nouns_noreview 清單 + `ner_candidates.csv`（欄位 chapter,segment,occurrence,surface,label,reviewed；每行一個錯切出現）
- [ ] `apply-nlp`：source string replace 渲染——型態 1-4（`羽根/田/先/生のこ` vs `羽根/田先生……`）全產出 `<PERSON:FEMALE>羽根田</PERSON:FEMALE>先生……`（完整 free label）；非實體文字原樣；--chapter 單章；source 不被覆寫；同段不足 occurrence 序號跳過；**同段多 NER 逆向組裝（abs_off 降序，前面插入不偏移後續，ch10 seg56 三 NER 實錘）**
- [ ] Segment round-trip：save_chapter → load_chapter 保留 `source_annotated`
- [ ] lexicon 四組拆分：`entities_reviewed/entities_noreview/nouns_reviewed/nouns_noreview`；extractor 只吃 reviewed
- [ ] 舊 chapter（無 source_annotated）extractor 退化不注入（byte 相同）
- [ ] analyzer_id（ja）維持純 MTL 格式；zh/en 五態不動
- [ ] ruff 全綠；pytest 全綠（新行為有測試：--idx、--to 變體掃描 + occurrence、reviewed 派生、--apply 增量、list-new、lexicon 拆分、source replace 渲染、Segment round-trip、zh/en 分流）

## Notes

- 實驗書：`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下/`（ch2 垃圾 tag / ch4 seg199 錯切案例；主上 Q6 指定：「Sure, tune it. I like `全人類が全裸で日常生活を送ることになった結果、女友達_(鵠 , 睦月堂)_(ja)__RankNA_ID119844961_1f9faa9070b44c282e82331a06320e44.epub` a lot」）
- 範圍外（新 task）：`prepare --update`（analyzer 吃 NER + seed_glossary）——本 task 只到 apply-nlp
- 前一 session RD-7 commit 待主上確認（`./git_commit_msg`）——共用 cli.py/ledger.py/extractor.py，commit 順序先 RD-7 後本 task

### 本 session 追加裁示（oracle 審查後，2026-08-16 本 session）

- **P0（zh/en tok/pos 修正不被 `--apply` 套用）**：主上裁示**不修**——現行書種
  只有 JA（tok/pos 通道已移除），zh/en 待有真書需求再處理；不宣稱「zh/en 分流
  已滿足」。詳見 `flow-diagrams.md`「已知限制」記錄。
- **P1a（manual NER entry label/BMESO tags 未驗證）**：主上裁示**不修**——ja
  自由 label 本就要寬鬆 grammar；畸形 label 屬人工手改 SSOT 自我傷害，非自動
  通道風險。詳見 `flow-diagrams.md`「已知限制」記錄。
- **Orchestrator workflow 收斂**：主上批准 ora-1 架構建議——`_run_nlp_annotate`
  簽名統一、刪 `_resume_nlp_annotate` 淺層分支、`apply_nlp_annotate` 收斂為
  完整 workflow（manual dict 嚴格載入 → ner reviewed surfaces → source grep
  受影響章 → 同一次 runner 呼叫重標），ner-only 行為不變。
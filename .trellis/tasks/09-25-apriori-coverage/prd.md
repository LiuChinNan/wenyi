# Apriori cue-conjunction mining for coverage

> CURRENT：規劃收斂完成；2026-09-25 使用者選定 A+B 及五點細化；inline 實證完成；待使用者審閱後才可 `task.py start`，尚未授權實作。

## Goal

提高逐書說話人建議對人工審校的實用覆蓋，同時處理 **A：原本 none 的段落增加可溯源建議**，以及 **B：原本 ambiguous 的段落獲得消歧證據**。保留確定性、可解釋、無自動寫入契約。日語／小說知識用於提出新線索家族；只有人工確認對話能授權線索與說話人的關係。Apriori 是待驗證候選形狀，不是交付目標。

First-principles restatement: user reviews 10 segments, ~1 gets a suggestion. Problem = decisive cues too sparse (~10 short voice cues; habitual n-grams filler-heavy). Apriori is one candidate mechanism, not the goal itself.

首個 proof 收斂為**本段同一 quote-span 內有序 2-item conjunction**；next-segment 開頭 hint 列第二擴張，不進首 proof。

## Background and confirmed facts

- [KNOWN·HIGH] 父任務 `09-25-generic-speaker-classifier` v1 backend+UI+weak 已完成，尚未提交。`trans_novel/agents/voice_classifier.py:51-88` 宣告 self/opening 為 decisive、final/politeness/address 為 supporting；但 `:265-270` 實際按觀察到的 speaker 數設定 role，**不能把宣告值當成現行運行結果**。
- [KNOWN·HIGH] 父任務 `design.md` 歷史 smoke 快照：21 chapters、2312 candidates — suggested 585 / ambiguous 260 / weak 19 / none 1448（`../09-25-generic-speaker-classifier/research/smoke_weak.py`）。本輪快照不同，不混用。
- [KNOWN·HIGH] 父任務 `research/human-dialogue-voice-evidence.md:13-15` 歷史快照 654 confirmed labels（波多江秀一 255 / 柊木静音 197 / 与野莉々子 153 / rest ≤25）。不由數量不均直接推論過擬合（降級見 LEGACY）。
- [COMPUTED·HIGH] 本輪凍結快照（`research/quote-span-ordered-inline-output.json`）：whole confirmed `791`；`is_direct_quote` 整段直引 `771`；quote-span 授權 `771`；非授權 `20`（純『』段、混合敘述、外層「」內嵌『』轉述各有實例）。現行 API 基線（21 章）：`suggested=402 / ambiguous=384 / weak=29 / none=1429`（2,244 candidates）。
- [COMPUTED·HIGH] 有序 2-item 探針（`research/probe_quote_span_ordered_inline.py`，fixtures PASS，`STATE_UNTOUCHED=True`，~6s）：mined `18`、全域唯一且 `≥2 distinct anchors` 有效 `10`、colliding `0`（窄候選集內）；strict overlay promoted `15` / abstained `0`；promoted 例前 8 全為波多江秀一（偏態警訊，不作覆蓋已解決結論）。
- Existing guards that must survive: direct-quote-only authorization (`is_direct_quote`, `voice_classifier.py:142-154`，nested『』不授權）、written-form preservation (あたし vs アタシ）、utterance-final boundaries (わ vs だわ，NFKC `...` space）、address = hearer not speaker、chapter-roster scoping、read-only suggestions、human-only write path。
- User rejections in force: no statistical/probabilistic classifier、no long benchmark、no `analysis.json` runtime cue/binding input、no HanLP sidecar、no auto-write、no cross-book transfer。
- `geju` trap to avoid: compatibility worship of current 69-rule set / habitual n-gram pile. `goudi` pressure: first proof must be a narrow slice with stop rule, not a full mining framework.

## Requirements

- R0. 使用者選定 A+B：分開報告 none→suggested 與 ambiguous→suggested 的變化、失去的既有建議及新增證據；不能用總命中數或 weak 數掩蓋兩項目標。
- R1. Conjunction rules derive ONLY from confirmed quote-spans (`「」`/`『』` per-segment inner spans)，per-book isolated, with `chN:segment` anchors per conjunct；ordered pair `(a before b)` 與 `(b,a)` 為不同 key；僅同一 quote-span 共現建 anchor。
- R2. Single-colliding cues stay supporting-only；conjunction 僅在全域先驗唯一 + 同一 speaker `≥2 distinct anchors`（experimental 閾值，待批准）+ 與既有 decisive 證據一致（否則 abstain）時晉升。
- R3. 不引入機率／統計分類或 confidence 排序；support/min-count 皆為待批准的實驗常數，不作已定契約。
- R4. Suggestions stay read-only (`suggested`/`ambiguous`/`weak`/`none` semantics unchanged)；weak extension 不變；human apply 走既有 `speaker-batch`。
- R5. 優先 stdlib-only、無 state migration；同一語料與執行路徑比較成本（歷史約 0.14s/GET 僅參考，非硬性門檻）。
- R6. 精確字形候選（自稱字形、開頭反應、句末語氣組合、句末 cut-off `っ/ッ`）須附本書 confirmed source 錨點與全域+章 roster 碰撞；普通拼寫（ordinary yoon、延長/波線）及小假名本身不作獨立 identity，僅 control/conditional。
- R7. Next-segment 非對話開頭 hint 列第二擴張：窗口僅同章 `+1` 且無引號段開頭、標 `next_seg` 位置、僅 supporting、衝突 abstain；裸名匹配已證偽（增益≈0），後續只考慮「人名 + 發話動詞」框架；首 proof 不納入授權集。

## Acceptance Criteria

- [ ] 同一語料指紋下四態基線、各候選家族分布、`file:line` / `chN:segment` 錨點皆有可重跑探針記錄（本輪：`probe_quote_span_ordered_inline.py` + output JSON）。
- [ ] 有序 valid pairs 各附 2 anchors 及全域/章 roster 碰撞；strict overlay 遷移矩陣 + per-speaker 增益/丟失表齊備；不把覆蓋稱為準確率。
- [ ] Fixtures PASS：舊 cue 空集 AND 仍空、lexical vs 句末 `っ` 區分、きゃ/キャ control 歸屬、order-reversal 不同 key、A2/B1 碰撞拒判。
- [ ] `design.md`、`implement.md` 收斂，首 proof、停止條件、不做事項、驗證 owner 明確；`implement.jsonl`/`check.jsonl` 具真實條目。
- [ ] 使用者審閱規劃製品並另行授權後才可 `task.py start`；不自動進入實作。

## Out of scope

- Statistical/probabilistic classifiers（含 confidence 排序）、cross-book speaker transfer、LLM rerank、HanLP runtime inputs、persisted model registry、auto-apply/auto-write、long benchmark、大標註運動。
- 無序全集 Apriori、高階 itemset、頻繁 n-gram 堆疊；小假名/ordinary yoon/延長作獨立 identity；next-segment 納入首 proof 授權。

## Open questions (genuinely product, blocking start if undecided)

- Q1. `≥2 distinct confirmed span anchors` 可否作為最小人類證據門檻？（技術實證已備，待產品拍板。）
- Q2. 未來 narrow candidate 在達 decisive 門檻前，可否以 `weak` 展示？還是只有達標者才顯示？
- Q3. 「人名 + 發話動詞」非對話後段框架是否值得做第二輪只讀探針？（裸名已證偽不做；首 proof 不依賴此答案。）

## 使用者決策與推理鏈

> A + B; use your Japanese langulage knowledges + Japanese novel knowledges ; Find like small katana or small characters to enhance rules

- [KNOWN·HIGH] 同時選 A+B；不再二選一，也不是只放寬為 weak。
- [INFERRED·MED] `small katana` 解讀為 small katakana／小假名與字形表現；同時查看片假名和平假名，不聲稱術語已確認。
- [COMPUTED·HIGH] 純粹組合既有 cue 不會創造新 cue 命中：既有 cue 空集的任何非空 AND 仍空（fixture 重現）。故 A 需新抽取/可見性，B 需同 span 聯合證據。
- 代價：A+B 比單純加組合多一個線索發現步驟；先做有界只讀實證，不擴張為長期準確率研究或新分類框架。
- 日語知識只提出候選抽取方式，人工確認對話才授權 speaker；不以刻板角色／性別形象替代本書證據。

> 1. detect dialog characters between 『』 or 「」 only per segements
> 2. Find a generic algorithm to build per-book classifier from manaully reviewed segement, like Apriori
> 3. Apriori is set-based; but Japanese language detect should be list, ie, a-b-c, a-c-b, b-c-a, c-b-a maybe different? I don't know, I don't known japanese.
>    You know, you desgign.
> 4. There are some hit leave for Japanese people to guess who is speaker already, it's Japanese light noval trandition.  This is the target of Apriori.

- [KNOWN·HIGH] Quote scope 收斂為 per-segment 只取 `『』` / `「」` 內字符；nested『』轉述不歸屬外層標籤。
- [KNOWN·HIGH] 目標為 generic per-book builder，不跨書遷移 speaker；Apriori 為候選形狀之一。
- [INFERRED·MED] Set vs list：開頭/句末位置本身攜信息，`(a,b)` 與 `(b,a)` 計為不同 key；語序語義由語料實證決定，不由空想決定；使用者授權由我方設計。
- [INFERRED·MED] Light-novel tradition 界定為同一 quote-span 內 surface habit（開頭反應、精確自稱、句末組合），不是作者意圖考據。
- 代價：quote-span 化 + 順序敏感擴大規則空間；首 proof 限有序 2-item，先證偽再擴張。

> 5. The next segement's begining sanatnce may has hit also

- [KNOWN·HIGH] 原話逐字保留；解讀為同章 `segment.index+1` 開頭句可能含 hint，列第二擴張，不進首 proof。
- [INFERRED·MED] 跨段與本段授權不同源（敘述者/他者/場景承接皆可能）；未量測前不預設指向本段說話人。
- 代價：跨段有標籤洩漏與敘述者混淆風險；先完成本段有序 proof，再量測後段增益/誤傷。

## 使用者決策 C：view-only dump（2026-09-25，verbatim）

> C, view only, dump rules only, no anchor index dump; dump only when build time; overwrite existing json;

- [KNOWN·HIGH] 落盤範圍收斂為 `state/<book>/voice_rules.json`：`speaker → [regex, ...]`（decisive 單 cue pattern + 有序 pair 順序近似 `A[\s\S]*?B`），**無 anchors、無 `chN:segment`**；僅構建時原子覆寫；matcher 永不讀回；view-only。
- [KNOWN·HIGH] 副作用邊界修正：GET 零副作用收斂為「章節 JSON 與 events.jsonl 不寫，唯一的 state 寫入是 `voice_rules.json` 覆寫」；state-hash 比對須排除此檔（`smoke_weak.py` 已排除）。
- 代價：持久 derived cache（非 SSOT）隨審校推進而刷新；刪檔即回滾，無遷移。

## LEGACY：首輪草稿更正軌跡

- DEPRECATED by 本輪 A+B 決策：Q1 原要求 A/B/C 單選，使用者選定 A+B。
- DEPRECATED by 本輪證據校準：原句「Any frequency mining will overfit majority speakers unless guarded.」没有重現依據，降為 [INFERRED·LOW] 未驗證假設，不參與設計決策。
- DEPRECATED by 本輪抽取／組合分工：先前以既有 `アタシ+だぜ` 推薦 none→suggested，忽略 constituent cue 已可命中；保留為否決軌跡，不作本輪 A 的證據。
- DEPRECATED by 本輪 inline 實證：前輪 broad 小假名 CUT 與 `75/36` pair 數字僅對 broad 家族與 support-filtered 舊探針有效；精確字形 + 有序 pair 另見 `research/quote-span-ordered-inline.md`，舊數字不作否決全部候選的依據。

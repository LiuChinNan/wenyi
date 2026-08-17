# 排版線索分層與全文重排契約（Layout Clues & Full Reflow）

> **status: [定]（2026-08-13 主上裁示）**。本檔是「zh-TW 全文重排版（可選）」願景的
> **排版線索契約 SSOT**——所有 task（`08-13-zh-tw-full-reflow`、`08-11-prepare-nlp-loop`
> 及其 children、`08-13-T05-sidecar-contract`）與消費端（ingest/segmenter、nlp、
> assemble、postprocess、未來重排渲染器）都以此為準。
>
> **寫作標準（主上原話，一字不改）**：「to use 第一性原則、對抗性審查……沒有把我在
> context 對話中的意圖，太過精減，變成 low entropy text。你應該改寫並擴展我的
> context，變成 high entropy context」。**本檔每一條契約都附主上原話、實證出處、
> 否決軌跡與代價——讀者必須看到意圖鏈，而非只剩一行結論。**（對照：08-12-spec-prd-
> rewrite-v13 已把 `flow-diagrams.md` sidecar 段依此標準重寫，本檔同標準。）

---

## 1. Scope / Trigger

> **CURRENT override（2026-08-17，08-17-nlp-util-grep-context）**：本檔關於
> EOS 模型、regex 段內切句、`token_eos` 與 `eos:` 身分段的敘述均
> **DEPRECATED**，保留作決策軌跡。現行投影為非空
> `segments[].sentences = [source]`；source 仍是排版線索 SSOT。

- **Trigger（主上原話，2026-08-13 14:08:57，msg_ff9bcf13a，全書重排願景的誕生句）**：

  > 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。
  > 很明顯，\u3000 是小段落的分隔，可以視為以後重新排版的 `<br/>`
  > 幫我以"以後要做zh-tw全書重新排" 來思考，盡量保留排版線索呢?」

- **第一性原理（為何引入 NLP）**：NLP（tok/pos/ner + EOS 句界）**不是只為翻譯服務**。
  主上引入它的**根本目的是為全書重排儲備語義結構與排版線索**。因此「排版線索是否
  保留」不是工程偏好，而是**願景成立的先決條件**——線索丟了，重排就無從渲染。
- **第一性原理（\u3000 的本質）**：`\u3000`（U+3000 全形空格）不是雜訊、不是空白字元，
  是**作者在源文留下的段落微結構**——小段落分隔。在重排語境它等同 `<br/>`（段內換行）。
- **本檔解決的問題**：排版線索（L0-L5）是什麼、分幾層、每層誰持有、怎麼零丟失、
  重排渲染時怎麼用、消費端（assemble/postprocess/重排器）必須守哪些契約。

---

## 2. 排版線索分層（L0-L5）[定]

| 層 | 排版線索 | 第一持有層 | 投影/輔助持有 | 重排渲染（zh-TW） | 語義地位 |
|---|---|---|---|---|---|
| **L0 章節** | 章/節邊界、空行 | source（upstream 零處理） | chapter 結構 | 章節結構 | 非語義 |
| **L1 段落** | 空行分隔 | source | 空段（sidecar 同構條目） | `<p>` | 非語義 |
| **L2 小段分隔** | `\u3000`（U+3000，句首） | source | 句子投影保留（EOS 模型 C' 佔位符 / regex 不吞空白） | `<br/>` + 縮排 | 非語義 |
| **L3 句子** | 句末標點（。！？…） | source | 句子投影（EOS 模型 / repo `_SENT_SPLIT` 分流，2026-08-17） | 句號邊界 | 非語義（標點） |
| **L4 語氣單位** | `…`（省略號）獨立句 | source | 句子投影（同 L3 分流） | 保留中文省略號 `……`（target 側；source 側保留 U+2026 原樣，見 §2.1 分欄） | 非語義（標點，兼語氣） |
| **L5 標注** | tok/pos/ner（專名/語氣詞） | — | HanLP sidecar | 重排時語義輔助 | 語義輔助 |

### 2.1 逐層契約（含主上原話與實證）

**L0 章節 / L1 段落（source 天然持有）**

- 章/節邊界與空行分隔是**源文結構本身**，upstream 零處理即天然保留
  （`text_reader.py:40-84` 按標題/空行分章分段）。
- **實證限制（語言認知學 review 2026-08-13 修正）**：純文字 ingest **不產空
  Segment**——`text_reader.py:43` `[p.strip("\n") for p in parts if p.strip()]`
  過濾空白塊、`models.py:57` `text_segments` 以 `source.strip()` 濾空。故「空段
  = 空行邊界載體」僅在**特定 ingest 明確保留空 Segment** 時成立（sidecar 同構
  層的空段守則不變，見 flow-diagrams.md T05）。
- **Gap（需另立 task 實測）**：若承諾全書 `<p>` 重排，text reader 必須先定義/
  實測空行邊界保留策略——目前純文字路徑**無法**經 sidecar 還原空行。
- **不變契約**：不得為了任何處理從 source 移除空行/空段。動 source =
  `source_digest` 變 → 全書重譯（見 §5.3）。

**L2 小段分隔（`\u3000`，本願景核心）**

- **主上原話 ①（2026-08-13 13:43:56，msg_ff9a60a04，無效舉證裁示）**：

  > 「很好，但是 `\u3000` 是排版，無關翻譯。`\u3000` 是翻譯錯誤是無效舉證。
  > 它應該被斷句。開一個排版相關的 task，加入 `\u3000` 是排版的相關」

- **裁示意義**：T04 曾把「含 `\u3000` 段 324 段 join-fail」列為句界缺陷——**無效舉證**。
  `\u3000` 是排版（小段分隔），不是翻譯錯誤。但它**應該被斷句**：EOS 依標點切句時
  `\u3000` 作為句間分隔位置保留，不是被 strip 吞掉。
- **C' 保護策略（2026-08-13 主上裁示，已落地）**：`_sentence_projection` predict 前
  `source.replace("\u3000", "\x01")`、predict 後 `sentence.replace("\x01", "\u3000")`。
  實測（`eos_preserve_probe.py`）：斷句一致性 **5/5**、join(sentences) == source
  **逐字元成立 5/5**、324 段 join-fail **→ 0**、`\u3000` 落在句首保留
  （`'\u3000なにひとの裸…'` 案例）。
- **被否決選項**：a) 去空白比較（`"".join` 前先 strip）——否決：保真守則喪失逐字元
  意義；b) 保持現狀吞掉——否決：排版線索在投影層丟失 = 缺陷（324 段實證）；
  c) 佔位符還原——曾**被推測**會干擾 EOS 斷句（AI 先前風險推測），**實測證偽**
  （5/5 一致），正是「空想 error 無效、實證優先」原則的活案例（見 §7）。
- **重排渲染**：`\u3000` → `<br/>` + 縮排。

**L3 句子 / L4 語氣單位（`…`，句子投影）**

- **主上原話 ②（2026-08-13 13:47:20，msg_ff9a92a19，`…` 無效舉證裁示）**：

  > 「`「……って言われて…」 → ['「…', '…', 'って言われて…」']` 我也覺得拆的是對的。
  > 他是標點符號，也是排版，無關翻譯。排版相關的 task，加入「…」的相關 todo test」

- **裁示意義**：`…` 拆出獨立句（`'「…'`, `'…'`）是**正確行為**——`…` 是標點符號、
  也是排版（語氣單位），不是雜訊、不是錯誤。EOS 依句末標點（含 `…`）切句 = L3；
  `…` 獨立成句 = L4 語氣單位。
- **實證**：譯文 18,795 段 `…` = 1,245（6.6%，語氣語義），譯文保留為 `……`；
  upstream `_SENT_SPLIT`（segmenter.py:25）早已把 `…` 當句界標點。
- **source/target 分欄（語言認知學 review 2026-08-13 修正，防混淆）**：
  - **source / `sentences` 側**：保留**原始 U+2026 序列**（逐字元保真契約不變，
    `"".join(sentences) == source` 含原樣 `…`）；
  - **譯文 target 側**：由 postprocess（`punct.py:75-78`，僅 target，zh/zh-* 開關
    orchestrator.py:1307）正規化為 `……`；
  - **重排輸出**：取哪一側必須明示——若渲染源文側保留 U+2026 原樣，若渲染譯文側
    輸出 `……`。不得混寫「保留 `……`」而預設兩側皆然。
- **重排渲染**：L4 語氣單位輸出為中文省略號 `……`（不轉半形 `...`；見上分欄）。

**L5 標注（tok/pos/ner，HanLP）**

- 主上引入 nlp/tok/ner 的動機 = 全書重排（A4 原話）；tok/pos/ner 在重排時作為
  **語義輔助**（專名/語氣詞的結構判讀）。
- **範圍收斂（主上原話，msg_ff3fe0511）**：「Forget it, only i need is maybe
  mtl eos tok pos ner」——NLP 標注範圍只收斂到 5 種，重排 L5 只消費這 5 種。
- **L5 投影格式（主上原話，msg_ff68464bc，BMESO）**：「I want NER's dict_tags with
  BMESO標注集……dict_tags is N-gram to target NER. better 2 prefix + target NER
  or target NER + 2 suffix」——value = BMESO（Begin/Middle/End/Single/Outside），
  key = N-gram tuple（帶前後文避免同詞異義全書誤覆寫）。

---

## 3. 不變契約（跨層，任何處理不得違背）

1. **排版線索（L0-L4）是非語義內容**——不進翻譯語義判定（`\u3000`/`…`/空行不影響
   譯文用詞）。
2. **但必須保留為重排資產**——**零丟失**。持有層（語言認知學 review 2026-08-13
   修正收窄；**2026-08-17 三態分流後**：`sentences` 是**句子投影**——EOS 模型模式
   可選（載入/預測失敗缺省）、regex 模式（`no` 全語言 / `auto` 僅 ja）**非空段
   必產**（join == source 天然成立））：
   - **source**（upstream 零處理，天然保留）＝**所有 L0-L4 的第一持有層**；
   - **`sentences` 投影**（EOS 模型 C' 保護 / regex 不吞空白，join 逐字元成立）＝
     **存在時**作 L2-L4 的逐字元投影（L2 `\u3000`、L3 句界、L4 `…`）；EOS 模型
     載入/預測失敗則缺省；regex 模式非空段必產（空段缺省同契約）；
   - **L1 空行**：依 ingest 能力而定——純文字 ingest 濾空白段（text_reader.py:43），
     空段保留僅在特定 ingest 明確保留空 Segment 時成立（§2.1 gap）。
3. **source 是排版線索的第一持有層，動它 = `source_digest` 變 → 全書重譯**。重排
   不得改 source；重排只是「從 source/sentences 讀線索 → 投射成排版產出」。
4. **投影層寫入守則**：`"".join(sentences) == source` **逐字元成立**才寫入（保真
   守則）；不成立 → 不寫該段（保真守則拒絕寫入，見 §5.1）。
5. **sidecar 只讀 raw baseline**：寫入者僅 HanLP runner；任何修正走 corrections.json，
   不得寫 sidecar；相容 raw 投影欄位（如 `sentences`）可新增但**永不 bump 版本**。

---

## 4. 消費端契約（重排願景下的後續消費端）

### 4.1 assemble / 重排渲染器（新的 projection stage）

- **既有機制（實證）**：`writer.py:480-487` `_append_text_with_breaks` 只把
  **`\n`** 渲染為 XHTML `<br>`（源於 08-09-polish-standalone）——**它不辨識
  `\u3000`**。若直接餵含 `\u3000` 的 text，輸出原樣 U+3000。
- **L2 落地（語言認知學 review 2026-08-13 修正）**：重用 `<br>` emitter（不需
  新引擎），但**重排 projection 必須先以專用規則把 L2 `\u3000` 映射為換行/`<br>`**
  （例如 `\u3000` → `\n` 前導或直接插 `<br/>`）——不是現有 writer 自動支援。
- **定位（對照 08-09-polish-standalone/design.md:9）**：report/assemble = projection
  stage（把某個版本投射成產出）。**zh-TW 重排渲染器是新的 projection stage**：
  source/sentences → 排版產出（`<p>`/`<br/>`/縮排/章節結構）。它只讀、不寫回、
  不改 source。
- **回填契約（R13）**：Segment 欄位 `index/source/kind/anchor/resource_href` 語義
  （spec 原零記載）——重排/回填消費端依 `anchor`/`resource_href` 定位，不依數組位置。
- **空段保留（R8）**：空段 = L0/L1 空行邊界載體。sidecar 空段也產條目（不佔
  text_index，同構硬約束）；渲染器必須保留空段 = 空行/段落邊界，不能跳過。
  **限制（語言認知學 review 2026-08-13 修正）**：純文字 ingest 不產空 Segment
  （`text_reader.py:43` 濾空白塊）——空段保留僅在**特定 ingest 明確保留空
  Segment** 時成立；text reader 的空行邊界保留策略是未解 gap（見 §2.1 L1）。

### 4.2 postprocess（中文全角標點規範化）

- **互動守則（R12）**：`punct.py` 標點規範化**不得破壞 `"".join(sentences) == source`
  逐字元等價**（L2/L3 線索保留）。全形標點規範化必須在「排版線索已投影完成」之後
  或對譯文側進行，不得逆向吞掉源文排版線索。

### 4.3 ingest / segmenter

- `_SENT_SPLIT`（segmenter.py:25）早已把 `…` 當句界標點——L3/L4 的 upstream 同款，
  不需改。
- upstream 對 `\u3000`/`…` 全域 0 特殊處理（零匹配）——**零特殊處理是設計意圖**
  （line-level `.strip()` 內建 + 翻譯自然處理），不要「順手」加處理。

---

## 5. Validation & Error Matrix

| 條件 | 行為 | 出處 |
|---|---|---|
| `"".join(sentences) != source`（投影不保真） | **不寫入**該段 sentences（保真守則） | T04 implement.md:37 |
| 含 `\u3000` 段未用 C' 保護 | `\u3000` 被吞 → join-fail → 不寫入（324 段實證缺陷） | eos-real-corpus-evidence.md |
| EOS 模型停用 / 模型不可用 / 載入失敗（EOS 模型模式） | `sentences` **缺省**（行為與未引入 EOS 相同，零破壞） | flow-diagrams.md:251 |
| regex 模式（`no` / `auto`+ja） | **非空段必產** sentences（join == source 天然成立；D4：有效 sidecar 缺 sentences → 重標補，analyzer_id 不變不重譯） | 2026-08-17 三態分流 |
| EOS 開/關/換模型 | `analyzer_id` 複合身分變（`"<mtl>|eos:<eos_model>"`）→ 舊 sidecar 判無效重跑 | flow-diagrams.md:250,325 |
| 源文改邊界 / 章節重排 | `source_digest` 變 → NLP sidecar + corrections 全數判無效重跑 | flow-diagrams.md:249 |
| 空段 | sidecar 產空條目（tok/pos/ner 空、sentences 缺省）、不佔 text_index；**不能跳過** | flow-diagrams.md:261 |
| 未知 model 覆寫 | `ValueError`（含可用清單），不靜默 fallback | flow-diagrams.md:294 |

## 6. Good / Base / Bad Cases

- **Good**：`\u3000` 段 EOS 後 `sentences` 保留句首 `\u3000`，join 逐字元 == source，
  重排器把該 `\u3000` 渲染為 `<br/>`+縮排 → 小段結構完整還原。
- **Base**：無 `\u3000`、無 `…` 的普通段 → 與未引入 NLP 完全一致（byte 相同退化）。
- **Bad**：EOS 吞 `\u3000` → join != source → 保真守則拒絕寫入 → 該段**排版線索在
  投影層丟失**（324 段缺陷）→ 重排器無從渲染小段分隔。

## 7. Wrong vs Correct（實作對照）

#### Wrong
```python
# _sentence_projection：直接 strip / 不保護 \u3000
sentence = sent.strip()          # \u3000 在句首被吞
"".join(sentences) != source     # 保真守則拒絕寫入 → 線索丟失
```

#### Correct
```python
# _sentence_projection（C' 保護，runner.py 已落地）
src = source.replace("\u3000", "\x01")          # predict 前佔位
sentences = eos_model.predict(src)
sentences = [s.replace("\x01", "\u3000") for s in sentences]  # predict 後還原
assert "".join(sentences) == source              # 逐字元成立才寫入
```

## 8. Tests Required

- `test_run_document_preserves_u3000_layout_hint` — 含 `\u3000` 段寫入且保留（324 段
  恢復，join 逐字元成立）。
- `test_run_document_ellipsis_is_valid_sentence_unit` — `…` 獨立句 = 正確輸出。
- 既有保真 / fallback 測試不破（EOS 停用路徑缺省）。
- （重排消費端契約落地後）渲染器 smoke：`\u3000`→`<br/>`、空段保留、join 不破。

## 9. 決策軌跡（主上原話出處索引，高熵上下文）

| # | 原話首句 | 出處（session / msg） | 回答的設計問題 |
|---|---|---|---|
| ★1 | 「很好，但是 `\u3000` 是排版，無關翻譯……」 | ses_0066f7dc… / msg_ff9a60a04 | `\u3000` 是否為缺陷證據 |
| ★2 | 「`「……って言われて…」→[…]` 我也覺得拆的是對的……」 | 同上 / msg_ff9a92a19 | `…` 獨立句是否錯誤 |
| ★3 | 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版……」 | 同上 / msg_ff9bcf13a | **重排願景誕生句** |
| ★4 | 「OK, rename typography task as final result 的 zh_TW 要全文重排版(可選)……」 | 同上 / msg_ff9c0458e | task 重定向 + 契約落點 |
| ★5 | 「空想的 error 沒資格參與決策……」 | 同上 / msg_ff99ee038 | 實證優先方法論 |
| ★6 | 「to use 第一性原則、對抗性審查……high entropy context」 | 同上 / msg_ff9c49f72 | high-entropy 寫作 |
| ★7 | 「HanLP 跑一次很貴……LLM 跑才貴。為什麼我要引入 nlp，就是他很快，還比較好。fuck you」 | HANDOFF_0812_1738 | raw 非資產（sidecar 可重跑） |
| ★8 | 「nlp，就是很快……60 分而已。LLM REVIEW 修過才 80 分，我還能續修才重要，才 100 分」 | HANDOFF_0812_1738 | 價值排序（NLP<LLM<主上續修） |
| ★9 | 「Forget it, only i need is maybe mtl eos tok pos ner」 | ses_00e438db0 / msg_ff3fe0511 | NLP 標注範圍收斂 |
| ★10 | 「I want NER's dict_tags with BMESO標注集……2 prefix + target NER」 | HANDOFF_0812_2351 | L5 標注格式 |

**方法論註記（★5 的活案例）**：C 方案（佔位還原）曾被 AI 推測「可能干擾 EOS 斷句」，
**實測證偽（5/5 一致）**——主上「空想的 error 沒資格參與決策」原則再次正確。所有
「會壞」的聲稱必須先拿出實測案例（minimal probe / 真實語料 file:line），缺出處的
錯誤論述不參與決策。

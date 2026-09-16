# Brainstorm Review — ruby-prepare-understand v1 方案對抗性審查

> 審查對象：本 task v1 規劃文檔（prd/design/implement/ruby-recon），**不是** git branch code review。
> 審查日期：2026-09-13。
> 審查方法：`code-review` 技能兩軸（Standards / Spec），對 v1 方案做對抗性審查。
> 結論：Standards 5 項（1 Critical + 2 High + 2 Medium），Spec 4 項（1 Critical + 2 High + 1 Medium）。
> 這些是 v1 規劃方案的 finding，**不是已發生的產品缺陷**。

---

## Standards 軸（規範 / 代碼品質）

### S1 — partial→完整 reading 拼接假設（Critical）

- **Finding**：v1 design Decision 2 假設 `_backfill_reading` 可從 `source[b_start:b_end]` 收集所有 marker 串接為完整 reading。
- **兩個不同樣本，分開論證（不混淆因果）**：
  - **構造 partial 樣本**：`梅〘うめ〙屋敷櫻子〘こ〙` 中 `屋敷櫻` 無 marker，marker 串接只得 `うめこ`（缺中間字 `屋敷櫻` 的讀音）——這是**構造字串**的 partial 標音。
  - **真實全注音 vs DB 不完整**：ch11 的完整 ruby 串可讀為 `うめやしきさくらこ`，但 DB 中 `梅屋敷櫻子` 的 reading 為 `うめやしき`（`ruby-revalidation.md` §5 唯讀 DB）——這是**真實語料**與 DB 既有值的差異。
  - 兩者是**不同樣本**：不可把「構造 partial 串接結果 ≠ DB 值」當錯誤判準。
- **證據**：`ruby-revalidation.md` §2（probe `partial`）；`ruby-revalidation.md` §5（DB 唯讀 `梅屋敷櫻子|うめやしき`）。
- **影響**：v1 的「多 base 詞 reading 拼接」路徑會產出**部分**讀音，非完整讀音；不能聲稱「全讀音」。
- **處置**：P0 驗證 gate 必須構造 `梅〘うめ〙屋敷櫻子〘こ〙` 樣本，明確斷言 marker 串接只得到部分讀音，不補全。

### S2 — 兩 seed caller 全書非章級（High）

- **Finding**：v1 design 稱「兩處呼叫點皆握有章 source，就地傳入」。實證（ruby-revalidation §3）：`preparation.py:220-224` 傳的是**全書 sample**（非章級 source），`understanding.py:213-230` 傳的是**全書 final analysis**（非章級）。兩處都不握有「每一 evidence 條目的章 source」。
- **證據**：`ruby-revalidation.md` §3（`[KNOWN · HIGH] seed 僅有兩個 caller：prepare 的全書 sample、understand 的全書 final analysis`）。
- **影響**：v1 的 `source_text=chapter source` 傳參路徑在現有呼叫點不成立；reading 回填的 evidence scope 需重新定義。
- **處置**：P1 需重新設計 reading 回填的 source 來源與 occurrence 綁定方式。

### S3 — bool 欄位被 `_clean_field` 清空（High）

- **Finding**：v1 design 稱「boolean 視為字串清洗，空→""」，假設 bool 可穿透 normalize/merge/vote。實證（ruby-revalidation §3 + probe `clean_bool`）：`_clean_field(True)` 和 `_clean_field(False)` 都回 `""`（bool 被排除於 int/float 分支，且非 str/dict/list）。
- **證據**：`ruby-revalidation.md` §3（`[KNOWN · HIGH] _clean_field(True) 和 _clean_field(False) 都回 ""`）；probe 輸出 `clean_bool '' ''`。
- **影響**：v1 的 `ruby_sense_divergence` 若用 bool 型別，經 normalize 後被清空。
- **處置**：`ruby_sense_divergence` 的持久型別與 occurrence→analysis projection **待 P0/P2 研究後定案**；`_clean_field(bool)` 清空僅反證 v1 原設計，**不能推導唯一正解是 string bool**；不在此指定型別，不加 `GlossaryTerm` 新欄位 / DB 欄位。

### S4 — bearing 不可逆 / first-find 局限（Medium）

- **Finding**：v1 假設「marker 恆緊隨 base，base = marker 前連續非標記 run」。實證（ruby-revalidation §2 probe `dom_collision` + `first_find`）：
  - 兩個不同 ruby base DOM（`A<ruby>梅<rt>うめ</rt></ruby>` vs `<ruby>A梅<rt>うめ</rt></ruby>`）都輸出 `A梅〘うめ〙`，**base 起點不可逆**。
  - `strip_ruby_markers(...).find("梅")` 只回首例（`first_find`），第二 occurrence 的 `ばい` 未被選到。
- **證據**：`ruby-revalidation.md` §2（probe 輸出 `dom_collision A梅〘うめ〙 A梅〘うめ〙 True`；`first_find 梅〘うめ〙と梅〘ばい〙 0 (0, 5) 梅〘うめ〙`）。
- **影響**：v1 的 base 配對與 occurrence 身分不可靠；需 DOM walk 當下保存 base 起點（metadata）。
- **處置**：P0 驗證 gate 必須構造 DOM collision 樣本，證明 metadata 可區分不同 base 起點。

### S5 — pytest 錯指產品路徑（Medium）

- **Finding**：v1 implement 驗證指令 `uv run pytest trans_novel/ingest trans_novel/agents trans_novel/glossary -q` 不是現存 pytest test path。實證（ruby-revalidation §6）：`pyproject.toml:56-57` 設定 pytest root 為 `tests`；正確路徑為 `tests/test_ingest.py tests/test_glossary_agents.py tests/test_glossary.py tests/test_canonical_vote.py`。
- **證據**：`ruby-revalidation.md` §6（`pyproject.toml:56-57`；實跑 `uv run pytest tests/test_ingest.py ... -q` → `234 passed, 6 subtests passed`）。
- **影響**：v1 的驗證指令會因路徑錯誤而找不到測試。
- **處置**：implement.md 驗證指令改用 `tests/` 前綴路徑。

---

## Spec 軸（需求 / 設計）

### P1 — derived 無 DOM pairing 不達「可檢視」（Critical）

- **Finding**：v1 的 `extract_ruby_map(source)` 是 derived-on-demand 純函式，從 `source` 字串解析。但實證表明 bearing 字串**不含 base 起點**（DOM collision），derived 路徑無法可靠還原 base 邊界。PRD 要求「DOM 配對可檢視」，derived 路徑不達此需求。
- **證據**：`ruby-revalidation.md` §2（`dom_collision` probe）；`ruby-revalidation.md` §3（`_segment_content` 的 `raw_length` 握有 base 起點但未寫入 metadata）。
- **處置**：需改為在 DOM walk 當下保存 ruby occurrence metadata（`meta.epub_ruby`），而非事後從 source 字串 derive。

### P2 — seed + partial 不達正確 reading（High）

- **Finding**：v1 的 reading 回填假設 marker 串接 = 完整讀音。
- **兩個不同樣本，分開論證（不混淆因果）**：
  - **構造 partial 樣本**：`梅〘うめ〙屋敷櫻子〘こ〙` 串接只得 `うめこ`（部分標音，缺中間字讀音）。
  - **真實全注音 vs DB 不完整**：ch11 完整 ruby 串可讀為 `うめやしきさくらこ`，DB 中 `梅屋敷櫻子` 的 reading 為 `うめやしき`（`ruby-revalidation.md` §5）。
  - 兩者不同樣本：不可把「構造 partial 串接 ≠ DB 值」當錯誤判準。
- **證據**：`ruby-revalidation.md` §2（`partial` probe）；`ruby-revalidation.md` §5（DB 唯讀 `梅屋敷櫻子|うめやしき`）。
- **影響**：seed 回填若用 marker 串接，會寫入**部分**讀音。
- **處置**：P1 需明確定義「部分標音」的處理策略：是補全、留空、還是標記為 partial。

### P3 — bool / note 前綴不達具名 flag（High）

- **Finding**：v1 用 `ruby_sense_divergence` bool 欄位 + glossary note 前綴 `〔表記義≠讀音義〕` 來承載歧義標記。實證表明 bool 被 `_clean_field` 清空（S3），note 前綴是描述性欄位（無長度上限），但**不是具名可檢索欄位**。PRD 要求「具名可檢索語義欄位」，note 前綴不達此需求。
- **證據**：`ruby-revalidation.md` §3（`_clean_field(True)` → `""`）；`ruby-revalidation.md` §4（`GlossaryTerm` 無 `ruby_sense_divergence` 欄位）。
- **處置**：P3 在 **evidence schema** 中加具名 `ruby_sense_divergence` 欄位（不用 note 前綴冒充 machine 欄位）；**不加 `GlossaryTerm` 新欄位 / DB 欄位**；型別與 occurrence→analysis projection **待 P0/P2 研究後定案**（不指定 string bool）。

### P4 — 無可重現 semantic 評估的真書手測驗收（Medium）

- **Finding**：v1 的語義效果（表記義 vs 讀音義歧義識別）無 LLM 實證。
- **忠實於 v1 歷史**：v1 只有**籠統的「真書手測」**，缺固定語料、輸出記錄與判定方式。`友/てき`（分歧例）vs `友/とも`（普通對照）的構造對照是**本次審查才提出**的，**非 v1 內容**——不可把本次審查提出的對照歸給 v1。
- **證據**：`ruby-revalidation.md` §5（真實 state 樣本只證明 bearing/readings 存在與個別不完整值，不支持模型效果量化）；`ruby-revalidation.md` §E（構造對照非真書語料）。
- **處置**：P4 需設計固定樣本 + 可觀測原始輸出 + 人工判定的語義評估方案；付費 LLM 預算獨立批准；fake 只驗管道，不等於語義通過。

---

## Oracle 自身被反駁處（歷史誠實記錄）

1. **初以 `友/とも` 為分歧正例**：oracle 初認 `友/とも`（普通對照）可作語義分歧正例；後被修正——`友/とも` 是普通讀音，非語義背叛；`友/てき` 才是分歧例。
2. **初認逐段 rebase 必要**：oracle 初認 ruby occurrence 需逐 segment rebase；後被**既有 group 走法**修正——`AnnotationService.annotation_contexts_for_segments`（`pipeline/annotations.py:61-105`）只作 **group 模式證據**（head 段保 metadata、cont 段重組），**並非 ruby 的直接 consumer**（該服務處理 `epub_annotations`/`noteref`，不處理 `epub_ruby`）；`align_segment_annotation`（`:175-219`）是已譯完的注釋對齊，非 ruby prepare/render 路徑。
3. **Refiner 確認過度概括**：oracle 最初**過度概括** `Refiner` 有內建確認（非聲稱具體 `apply` 實現了 confirm）；實證（`glossary/refiner.py:79-102`）表明 `Refiner.apply` 自身無確認，確認在 CLI 層（`glossary refine --yes` 跳過確認；`glossary-refine` 預設 dry-run，`--apply` 才寫入）。

---

## 總結（兩軸分開列，不合併根因 / 跨軸總排名）

| 軸 | Critical | High | Medium | 總計 |
|---|:---:|:---:|:---:|:---:|
| Standards | 1 (S1) | 2 (S2, S3) | 2 (S4, S5) | 5 |
| Spec | 1 (P1) | 2 (P2, P3) | 1 (P4) | 4 |

- **Standards 最高 Critical**：S1（partial→完整 reading 拼接假設）。
- **Spec 最高 Critical**：P1（derived 無 DOM pairing 不達「可檢視」）。
- 兩者**分開列**，不聲稱同一根因或做跨軸總排名。

**處置方向**：P0 驗證 gate 優先構造 DOM collision + partial + multi-rt + first-find 樣本，證明 metadata 可區分 base 起點與 occurrence 身分；通過後才凍結 shape 並進入實作。

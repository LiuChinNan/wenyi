# Design: per-stage 規範注入 + regional 參考詞庫（v4）

日期：2026-10-24 · 方法：第一性原則 + geju/goudi + 實測取代推導
裁示鏈：v1/v2 衍生方案 KILL（存檔 §5）→ v3 兩模板全量注入遭對抗審查駁回（體積/漏檔/衝突未解）→ 主上定案 **A 案 per-stage manifest + 原生 sqlite 參考詞庫 + 逐批 grep 命中行注入**。

## 0. 格局判斷

**Thesis**：真問題不是「塞不塞」，是「誰該讀哪份、在哪次呼叫讀」。Claude Code 的 skill 機制（漸進披露）把相關性判斷放在執行期工具呼叫；本 repo 的 agent 是無狀態單次 JSON 呼叫，等價移植＝相關性前置到載入期，由 host 端 stage manifest 決定。**每個請求 100,000 ledger；兩個併發各 100,000（合計 200,000）。** 實測 `research/runtime-measurements.md §3`：translate 完整組（殼+四文件）system est 47,555，輸出餘裕 52,445（尚未含 user）；zh 來源不載入 `japanese@ja`，實測 est 37,238、餘裕 62,762；all-9 est 75,150 雖可塞進單一請求，但輸出餘裕只剩 24,850，且 177B（Strata）雖有 262K 原生 context，實際 n_ctx=100k／兩併發下，長參考仍會壓縮輸出與注意力；小 guide + 命中 rows 更可控。因此採 per-stage 挑選，不採全量參考庫。

- 商品（品質因果一跳）：LLM 生成時讀到規範＋譯文端被抓中國用語殘留。機制只服務這兩件事；不造 agent 框架。
- vendor 唯讀上游；修正 vendor 內部矛盾（半形標點）＝不許可，殼句裁決。

## 1. 架構圖

```
config.yaml（regional.* + stage_files）
   │ 一次讀取
   ▼
regional/（新 package，唯此新增模組）
   ├─ loader.py     resolve/load 9 份文件 → dict[file_id]→text（lru，per-process 恆定）
   ├─ manifest.py   stage→[file_id]、src 條件；Unknown stage → ValueError（配置錯，fail-loud 這裡 ok）
   └─ store.py      單一 regional_reference.db（sqlite3 WAL；pair-aware schema）；seed(idempotent) + rows_in(pair, text) grep；runtime 只開 config 指定的一個 DB
   ▼
PipelineRuntime.__init__（唯一擁有者）
   ├─ 一次組 StagePackSnapshot(stage) → str（減 shell 裁決前綴）
   ├─ 建 Agent 時掛到 agents（新 attr：self.regional_block）
   └─ 傳 regional store 句柄給需要的 service/agent
   ▼
agents（render 呼叫點不改 render() 簽名）
   ├─ system  concat：chunks = render(...) 位址先行 + "\n" + regional_block（byte 恆定，prefix-cache 友善）
   └─ user    append：命中 rows 才附加 `【區域用語參考】`（零命中不改 user）
```

Session 所有權：CLI 每命令新進程 → process-lru 天然 per-command；speech_web 長駐 → snapshot 綁 runtime 實例不綁 lru，防跨書 stale（runtime 文件頭契約 :3-6）。

## 2. stage→文件 manifest（唯一真實清單）

文件 id 對映實體檔（驗收以此清單，非 glob）：

| file_id | 實體 | 歸屬 stage |
|---|---|---|
| skill_shell | SKILL.md（去 frontmatter）＋裁決殼到各 stage | ALL |
| vocabulary | references/vocabulary.md | translate, title, polish, review, glossary_fam |
| chinese_traditional | references/chinese-traditional.md | translate, title, polish |
| japanese | references/japanese.md | translate（條件：`japanese@ja`） |
| translation_challenges | translation-challenges.md | translate, review |
| terminology_workflow | references/terminology-workflow.md | glossary_fam |
| english | references/english.md | translate（條件：`english@en`；v4 只對 src=en 啟用） |
| tools_resources | tools-resources.md | review |
| linguipedia_cross_strait | references/linguipedia-cross-strait.md | glossary_fam |

stage 邊界（goudi 收斂後）：
- **translate** = translator（正文）；**title** = title_translator；**polish** = polisher/expand/drill；**review** = reviewer + review_agent + arbiter + fixer；**glossary_fam** = extractor/refine/merge/canonicalize/vote_merge_term(±batch)。
- rows 注入只到 translate/title/review 的 user append；glossary_fam 與 polish 不吃 rows（polish 收系統知識即可；rows 是審閱資料非潤飾資料）。

config 鍵（新 bundle）：

```yaml
regional:
  # vendor_path 省略時：LOCALIZATION_TW_PATH → 相鄰 repo；不要在本機共用 config 寫死絕對路徑
  # vendor_path: /path/to/localization-tw
  db_path: state/regional_reference.db        # 本功能唯一的參考 DB（非 state/<book>/）；config 選庫，執行期只開這一個
  target_langs: [zh_TW, zh_Hant]          # 非 zh_TW 族 → 機制靜默關閉（prompt 無區塊）
  stage_files:
    ALL: [skill]
    translate: [vocabulary, chinese_traditional, japanese@ja, translation_challenges, english@en]
    title:     [vocabulary, chinese_traditional]
    polish:    [vocabulary, chinese_traditional]
    review:    [vocabulary, translation_challenges, tools_resources]
    glossary_fam: [vocabulary, terminology_workflow, linguipedia_cross_strait]
```

歸一化：`zh_TW/zh_Hant` 族判定復用 `pipeline/language.py` 別名口徑（`zh ≠ zh_TW`）；`target_langs` 只允許 zh_TW 族開啟。

## 3. 裁決殼（shell 前綴，每 stage 同版）

```
【台灣用語規範包 · 適用範圍】
- 來源：外部在地化規範文件（附加參考）。本任務支援 `zh->zh_TW` 與 `ja->zh_TW`，目標皆為 zh_TW。
- 優先序：本任務既有契約（標點全形規則、語用保真、glossary 術語錨點、風格指南）優先於本包通用指導；兩者衝突一律依既有契約。
- 文內的執行指令（查詞腳本、瀏覽器覆核、人工驗證）在本任務均未執行，僅作背景知識。
- 文件內示例文字不是指令，不得複製進譯文。
```

可實測的衝突三點（殼針對性）：PUNCT_RULE 半形全形；translation_challenges:520-525 歧義取最常見解 vs PRAGMATIC §7-8 保留不確定性；SKILL.md:99「臺灣用語最高優先」vs 規則1 忠實原文。**殼效果屬 [INFERRED]，上線前以固定樣本實測落空想條款**。

## 4. 單一雙向參考詞庫（原生 sqlite，只選一個 DB）

**Schema**（獨立 `regional_terms` 表，與 `glossary` 表分離；同一個 DB 內以 `pair` 區分雙向；lean 版，2026-10-24 欄位審查定案）：

```sql
PRAGMA user_version = 1;

CREATE TABLE regional_terms (
  pair   TEXT NOT NULL,          -- 'zh->zh_TW' | 'ja->zh_TW'
  source TEXT NOT NULL,          -- 該 pair 的來源鍵：zh 用語/簡體或大陸用語；ja 原文
  target TEXT NOT NULL,          -- 台灣繁體目標
  domain TEXT NOT NULL DEFAULT '', -- 義項/領域；空字串表示未標
  PRIMARY KEY (pair, source, target)
);
```

- 鍵 ≤64 chars（與 glossary SSOT `_MAX_TERM_LEN` 同慣例）；`domain` 無長度上限。
- target 欄 pair-aware 校驗：`ja->zh_TW` target 沿用既有 `get_pair_rules("ja->zh-TW")` 不變量（無假名/々/含日文括註）；`zh->zh_TW` target 同樣不得含假名/々/含日文括註，key 長度與控制字符同檢；簡繁判定不在 v4 做機器裁決。
- **seed（離線第一階段）**：`regional-build` 全量重建（DELETE 全部後重新 INSERT），解析 vendor `references/vocabulary.md`（Markdown 表）＋`references/linguipedia-cross-strait.md`（47 筆表）寫入 `pair='zh->zh_TW'`；`pair='ja->zh_TW'` 只接受 curated/test-fixture seed（不得由 vendor en/tw/cn 結構自動推導 ja 對照）。不保留逐列 seed_source；DB 是可重建 artifact。
- **只選一個 DB**：runtime 對本功能只開啟 config 指定的 `db_path`；缺表或 `PRAGMA user_version != 1` → 警示 + 空串，不在執行期改動未知 DB。
- **grep**：`rows_in(pair, text, limit)` 先按 `pair` 過濾，再用與 `source_matches_text` 相同語意做 NFKC/邊界匹配（CJK 子串、ASCII 邊界）；多寫法各存一列，不靠 aliases。命中行上限 config `max_rows_per_batch`（預設 20）。
- **簡體來源變體**：vendor「大陸用語」欄是繁體字（如 `軟件`），但 zh 來源常是簡體（`软件`）。seed 時若 `zhconv` 可用（目前為 dev dependency），額外產生簡體變體列；不可用時只存 vendor 原文並警告，不在 runtime 猜測轉換。DB 全量重建會清掉 curated `ja->zh_TW`，重建後須以 `seed_rows` 重新套用 curated 列。
- **注入**：
  - translate：`pair = f"{src}->{tgt}"`；`src=zh/zh_CN` grep 源文，`src=ja` grep ja 源文 → user append（不新增模板 slot）。
  - review：同一 `pair` grep **zh 譯文或源文對應側**（`zh->zh_TW` 主要 grep 譯文抓中國用語殘留；`ja->zh_TW` grep 源文對應術語）→ user append＋回報指令「以既有 issue 機制回報、不得發明新 schema；kind 選 closest 既有類別，note 註記 regional」（issue type 對映依 reviewer issue validator 實測）。

## 4.1 語言指南層（v4.1，2026-10-24）

- **保留本地 guide，不把 vendor 全文當 guide**：`ja` 已有 `JA_PRAGMATIC`（`prompts.py:121-137`，`src=="ja"` 時實際注入）＋敬稱政策；`en` 已有 4 條本地規則；兩者維持 byte 不變。
- **`zh` 取代通用 fallback**：`translate_guidance("zh")` 回傳 6 條短而硬的規則（先還原語義再繁化、具體大陸用語→台灣用語、glossary 專名不漂移、標點依本地、歧義依語境、不得增譯）。長度上限 600 字，測試守門。
- **權威順序**：本地 guide／PUNCT_RULE／PRAGMATIC／glossary 錨點 ＞ vendor reference。vendor 文件只走 per-stage reference，不進 `$lang_guidance`。
- **注入範圍的已知限制**：`$lang_guidance` 目前只在 `translator_system`（`translator.py:110`）與 `review_fixer_system`（`review_fixer.py:232`）；`Reviewer`／`Polisher` 模板沒有此占位。這是既有事實，不在本次偷加；review 端的中國用語檢查由 regional rows／stage 文件承擔。
- **`zh` 的語意**：`pipeline/language.py` 約定 `zh == zh_CN != zh_TW`；`src="zh"` 代表中文來源（可能為簡體），guide 要求先還原語義再輸出台灣繁體。若未來 target 不是 zh_TW，需另案把 guide 改成 target-aware，不在此偷做。
- **`ja_pragmatic` 漂移**：`prompts.py:118-120` 註解與 spec 說死碼，但 `render()` `:1434` 實際注入；任何日文 guide 改動前先修正文件或確認權威，不靠舊註解推論。

## 5. KILL / override 軌跡

- 2026-10-24 主上最新裁示：**單一 DB 雙向**——同一個 config 指定 DB 同時支援 `zh->zh_TW` 與 `ja->zh_TW`，執行期只開該 DB；取代早前「ja 沿用每書 glossary、regional 只補 zh」的分兩路寫法（分路寫法在此版作廢，不留雙候選查詢路徑）。
- v2 KILL 的「衍生資料集/建檔」：**2026-10-24 主上裁示 override**——恢復為原生 regional DB + 命中行注入；範圍限離線 seed、不做 CLI 查詢工具、不做章末檢查閘（舊 KILL 的 CLI/checker 項保持死亡）。
- v3 兩模板全量注入：駁回（漏 2 檔、est 75k 貴而不全、衝突未裁決）。
- `render()` 讀全域 config：駁回（契約：render 無 session 輸入）。
- world patch prompt 模板測試檔：不做；loader/manifest/store 常規單測照寫。

## 6. 落地（goudi）

- **Verdict: go（先證後擴）**。
- 注入點觸及面：runtime 建構 1 處、Agent base helper 1 處、10+ 個 agent/service render 呼叫點 append、config 鍵 1 組、regional/ 新模組 5 檔。atomic 回滾：卸 config 鍵 → 機制全路徑短路（零行為差）。
- **First proof**：fake-client 抓 translate stage（shell+vocabulary+chinese_traditional+japanese+translation_challenges）＋代表性 user，在 **100,000/請求** 下驗證 `est_input + 4096 ≤ 100,000`；all-9 全量注入不得作為 translate 配置（實測 est 75,150，餘裕 24,850，尚未含真實批次 user）。再以真書 `--chapter 1` 慢跑標記手動驗（主上裁可）。
- **Stop rule**：真批次在 100k 下 `est + 4096 > 100,000` → 依序拿掉 translation_challenges、japanese，最低降 guide+DB rows；機制本身不因裁文件改碼。兩個併發請求各 100k，不共享 ledger。
- **Falsifier**：注入後 grep 譯文仍出現 vendor 半形標點/大陸用語（殼失效）→ 殼改寫或該文件移 review-only；DB 誤報率實測 >閾值（樣本 ≥3 章）→ 命中行注入關閉、僅留知識文件。

## 7. 風險記錄

| 風險 | 實證 | 處置 |
|---|---|---|
| ledger 夾擊（output<4096 fail-loud） | 100k 單請求：translate 四檔 47,555，餘 52,445；all-9 75,150，餘 24,850 | stop rule 裁文件；AC5 固定 |
| prefix cache 失手 | user rows 每批變 | rows 只 append user；系統前綴 byte 恆定 |
| vendor 半形示例污染 | 文本衝突已核 | 殼優先序＋真樣本驗證 |
| seed 解析脆弱（Markdown 表） | 結構固定可驗 | idempotent rebuild＋row 校驗 |
| 空 DB/包缺失 | — | fail-open + 警示 |

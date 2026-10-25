# 整合 localization-tw 到 trans_novel：per-stage 規範注入 + 單一雙向參考詞庫（v4 草案）

## Source

- `/Users/cnliu/project_cn/github.ai.translate.localization-tw/` — 正體中文（臺灣）在地化 skill（HEAD `95a0c507`，唯讀上游）。
  - 規範文件 9 份：`SKILL.md` + `references/*.md`（6）+ 根目錄 `translation-challenges.md`、`tools-resources.md`（`SKILL.md:157-168` 明列，合計 99,394 chars）。
  - 詞源資料：`references/vocabulary.md` 速查表、`references/linguipedia-cross-strait.md` 兩岸對照 47 筆、MOE/Microsoft 詞庫（完整建檔需 openpyxl+網路，本機 cache 未建）。
- 量測證據：`research/runtime-measurements.md`、`research/vendor-prompt-review.md`。

## Goal（v4，依 2026-10-24 主上裁示：A 案 + 單一 DB 雙向）

1. **Per-stage 規範注入（A 案，opt-in）**：config 定義 stage→文件 manifest；PipelineRuntime 載入一次快照。**預設 `stage_files={}`，不注入 vendor 文件**；只有短 guide、本地契約與命中 DB rows 進 prompt。需要 vendor 文件時才顯式 opt-in；`translation_challenges`／`tools_resources` 為 reference-only，`review` 不建議載 vendor。
2. **單一 SQLite 參考詞庫，雙向支援**：同一個可配置 SQLite DB 同時支援 `zh->zh_TW` 與 `ja->zh_TW`；本功能的參考查詢只開啟 config 指定的那一個 DB，不同時掛多個候選 DB。**逐批只注入 grep 命中的 DB rows**，非全表。
3. **衝突裁決殼**：所有注入塊開頭宣告本地契約（PUNCT_RULE／語用保真／glossary SSOT）優先於 vendor 通用指導；vendor 執行指令（跑 scripts、瀏覽器覆核）標明「本任務未執行」。
4. **spec 記錄**：機制、config 鍵、DB schema 入 `.trellis/spec/backend/`。
5. **語言指南層（v4.2，含 pivot 假設）**：`zh`／`ja`／`en` 三個 pair 都整合高熵短 guide；`ja→zh_TW` 以 `ja→zh→zh_TW` 為工作假設，因此 ja/en guide 也包含「中文中介→台灣用語」的在地化規則。共同 target 契約由 `TARGET_ZH_TW_RULE` 注入所有 target 產出／審校／潤色模板；vendor 全文仍不得當 guide。

## Constraints

- **llm.max_tokens ledger 契約**：每個請求 100,000（輸入＋輸出總帳）；兩個併發請求各 100,000，合計 200,000。`llm.max_tokens` 是**單請求** ledger，程式不會依併發數自動除二（`llm/budget.py:3-12`；同檔註解已寫「本地 vLLM 單進程可達 200k，兩併發進程各分 100k」）。預設 `stage_files={}`：zh translate system 3,359 chars、est 2,788、餘裕 97,212；vendor 文件只在 opt-in 時增加。超限按 design stop rule 裁文件。
- **glossary SSOT 不動**：每書 `glossary.db` 的既有寫入/審核流程不變；本任務的新參考 DB 是**唯讀參考資料庫**，row 不可被當成 glossary 術語寫回。
- **單 DB 約束（本功能範圍）**：本整合的參考查詢在一次執行內只開啟一個由 config 指定的 SQLite DB；不得為 `zh`、`ja` 各建一個候選 DB，也不得把 vendor cache 納為並列查詢源。既有每書 glossary 流程由原管線擁有，不在本參考查詢的候選集合內。
- **LLM-OUTPUT-PRESERVATION**：regional 檢查只報告，不改寫丟棄譯文；處置由 review loop／人類。
- **空想錯誤條款**：衝突裁決殼的效果與 grep 命中的誤報率，需固定樣本實測紀錄，不以紙上推演定案。
- **調度約束**：一次一 agent 串行；不新增 prompt 模板單測檔（既有迴歸守衛）；loader/store 為確定性邏輯，照常寫常規單元測試。
- vendor 為唯讀上游；regional DB 內容可 seed 入 repo 打包外（DB 屬 state，不入 git；seed 來源由 vendor 路徑讀取）。

## Open Constraint（已知事實，非待決）

- vendor 結構化資料 schema 為 en/tw/cn（`scripts/terminology/common.py:84-90`），**無 ja 欄**。因此 `ja->zh_TW` 不能由 vendor 結構化詞庫直接 seed；DB schema 支援該 pair，但首批 seed 以 `zh->zh_TW` 離線文件為主，`ja->zh_TW` 只接受已核對的人工/匯出 curated rows（不得憑空推導）。此限制寫入 spec，不隱瞞。
- 新增 sqlite 用途須更新 `.trellis/spec/backend/`（database-guidelines）與 TECH-STACK 契約記錄。

## Acceptance Criteria

- [x] AC1 機制：config 可定義 stage→文件 manifest 與 vendor 包路徑；PipelineRuntime 於建構時載入一次、一次執行內 byte 恆定；**預設 stage_files 空**，有 opt-in 時 translate/title/polish/glossary 的最終 system prompt 才含指定文件；review 預設不載 vendor；同 runtime 二次渲染 byte 相同。CLI-only `Refiner`／`GlossaryMerger` 不在本 AC 的 runtime 覆蓋內（見 spec 已知缺口）。
- [x] AC2 fail-open：包/文件缺失、DB 缺失或空 → 對應塊空串 + log 警示，永不 raise。
- [x] AC3 覆蓋：注入清單以 `SKILL.md:157-168` 九份文件為載入集合；**預設 prompt 不注入任何 vendor 文件**（只 guide+rows）；opt-in 時只接受相關子集；`translation_challenges`／`tools_resources` reference-only；`review` 不注入 vendor。驗收以清單+byte 斷言核對，不以資料夾 glob。
- [x] AC4 單一雙向 DB：同一個 config 指定 DB 同時可查 `zh->zh_TW` 與 `ja->zh_TW`；本功能執行期只開啟該 DB；`rows_in(pair, text, limit)` 只回傳當前 pair 命中行；rows 只 append 到 translator/title user；review/loop/fixer 不注入 rows；未命中不改變 user byte。seed 對 vendor 繁體來源產生簡體變體（`zhconv` 可用時）；缺 `zhconv` 時警告且不偽造轉換。
- [x] AC5 預算：fake-client 在每請求 100,000 ledger 下，預設 translate 實測 `est_input=2,788`、餘裕 97,212；opt-in vendor 文件時仍須 `est_input + 4096 ≤ 100,000`；量測樣本留存 research。all-9 與 review 49k 歷史壞版不得作為驗收配置。
- [x] AC6 品質閘：`uv run pytest tests/ -m 'not slow and not integration'` 全綠；`uv run ruff check trans_novel/ tests/` 無新錯。2 個 Strata live smoke 需 `STRATA_API_KEY`／endpoint，列 blocked，不冒充全綠。
- [x] AC7 spec：`.trellis/spec/backend/regional-injection.md` 建立、`index.md` 掛條目、`prompts-conventions.md`/`database-guidelines.md` 增補；KILL 清單 override 記錄在案。
- [x] AC8 語言指南：`translate_guidance("zh", tgt="zh_TW")` 含具體台灣用語示例與「不得只做字形轉換」；`ja`／`en` 在 `tgt=zh_TW` 時含各自源語規則＋「中文中介→台灣用語」pivot 規則；`tgt=zh` 時不注入 pivot/台灣規則；`TARGET_ZH_TW_RULE` 只在 target 為 zh_TW 族時進入 translator/reviewer/polisher/review-agent/arbiter/fixer/title system。`uv run pytest tests/test_newfeatures.py::TestLanguageProfile` 全綠。

## Out of Scope（v4 不做）

- review loop 加 `request_reference` 按需讀檔工具（B 案，留待實證後）。
- MOE/Microsoft 完整建檔（需網路+openpyxl；機制預留 seed 來源擴充）。
- polisher drill/expand 差異化文件組（三模板同組）。
- glossaryExtractor 注入 rows（regional rows 是用語參考，非可抽取術語；只注入知識文件組）。

## Notes

- 複雜任務：design.md + implement.md 齊備後 `task.py start`，實作前主上審閱草案。
- 按 2026-09-04 調度約束：一次只派一個 agent，串行執行。

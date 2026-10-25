# Vendor 整合面審查：localization-tw

日期：2026-10-24。狀態：planning research；不是實作批准，也不取代現有 PRD。

## 範圍與證據

- [KNOWN / HIGH] 上游：`/Users/cnliu/project_cn/github.ai.translate.localization-tw`，HEAD `95a0c5071ebaa93865c6f08993887d9e3ff30a91`，本次檢查工作樹乾淨。
- 全文閱讀 README、SKILL、六份 `references/*.md`、根目錄兩份參考文件；讀取建檔、查詢、資料轉接與相關測試程式。
- 本報告只審「內容如何進入 Wenyi prompt」所需邊界，不宣稱已完成全部下載器、HTML/UI、安全性或外部來源正確性的全面審計。
- 後文 vendor 路徑均相對上述上游目錄。沒有改上游、下載完整詞庫或呼叫 LLM。

## 1. Vendor 不是單一詞庫，也不是自帶推理引擎

[KNOWN / HIGH] 三部分應分開理解：

1. **給宿主／LLM 讀的入口與工作法**：`SKILL.md:1-4` 的名稱／描述、`:85-143` 的理解→翻譯→校對→潤飾流程。
2. **翻譯知識與參考文件**：語言特性、語用／文化／雙關處理、用語表、查證資源。`SKILL.md:157-168` 列出八份參考文件。
3. **可選的查詞與人工覆核工具鏈**：`scripts/search.py`、`build-vocabulary.py` 與 `terminology/`。須由宿主實際執行；把指令字串放入 prompt 不等於工具已執行。

`README.md:18-32` 的安裝與自動套用描述以 Claude Code 為宿主。這不是 Wenyi 現成擁有同等讀檔、命令或多輪執行能力的證據。

### 修正先前 JA 判斷

[KNOWN / HIGH] **vendor 支援 JA 翻譯指導**，不只 README 宣稱：

- `references/japanese.md:236-256` 明列 Japanese→English/Chinese 的難點及策略。
- `translation-challenges.md:449-505` 有日英中正式程度的對照實例。
- `tools-resources.md:11-52` 有日文查證資源。

`scripts/terminology/common.py:84-90` 的正規化記錄只有 en/tw/cn 欄，`sources.py:23-27,99-129` 的轉接也不供應 ja 對照。**這只界定結構化查詞資料，不能推成「不支援 JA」或「JA 指南無價值」。** 先前推論撤回。

## 2. 全部參考文件的實際集合

| 文件 | 對 prompt 的角色 | 本次實測字元數 |
|---|---|---:|
| `SKILL.md` | 入口、臺灣用語／查證政策、四步驟流程 | 4,915 |
| `references/vocabulary.md` | 情境化用語速查、句式、標點 | 5,019 |
| `references/terminology-workflow.md` | 查詞／建檔／人工覆核操作與限制 | 8,312 |
| `references/linguipedia-cross-strait.md` | 47 筆歷史參考表，非全量索引 | 1,810 |
| `references/chinese-traditional.md` | 中文及臺港差異、語法與標點 | 15,963 |
| `references/english.md` | 英語語法、語氣及雙向翻譯策略 | 12,318 |
| `references/japanese.md` | 日語敬語、語氣、語序及雙向翻譯策略 | 15,472 |
| `translation-challenges.md` | 成語、文化、雙關、正式程度、歧義案例 | 20,680 |
| `tools-resources.md` | 日英中辭典、語料庫、查證工具及使用限制 | 14,905 |

[COMPUTED / HIGH] 以上九檔（含 SKILL 原始 frontmatter）合計 **99,394 字元、118,983 UTF-8 bytes、3,117 行**。字元／bytes 不是模型 token 數。

[COMPUTED / HIGH] v3 的 `SKILL.md + references/*.md` 只有七檔、63,809 字元、81,809 bytes、1,977 行；**漏掉 `translation-challenges.md` 與 `tools-resources.md` 共 35,585 字元**。它們是 SKILL 明列的參考文件，不是猜想的未來需求。

因此「全部 references」不能用資料夾名代替實際文件清單。應在 PRD 驗收列明本次完整集合；不必為此實作任意網址／Markdown 連結遞迴爬取。

## 3. 原文保留，不等於所有句子無條件升格為執行指令

下列是已讀到的**指令差異**，不是已發生 LLM 誤譯的宣稱：

- `SKILL.md:31,72-81` 要全形標點；`references/chinese-traditional.md:317` 卻寫 `use , for clauses`，`:389,395` 允許半形問號／驚嘆號，`:333` 認為兩種引號皆可。文件內已有具體政策差異。
- `SKILL.md:29,55` 偏同事式自然語氣與「你」；日文參考 `:250-255` 則要求保留原正式度與敬意。使用者的小說角色關係／書級風格不能被全域同事語氣覆蓋。
- `translation-challenges.md:520-525` 對真歧義建議採最常見解釋；這需要與 Wenyi 的語用保真、保留不確定性規則明確分層。
- `SKILL.md:22,112` 要求執行 `search.py`；`references/terminology-workflow.md:65-89` 要求瀏覽器人工覆核與匯入；`tools-resources.md:373-379` 包含人工驗證的要求。這些操作不能因載入原文就被宣稱完成。

[INFERRED / MED] 整合需要一份**適用範圍與優先序契約**：保留文件原文，標明本次源／目標語、工作階段、可用工具；不把英文／日文輸出指南當 zh-TW 輸出指令，不把工具操作文件當已取得的查證結果。這不是刪除參考資料，也不是另造詞彙替換表。

未跑真實模型，不能宣稱加一段優先序文字就保證消除衝突；後續須用具體固定樣本驗證。

## 4. 工具層值得保留的界線

[KNOWN / HIGH]

- `search.py:34-48`：有 current pointer 才讀完整索引，否則讀專案與歷史表；`:49-56` 只有 `--online` 才做線上查詢。
- `terminology/searching.py:59-70`：回傳 `requires-reader-context`、`evidence-only`／`unresolved`／`human-choice-see-scope`，不直接生成全域替換決定。
- `sources.py:15-31`：兩岸資料需完整旗標、筆數／ID／checksum 一致才能匯入；`:105-121` 區分 TWN、其他地域與未知地域，不把所有 zh-Hant 視為臺灣。
- `build-vocabulary.py:99-103,124-147`：以資料、程式、覆核紀錄產生版本，staging 後發布，最後切 current pointer。
- `SKILL.md:170`：完整索引／覆核證據不宜全文塞進 context；這與使用者要求載入**全部參考文件**不是同一件事。
- `README.md:74` 的 **10,770 是 Microsoft 並列譯法候選**，不是 Microsoft 整個詞庫的總筆數。先前研究與 PRD 將它簡稱術語總筆數不精確。

上述界線說明：保留 vendor 作可讀知識包，不代表必須把其資料庫或人工覆核程式遷入本 repo。

## 5. 已執行的離線驗證

在 vendor 根目錄執行（`PYTHONDONTWRITEBYTECODE=1`，暫存用環境提供的 opencode 暫存目錄）：

```bash
python3 tests/test_terminology.py TablesAndSearch HumanReview -v
```

[COMPUTED / HIGH] **11 tests passed**。範圍為查詢、義項不合併、覆核狀態與匯入守衛；不是完整 vendor suite。

```bash
python3 scripts/search.py 伺服器 --local-only --mode exact --json
```

[COMPUTED / HIGH] 結果：`coverage=project-and-legacy-only`、`local_total=2`、`online.status=not-requested`；project／legacy 各一筆「伺服器／服務器」，兩筆皆 `preference_status=evidence-only`。本次解析 project 68 筆、legacy 47 筆。預設 cache 的 `current.json` 不存在；不能據此推論所有其他 cache 位置或過去從未建檔。

文件集合核對方法：從 `SKILL.md` 解析本地 `.md` 連結去重，加上 SKILL 自身，與 `references/*.md` 比較；逐檔用 `read_bytes()`／UTF-8 decode 計數，沒有 tokenizer 換算。

## 6. 對目前 PRD 的直接影響

1. JA 應保留在翻譯知識的範圍，不以結構化詞庫無 ja 為排除理由。
2. 全部參考的驗收目前漏兩檔；只驗標題也不能證明全文未被截斷。
3. 必須區分**宿主讀檔注入**與**模型自主呼叫 read_file／查詞**，不能把兩者都叫「支援 skills」而不列行為。
4. 原文保留與任務優先序同時成立：輸出 JSON、段數、角色語氣、源語忠實度仍需保留其既有契約。
5. 成本、token 預算、品質提升尚無量測，不能以靜態前綴推導「首次買斷」或保證重複成本 0.1×。

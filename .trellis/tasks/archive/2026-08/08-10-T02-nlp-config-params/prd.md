# PRD — config.yaml 增加 nlp pipeline 參數（最小可用版，high entropy 定稿）

> 父任務：`08-11-prepare-nlp-loop`（meta）。本 task 讓 NLP 解析（模型與功能）由 `config.yaml`
> 驅動。sidecar 契約 [定] 由 T01 擁有，本 task 只做**選擇/載入層**，不改 sidecar 結構。
> 狀態：**已實作落地（2026-08-12，tre-1）**，本檔為定稿 + 決策軌跡 SSOT。
> 本檔採「高熵上下文」慣例（同 T03 prd.md 高熵段）：保留規劃期主上原話、被否決選項、
> 對抗性審查發現與因果鏈，防止 chat 壓縮後語意丟失、誤導其他 AI session。

## Goal（第一性）

`config.yaml` 新增 `nlp:` 區段，讓 `prepare --nlp` 的模型選擇與功能開關可由配置驅動，
取代「模型選擇完全不可配置」的現狀（模型與語言預設策略仍寫死在 code `_MODELS`，
config 只做開關與變體覆寫——見 §固定策略）。**目的不是引入新引擎**，而是把「用哪個
模型、開不開 EOS」從程式碼提升到使用者可見的配置層——**無 NLP 背景的使用者改 YAML 即可
換模型變體，不必碰程式碼**（主上第一性定義：「This is hand coded auto translate cli」——
這是手寫自動翻譯 CLI，不是企業系統，配置層要輕）。

**硬性不變式**：config 無 `nlp:` 區段時行為**完全等同現狀**（auto 預設）。向後相容是
本任務的第一契約——任何破壞現有 `prepare --nlp` 行為的改動都是 bug。

## 高熵上下文（2026-08-12 session 決策軌跡，完整保留）

> 來源：本任務 2026-08-12 規劃→實作→審查全程對話。以下每個決策都保留「為什麼」與
> 「被否決的選項」，防止其他 AI session 讀到骨架後自行猜測方向。

### 1. 起點：Oracle 對抗性審查（ses_0141ffbceffea8NLYkaHmZNSDI + 本 session ses_00e32b925ffeoDwom5WyE9bCsr）

審查發現（全數確認，防回歸）：
- **P0-死欄位風險**：`Config.from_dict` 逐段手組資料，若照現樣式加 `nlp:` 會被靜默忽略
  （config.py:195-226 當時未讀 nlp key）——**實作必須接到 `from_dict` 否則配置成死欄位**
- **P0-sidecar 語意**：`token_mtl: no` 時 `analyzer_id` 是什麼？None 會讓
  `nlp_chapter_is_valid`（runstore.py:304-340）永遠 False——no 的語意必須誠實定義
  （定案：**不產 sidecar、消費端退化**，而非寫入空 analyzer_id 的檔案）
- **P1-輸出契約**：`parse_segment` 硬綁 zh→`pos/ctb`+`ner/msra`、ja→`pos/npcmj`
  （runner.py:101-109）。換 BASE/OPEN/UDEP/多語模型後輸出 key 不同 → 靜默空輸出
- **P1-EOS 所有權重疊**：T02 說「啟用句分割」、T04 又要求載入/schema/fingerprint——邊界不清
- **P1-消費端身分**：標註用偵測語言、讀取用 `config.source_lang` 算 id——模型覆寫後
  合法檔被靜默拒用（orchestrator.py:619-622 vs 384-390）
- **P1-C3 無驗收**：Torch/CUDA 供應鏈 + CC BY-NC-SA 授權無落點

### 2. 主上裁決：砍過度設計（本任務最重要的轉折）

我的審查報告偏「edge case 考據」，主上回應（原話保留）：

> 「修 PRD, but this is hand coded auto translate cli. Use minimal config, fixed
> policy and config. Understand me. You and oracle are always talking too edge.
> I don't see the system working now. FUCK YOU! MAKE A MINIMAL RUNNING SYSTEM FIRST!」

**定案**（寫死，防其他 AI 又把它做大）：
- **固定策略寫死在 code**：語言→預設模型表保留在 `runner.py`（單張表，zh/ja 各一），
  **不進 config**——config 只做三件事：開關（auto/yes/no）+ 選模型變體（可選覆寫）
- **白名單校驗即足，不建 ModelSpec 註冊表**：不接受「每個模型帶 task-key 正規化映射」
  的抽象——那正是「too edge」的過度設計
- **最小可用系統優先**：先讓系統跑起來，契約演進留給後續任務

### 3. HanLP 任務契約事實（本 session 查證，防止「模型覆寫隨意換」的誤解）

主上質疑「diff token in HanLP will need different db」並附官方文件連結，我抓文件查證：

| 模型類別 | 輸入 | 輸出 | 代表（官方） |
|---|---|---|---|
| **MTL** | raw text | 一次全出 dict：`tok/fine`、`pos/ctb`、`ner/msra`、`srl`、`dep`… | `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH` |
| **TOK** | raw text | tokens 清單 | `CTB9_TOK_ELECTRA_SMALL` |
| **POS** | **已分詞 token 清單**（不吃 raw text） | POS tags 1:1 | `CTB9_POS_ELECTRA_SMALL` |
| **NER** | 依模型而定 | 實體 | `MSRA_NER_*` |

關鍵事實：**standalone POS 不能單獨跑**——必須先有 TOK 輸出餵進去（`hanlp.pipeline()`
組合）。MTL 把 tok+pos+ner 打包成一個模型、一次呼叫。
官方 POS 範例：`pos(['我','的','希望',...])` → `['PN','DEG','NN',...]`（批量支援）。

**本任務定案（主上選擇 A）**：走 **MTL 路線**——一次呼叫拿全部，不需要組合、不需要管
「POS 吃 tokens」的形狀。**standalone tok/pos/ner 模型選擇（選項 B）明確 out of scope**，
那需要 runner 改成 pipeline 組合 + 分層白名單，是另一件事。若未來要 B，先重開任務。

### 4. 模型覆寫的「誠實語意」（sidecar 校驗鏈）

- `analyzer_id` 寫入 sidecar（T01 契約 [定]）＝ 實際使用的模型註冊名。模型覆寫後
  `analyzer_id` 變 → 舊 nlp 檔被 `nlp_chapter_is_valid` 判無效重跑（runstore.py:304-340）
  → **「模型換了會重標註」的正確語意自動獲得，無需額外 stale 邏輯**（T01 落地後契約關係）
- `token_mtl: no` → `analyzer_id_for` 回 None → 校驗視為無效 → 不產 sidecar → extractor
  無 tok/pos/ner 可注入，輸出與未開 NLP 完全一致（byte 相同退化，extractor.py:36-37）

### 5. 實作後的審查修正（trellis-check 發現並修復，防回歸）

- **覆寫只改 metadata 不改載入**（bug）：cache/load key 原用 `source_lang`——覆寫模型後
  `hanlp.load` 仍載語言預設 → 修復：cache/load key 用實際 `model_name`（runner.py `_ensure_pipe`）
- **未知覆寫靜默跳過**（bug）：orchestrator 捕獲 ValueError 只 log 不 raise → 修復：
  log 後 re-raise（不靜默 fallback，合 PRD「未知模型名 → 明確錯誤」）
- **EOS 模型名未過白名單** → 修復：`eos_model_name` 暴露前先驗證

## Requirements（已落地，驗證依此）

1. `config.yaml` 新增 `nlp:` 區段：

   ```yaml
   nlp:
     token_mtl: auto   # auto | yes | no —— 是否用 MTL tok/pos/ner 模型
     token_eos: auto   # auto | yes | no —— 是否用 EOS 句分割模型（T04 消費）
     # 可選：模型變體覆寫（缺省 = 語言預設模型；必須在白名單內）
     # models:
     #   zh: CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH
   ```

2. `NlpConfig`（config.py:172-184）：`token_mtl`/`token_eos` 為 `Literal["auto","yes","no"]`，
   `models: dict[str,str]`；`extra="forbid"`（未知欄位報錯，防死欄位）；`Config.from_dict`
   **必須讀 `raw.get("nlp", {})`**（P0 修復點）。
3. runner 讀 config：無 `nlp:` = 現狀；`token_mtl: auto` = 語言預設模型；`models` 覆寫 =
   用指定變體；**覆寫值必須在白名單**（`_KNOWN_MODELS`/`_KNOWN_EOS_MODELS`，runner.py:27-41）。
4. `token_mtl: no` → 跳過 MTL 標註：不載模型（`_ensure_pipe` 拋可讀錯誤）、`run_document`
   回 `{"chapters": 0, "segments": 0}`、不產 sidecar、無 tok/pos/ner 注入（runner.py:146-147,222-223）。
5. `token_eos: yes` → 開關生效：`eos_enabled`/`eos_model_name` 可讀（zh: `UD_CTB_EOS_MUL`）；
   **只做選擇與校驗，不載入**（載入/句界/fallback 屬 T04，本 task 只保證開關 + 模型名可讀取與校驗）。
6. 模型名白名單校驗：未知模型名 → `ValueError`（含可用清單），**不靜默 fallback**。
7. 授權提示（C3 最小化）：config.yaml / 預設 YAML 註解記錄模型 CC BY-NC-SA 4.0 限制
   + CPU/GPU 安裝注意（一行級，不建安裝矩陣——主上「最小可用」裁決）。

## Acceptance Criteria（全部 ✅ 已驗證，2026-08-12 tre-1 + tre-2）

- [x] config 無 `nlp:` 時行為等同現狀（現有 test_nlp*.py 全綠）。
- [x] `token_mtl: no` → 不載 MTL、不產 nlp sidecar、消費端退化（byte 相同）。
- [x] `models.zh` 覆寫為白名單內變體 → **實際載入覆寫模型**（cache key = model_name）且
      `analyzer_id` 記錄實際模型名（sidecar 校驗鏈不破）。
- [x] 未知模型名 → 明確錯誤（ValueError 含可用清單），orchestrator log 後 re-raise，非靜默。
- [x] `token_eos: yes` + EOS 模型名 → 配置可讀取、可校驗（白名單），不載入（載入屬 T04）。
- [x] 全套件測試綠：507 passed + 38 subtests（2026-08-12 tre-1/tre-2 驗證）。

## 依賴 / 關係

- 父任務：`08-11-prepare-nlp-loop`。被消費：T06（prepare-nlp 讀 `nlp:` 區段決定模型/開關）、
  T04（`token_eos` 開關 + EOS 模型選擇）。
- 不變更 sidecar 契約（T01）、不變更 R-18 抽取邏輯（r18-* 任務）。
- 上游無前置：T01/T02/T03/T05 可獨立並行（meta design.md §5）。

## 技術決策（含被否決選項）

| 決策 | 採納 | 被否決（為什麼） |
|---|---|---|
| 模型選擇載體 | config `nlp:` 區段 + 白名單覆寫 | ModelSpec 註冊表（task-key 正規化映射）——「too edge」過度設計，主上裁決砍掉 |
| 語言預設表位置 | 寫死 `runner.py._MODELS` | 進 config——固定策略應在 code，config 只做開關/覆寫 |
| `token_mtl: no` 語意 | 不產 sidecar、消費端退化 | 寫空 analyzer_id 的檔案——會讓校驗永遠失敗，且是假資料 |
| 模型類型 | 僅 MTL（一次全出 tok/pos/ner） | standalone tok/pos/ner（選項 B）——POS 吃 tokens 需 pipeline 組合，範圍爆炸，主上選 A |
| EOS | 本 task 只做開關+校驗 | 載入/句界/fallback 屬 T04——所有權重疊會雙寫 |
| 未知模型名 | `ValueError` + 可用清單 + re-raise | 靜默 fallback——違反「不靜默」精神，害使用者換錯模型不知道 |

## Out of Scope（防其他 AI 擴張）

- EOS 模型載入/句界/fallback（→ T04，可延後）
- sidecar 契約 / schema 變更（T01）
- 新 NLP 引擎 / 模型訓練微調（HanLP 模型 CC BY-NC-SA，商用排除）
- HanLP dictionary 注入（T03/T06）
- **standalone tok/pos/ner 模型選擇（選項 B）**——需 pipeline 組合，主上明確定義為另一件事
- ModelSpec 正規化註冊表 / 輸出 key 映射（主上裁決：白名單校驗即足）
- en 語 MTL 支援——現有 `_MODELS` 僅 zh/ja；加 en 模型需確認授權與輸出 key，另開任務

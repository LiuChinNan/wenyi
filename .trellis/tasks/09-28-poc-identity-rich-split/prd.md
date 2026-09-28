# POC identity-index vs rich-merge split

## Goal

驗證「角色與術語身份逐 wave 回饋、rich 歸併延後終局」能否減少跨章重複 LLM 請求，同時保留日文小說全名、略稱、敬稱及有證據的代名詞歸屬；交付同口徑請求對帳與其餘請求的削減機會盤點。

## Background（已確認事實）

- 中文《那些年》的 `llm_request_logs.jsonl` 有 1108 筆邏輯請求：角色 vote 411、術語 vote 284，兩者合計 695（62.7%）；其餘 413 筆。[COMPUTED · HIGH]
- 現行 vote 已按 canonical 呼叫，逐 key 計票在單次角色請求內完成；重請放大器是逐 wave 新證據改變 digest，而非每個 JSON key 各發一請（`trans_novel/pipeline/understanding.py:1428-1446,1482-1502`；`trans_novel/agents/analyzer.py:1596-1626`）。[KNOWN · HIGH]
- 411 筆歷史角色 vote 回覆的頂層均為 `{"characters":[...]}`，其中 65 筆回覆內至少一個 `source` 與請求名不同。角色 prompt 示例複用 `_ANALYZER_ENTITY_FIELDS`（`trans_novel/agents/prompts.py:854-859`）。[COMPUTED · HIGH]
- 逐章身份歸併不能直接取消：下一 wave 的 `known_context` 依賴累積 bible；現行回饋只渲染角色及術語的 `target(source)[別名]`，不渲染 rich（`.trellis/spec/backend/chapter-bible-reconcile.md:8-18,51-60`；`trans_novel/pipeline/understanding.py:1020-1059`）。[KNOWN · HIGH]
- 用戶提出「LLM 回傳原 digest 即 skip」應 Reframe：新證據或 aliases 使 host 指紋改變，LLM 抄回舊 digest 不能證明新證據沒有資訊。身份回饋與 rich 更新分軌；指紋由 host 計算、保存及判斷（`trans_novel/pipeline/understanding.py:1138-1141,1419-1446`）。[INFERRED · HIGH]
- 現行 `_is_single_root_object` 已拒收非物件、空物件與頂層角色／術語列表，但未檢查回覆 `source`；vote fallback 後，reconcile 仍可能將待合併 digest 記為已處理（`trans_novel/agents/analyzer.py:143-154,1635-1669,1782-1793`；`trans_novel/pipeline/understanding.py:1611-1618`）。[KNOWN · HIGH]

## Requirements

- **R1 — 逐 wave 身份回饋。** [INFERRED · HIGH] 每 wave 保存完整角色及術語章證據；輕身份 reconcile 更新兩者的 canonical source、已有 aliases 與可用 target，供下一 wave 的 `known_context` 使用。已知 source／alias 不因 rich 證據增加而觸發 vote；僅未知 source 或 `retryable` 需要 canonical 提案。未知別名的歸屬須有同章引文支持；證據不足時保持獨立，不以代名詞共現直接推斷身份。
- **R2 — 終局 rich 排程。** [INFERRED · HIGH] 角色與符合現行多章投票條件的術語，只在終局對 dirty canonical 做 rich vote；單章術語沿用零 LLM 收編。host 以該 canonical 的證據、抽樣及 aliases 判斷 dirty，不採信 LLM 回傳的 digest。相同指紋重跑不 vote；每次終局每個 dirty canonical 至多一次**成功** vote，失敗重試另計且不得標記已處理。每個最終 canonical 一請，指成功的終局歸併單位，並非把逐 key 請求「重新打包」。
- **R3 — 回覆對齊與失敗狀態。** [INFERRED · HIGH] 角色／術語 vote 回覆須通過單根物件及欄位形狀檢查；回覆若提供非空 `source` 且與 requested canonical 不符，須回退，不能僅覆寫 source 後接納其他欄位。對獲接納或回退的結果，host 均寫入 `merged["source"] = requested` 保證輸出對齊。錯形、source 不符或呼叫失敗時沿用抽樣及確定性投票回退，保護 manual 欄位（含 aliases 內容），**本 POC 修正** fallback 被記為已處理 digest 的問題，使後續可重試。現有形狀閘不等於本條全部已落地。
- **R4 — 雙書影子驗證與請求盤點。** [INFERRED · HIGH] 不寫真書 state：以日文書逐 wave 對照有章節引文的身份 gold，驗證全名、略稱、敬稱及代名詞的正確歸屬與下一 wave 回饋；不確定歸屬須保持獨立。以中文《那些年》同口徑重播，分列角色 vote、術語 vote、canonical 提案／重試及其他請求的基線與 POC 數量。其餘 413 筆按 stage 和觸發點只讀盤點，逐類標「可合併／可削減／保留」及理由；本 POC 不實作其他 stage 的改造。
- **R5 — 邊界。** [INFERRED · HIGH] 不改 glossary SSOT 或 schema，不因長度丟棄／截斷 rich 輸出；不引入 embeddings、不做全書批次遷移。允許 per-wave rich 不即時，但不允許 per-wave 角色或術語身份回饋缺失。

## Acceptance Criteria

- [ ] [INFERRED · HIGH] 日文影子 gold 為每個所驗身份記錄 source、章節引文、預期 canonical、首次出現 wave 及下一 wave 預期回饋；覆蓋全名、略稱、敬稱、代名詞的有據歸屬與無據不歸屬。逐項比對 `target(source)[別名]`：應有身份不缺、錯歸為零；缺少真實樣本的類別標為「未驗」，不得算通過。
- [ ] [INFERRED · HIGH] 角色及術語的已知 source／alias 在 wave 間 rich vote 均為 0；未知／`retryable` 的 canonical 提案可逐項對回觸發 source 及同章引文。終局依現行條件處理術語，單章術語不新增 vote。
- [ ] [INFERRED · HIGH] 相同 host 指紋重跑，角色及術語 rich vote 均為 0、已合併記錄不變；一次終局每個 dirty canonical 至多一次成功 vote。分開報告首次嘗試、失敗、重試及成功數，不以「至多一次成功」掩蓋額外請求。
- [ ] [INFERRED · HIGH] 歷史已見的列表包裝錯形與 source 不符回覆均走 fallback；回退結果的 source 由 host 設為 requested，manual 欄位及 aliases 內容不變。失敗不寫入新已處理 digest；以未變輸入再跑可重試，成功後才可由指紋命中跳過。
- [ ] [INFERRED · HIGH] 請求報表按相同書、章節與重跑範圍對帳：基線各類相加等於 Background 總數；POC 各類相加等於其實際總數，並列絕對節省、比例及 canonical 提案／失敗重試成本。[COMPUTED · HIGH] 歷史角色與術語各 76 個不同 raw source 所導出的 `695→152（省 543）` **僅為條件式估算情境**，不是請求上界或必達目標；報表須以實測最終 canonical 數及實際請求替代估算，不達估算時說明差額。
- [ ] [INFERRED · HIGH] 其餘請求的只讀盤點表列出 stage、觸發點、基線筆數、處置分類及證據／保留理由；各列與 Background 的「其餘請求」對帳，不把盤點冒充已節省請求。
- [ ] [KNOWN · HIGH] 新增斷言只進既有測試檔；禁止為 prompt 新增專門單元測試檔。

## Out of Scope

- [INFERRED · HIGH] 翻譯／抽詞等其他 stage 的**合併實作**、glossary 改動、embeddings 預篩、全書遷移、per-wave rich 即時新鮮度保證。其他 stage 的只讀盤點仍屬 R4 範圍。

## Decision

- Q1：已定案（2026-09-28，用戶選 A）：雙軌 + per-wave rich 允許延後終局。日文影子驗別名，中文《那些年》驗請求數/形狀。

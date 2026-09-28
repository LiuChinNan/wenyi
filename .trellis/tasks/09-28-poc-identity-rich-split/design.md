# Design — POC identity-index vs rich-merge split

## 架構與邊界

- 只動 `UnderstandingService` 歸併路徑（`_incremental_reconcile` 輕身份化、`_finalize_bible→_reconcile_bible` 終局 rich），不動 `TranslationService`、glossary SSOT、`orchestrator.py` 薄協調器邊界。
- 身份 SSOT 續為 `analysis.json["characters"]`；`canonical.json` 只留術語 + 角色 conflict 落點（沿用 09-16 分層）。
- 不新增 service/DB/向量庫；純函數優先進 `character_identity.py`。

## 資料流與契約

- Wave 末保存角色／術語完整章證據，輕身份 reconcile 兩者的 canonical、aliases 與可用 target；已知 source／alias 零 rich vote，未知／`retryable` 的歸屬需同章引文，無把握保持獨立。`_render_accumulated` 將兩者的 `target(source)[別名]` 供下一 wave。[INFERRED · HIGH]
- 終局角色及多章術語僅對 dirty canonical rich vote；單章術語沿用 Python 收編。host 指紋＝證據＋抽樣＋aliases；相同指紋零 vote，每個 dirty canonical 每次終局至多一次成功 vote，失敗重試另計；vote_counts 為衍生物。[INFERRED · HIGH]
- 單根回覆先驗形狀及非空回覆 source 是否等於 requested，再處理欄位與 manual 鎖；不符即 fallback。host 對最終 merged 設 `source=requested`，不以覆寫 source 取代錯歸校驗。fallback 保留舊已處理指紋／標待重試，不提交本次新 digest；角色及術語適用同一成功狀態契約。[INFERRED · HIGH]
- `target/reading` fill-only；rich 經 `rich_candidates` + 全量證據綜合，不截斷（`llm-output-preservation.md`）。

## 相容與遷移

- 舊 state 無需遷移；POC 為影子重播，不寫真書 state（備份 `state/<book>` 後跑）。
- 未改動 stage 的 invocation byte-identical 守衛保留；本 POC 刻意變更的逐 wave vote 請求不得宣稱 byte-identical。`concurrency=1` 仍保留逐章身份回饋與章序確定性。[INFERRED · HIGH]

## 權衡

- `695→152` 只作歷史 raw-source 數的條件式估算；實測須包含角色、術語、canonical 提案與重試成本。代價是 per-wave rich 非即時；身份回饋不延後。[INFERRED · HIGH]
- 未知別名召回依賴同章引文；代名詞（俺/僕/私）不單憑 alias 反推，長篇按 `canonical.drop_speech_marks` 語意。

## 運維/回滾

- Stop rule：JP gold 錯歸／缺身份、manual 被改、角色或術語錯形被接納、fallback 寫入本次已處理 digest → 停止擴用，先修驗證門。[INFERRED · HIGH]
- 回滾：刪影子輸出，回現行逐次重算路徑；不留半遷移 digest。

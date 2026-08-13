# PRD/DESIGN 對抗性審查報告（2026-08-13）

> 審查範圍：T05 `08-11-T05-nlp-lexicon` PRD + meta 任務 `08-11-prepare-nlp-loop` PRD/DESIGN/implement + 相關子任務 T06/T07/T08 PRD。
> 方法：第一性原則 + 對抗性審查 + geju/goudi lens（三條 oracle lane 平行）。
> 硬性門檻：空想 error 不參與決策（AGENTS.md 2026-08-13 主上定案）——每項主張必須附出處（實測命令+輸出或真實語料 file:line）；缺出處標 `[INFERRED]`，不參與決策。

## 0. 實證核對紀錄（主 session 獨立驗證）

| 主張 | 驗證方式 | 結果 |
|---|---|---|
| T05 PRD 內部矛盾：REDESIGN 段要求頂層 `pos/ner_dict_tags`、無 kind/schema_version；v9 Requirements/Acceptance 仍要求 `schema_version/entries/kind` | 直接讀取 prd.md:28-120（REDESIGN）與 prd.md:454-575（v9 Requirements） | ✅ 確認矛盾存在 |
| digest 接縫缺口：config 未感知 dict identity → `_nlp_digest_map` 回 None | 讀取 tests/test_nlp_digest.py:407-427（測試 `test_dict_augmented_sidecar_requires_t06_consumer_wiring` 存在，斷言 `assertIsNone(digest_map)`） | ✅ 確認 |
| orchestrator 建立 HanLPRunner 未傳 dict_identity | 讀取 orchestrator.py:694-697 | ✅ 確認 |
| state/ 無 `nlp/` 目錄、無 `sample_ja/` | `rtk find state -maxdepth 2 -name nlp -type d`（空）；`rtk ls state/`（7 書，無 sample_ja） | ✅ 確認（meta prd.md:425-428 主張漂移） |
| T05 implement.jsonl 仍注入 glossary/TSV/upsert_term 語意 | 直接讀取 implement.jsonl（4 條皆 glossary/database-guidelines） | ✅ 確認 |
| HanLPRunner/analyzer_id_for 已接受 dict_identity 參數 | 讀取 runner.py:97-136,174-237（lane B 引用） | ✅ 確認 |

## 1. 審查總評（三 lane 共識）

- **T05（目前任務）：NO-GO，先收斂 PRD 再實作。** REDESIGN 段方向正確，但現行 Requirements/Acceptance 未標作廢仍要求 `entries/kind/schema_version`，實作者無法判斷該照哪份契約。進實作會把 REDESIGN 與 v12 舊碼混成第三種契約。
- **meta 任務：GO-with-conditions。** 三硬改（sidecar 只讀 / corrections 單檔 / overlay 即時）動機成立且已接地（`runner.py:392-417`、`refine.py:493-576`）；但有兩個 P0 契約缺口（T06 dict identity 端到端、T09 batch-scope 與 digest 對齊）與三個 P1 缺契約。
- **T06：NO-GO。** POS/NER 注入契約互撞；NER 注入與 dict identity consumer wiring 未閉合。
- **T07：封存，不實作。** TSV/set/source-lexicon 契約已作廢（T05 prd.md:389-397、meta prd.md:483-486）；無真實語料（state/ 無 source-lexicon.tsv）。
- **T08：NO-GO。** 現行 NER 輸出契約仍混入已作廢 `kind=ner` 形狀（未標作廢的 Goal/AC vs REDESIGN 段）。
- 總評：**先收斂 T05 契約（含 NER LLM 輸出契約），再收斂 T06/T08。** 空想無出處的 v9 覆寫 sidecar 主張（design.md:84-86、prd.md:172-180）標 `[INFERRED]`，不作本輪決策依據。

## 2. P0 發現（契約錯誤，實作前必解）

### P0-1 T05 PRD 現行 Requirements/Acceptance 與 REDESIGN 自相矛盾
- 出處：T05 prd.md:46-105,109-117（REDESIGN）vs prd.md:185-196,213-237,259-295,347-369（舊 v12 現行段）；meta prd.md:76-92；meta design.md:378-384。
- 現行段仍要求 `schema_version + entries + kind`；REDESIGN 指定頂層 `{revision, refined, pos, ner_dict_tags}`、移除 kind、不含 schema_version。
- 修正：歷史段明確標 `DEPRECATED`；另寫唯一可執行的「REDESIGN Requirements / Acceptance」。不可讓實作者從兩種格式選一種。

### P0-2 Legacy NER 無法由 T05 獨立轉成新 `ner_dict_tags`
- 出處：舊 NER entry 只存 `target/from/to/occurrence`（T05 prd.md:218-227）；新 dict_tags 需 `2 prefix + target` 或 `target + 2 suffix` N-gram（T05 prd.md:35-43,69-85）；meta design.md:537-539 稱「轉為或捨棄」但未定規則。
- 修正：明定 migration policy。推薦：舊 `entries` 檔一律 fail-fast（`invalid_corrections:legacy_entries_requires_manual_migration`），不自動猜 N-gram——現無真實 corrections 語料（state/ 未見 corrections.json），無需為未證實資料做兼容轉換。若要遷移，所有權在能讀 sidecar token context 的 T06，不是 T05。

### P0-3 T06 dict identity 未形成端到端契約（三 consumer 斷鏈）
- 出處：runner/analyzer_id_for 已接受 dict_identity（runner.py:97-136,174-237）；但 runner 建立未傳入（orchestrator.py:694-697）；兩個 consumer validity check 只算無 dict 的 analyzer_id（orchestrator.py:403-405,427-431）。實測：tests/test_nlp_digest.py:407-427 測試明確重現 `digest_map is None`；`uv run pytest tests/test_nlp_digest.py -q` → 19 passed。
- 修正：定唯一 `resolve_ner_dict_state(store) -> (dict_tags, dict_identity)`；T06 必須將同一 identity 傳入：① HanLPRunner ② `_load_lexical_evidence` ③ `_nlp_digest_map`。測試：改 dict → sidecar 重跑 → consumer 判有效 → digest 變 → `k..k+N` 重譯。

### P0-4 T09 batch-scope 與 digest 範圍未對齊
- 出處：digest 僅涵蓋 `[i-N..i]`（digest.py:50-81）；T09 implement 規劃以 chapter 級 `_load_overlay_annotations(store, ci, chapter_obj)` 載入、render 後在 `_process_batch` 注入（08-12-translator-nlp-consume/implement.md:50-65）。`[COMPUTED]`：若每批 prompt 含全章 annotation，改第 k stance annotation 改變所有 batch 真實輸入，但 digest 只令 `k..k+N` 失效——違反「nlp_digest = 翻譯輸入戳記」（prd.md:115-130）。
- 修正：T09 契約改為「依目前 batch 的 Segment.index 取 sidecar rows，只 render 該 batch」；digest 與 prompt 以相同 stance 序列為 SSOT。測試：改後段 annotation 不得改前段 batch prompt/digest。

## 3. P1 發現（會導致錯誤實作）

- **P1-1 T05 `load` tuple 轉換與既有 load→mutate→write 流程衝突**：出處 T05 prd.md:80-83,104-105 vs cli.py:579-636、ledger.py:72-103。tuple 作 JSON object key 不可序列化。修正：兩層 API——`load_corrections()` 回 on-disk JSON shape；`ner_dict_tags_for_hanlp(corrections)` 只做 list→dict 轉換；`write_corrections()` 只接受 on-disk shape。
- **P1-2 revision 語意未指定唯一 mutation owner**：出處 T05 prd.md:266,363（要求 write +1）vs ledger.py:161-230（upsert_entry 加 revision）、ledger.py:101-103,233-261（write 純落盤、mark_refined 不遞增）。修正：每個有效 domain mutation 恰 +1，write 僅原子序列化；逐項定義 upsert_pos / replace-remove NER / mark_refined 是否 revision mutation。
- **P1-3 jsonl 注入仍導向已作廢 v3 語意**：出處 T05 implement.jsonl:2-4（upsert_term/TSV 原子寫）、check.jsonl:2-4；T06 implement.jsonl:2-5、check.jsonl:2-4（錨點同步）；T08 implement.jsonl:2-4（TSV pending）。現行契約明定 glossary.db 零耦合、source-lexicon.tsv 作廢（T05 prd.md:291-295,389-396；meta implement.md:213-215）。修正：移除 glossary/upsert/TSV 注入條目，改注入 backend persistence/error spec、meta REDESIGN 段、meta design.md:90-168,332-414。
- **P1-4 現碼仍全量依賴已作廢 `entries/kind`**：出處 ledger.py:62-98,161-230,289-330、refine.py:450-576、cli.py:656-666,778-784、orchestrator.py:436-445；meta REDESIGN 已將 NER 移出 overlay（meta prd.md:55-69）。修正：T05 加 integration acceptance——POS 路徑完成後 overlay/digest/CLI low-confidence 不得再讀 entries/kind；NER entry 不得再由 overlay 消費。
- **P1-5 NER 產出 schema 沒有可實作的 LLM→`ner_dict_tags` 轉換契約**：出處 refine.py:33-42,190-252（只接受 `{kind,target,from,to,occurrences}`，NER 是 MSRA span）；meta implement.md:89-95、T08 prd.md:88-98（只寫「NER → ner_dict_tags」，未定 prompt JSON、tag 驗證、N-gram 上下文取法、重複 key 衝突規則）。修正：凍結 NER response `{"ner_dict_tags":[{"tokens":[...],"tags":[...],"comment":"..."}]}`；明定 `len(tokens)==len(tags)`、tag ∈ `O|[BMES]-TYPE`、重複 key policy、從 sidecar token 序取 prefix/suffix。T08 不得沿用 `PosNerRefiner._validate_fixes()` 的 NER 分支。
- **P1-6 POS-only overlay 契約與函式名稱/呼叫形狀衝突**：出處 design.md:120-121,322-328（NER 不 overlay）vs refine.py:534-573（`apply_pos_ner_overlay` 仍處理 NER）、orchestrator.py:436-447（digest consumer 手動過濾 POS）、implement.md:97-100。修正：資料 API 收斂為 `apply_pos_overlay`（或函式內只讀 `corrections["pos"]`）；禁止 caller 自行篩 entries。
- **P1-7 corrections 結構遷移不可判定，可能丟失既有 NER 修正**：出處 ledger.py:72-98（嚴格要求 schema_version/refined/entries）vs design.md:378-384（新契約）；design.md:537-539「轉為或捨棄」未定。修正：禁止「或捨棄」；定三選一（一次性 sidecar-assisted migration / 明確人工 migration / 拒絕舊 NER entries 並輸出可人工轉換清單）；需原子備份、可重跑 migration、測試 fixtures。

## 4. P2 發現（模糊或缺口）

- **P2-1 `refined` record 最小 shape 未定**：T05 prd.md:70-74 範例無 `kinds` vs :77-79,273-277 要求 `kinds + source_digest` 全匹配；ledger.py:249-286、cli.py:612 依賴 kinds。定一個 shape。
- **P2-2 `.run.lock` 所有權與驗證路徑模糊**：T05 prd.md:243-245,369-371 要求原子寫+lock；但 write_corrections 無 lock（ledger.py:101-103），lock 由 CLI flow 取得（cli.py:706-718,777-788），RunStore.lock() 才持 `.run.lock`（runstore.py:123-150）。寫死「caller owns RunStore.lock()」；原子 replace 不保證 read-modify-write 不遺失更新。
- **P2-3 NFKC/casefold identity 與 raw token from-match 邊界未定**：T05 prd.md:293-294 要求 target 與 glossary matcher 同 NFKC+casefold；但 overlay 對原 token 精確比較（refine.py:432-436,549-559），glossary storage identity 是 raw source（store.py:102-139；glossary-guidelines.md:42）。target 保留 raw token，另以私有 normalized identity 做 conflict lookup。
- **P2-4 手動 NER 白名單無位置/格式/優先序 owner**：prd.md:55-68,84-89、T06 prd.md:63-85 只說另存、同形狀，無 path/config/merge conflict rule。定 `state/<book>/nlp/ner_dict_tags.manual.json`；manual-over-generated / conflict error / canonical sort；identity hash 涵蓋 canonical bytes。
- **P2-5 真實語料考古引用漂移**：meta prd.md:425-428 稱 `state/sample_ja/nlp/ch0.nlp.json` 是真實樣本；實測 state/ 僅 7 書目錄、四主要書皆無 nlp/、無 sample_ja/。刪除主張或補可定位 fixture path；`ch10 218 段 / 中位 31` 補 file:line 或重現命令，否則標 `[INFERRED]`。

## 5. geju 格局判斷（三 lane 匯總）

**Thesis**：T05 不是泛用 `LedgerStore`，是小而深的 **corrections JSON codec + POS mutation + NER dict-tags projection**。它隱藏 schema/validation/serialization，不擁有 overlay、HanLP 注入、digest、CLI。

| 動作 | 項目 | 理由 |
|---|---|---|
| Kill | `global_entries(kind)`、`by_occurrence()` 公開 API | 無 production caller；overlay 自行依 occurrence 展開與 from-match（refine.py:450-576）；不製造第二套 selector |
| Kill | `to_dict_tags_projection()` 的「POS word→tag」敘事 | 無 production consumer；NER 已直接保存 dict_tags，POS 主通道是 overlay |
| Kill | T07 作為可執行子任務（prepare-nlp-set/TSV/freeze/source-lexicon） | 契約已作廢；保留 DEPRECATED 決策記錄即可，實際 delivery 是 8 個 |
| Kill | T06 的 POS dict_tags 注入 | POS overlay 已足夠；第二條注入路徑製造雙重真相 |
| Merge | entries/kind 舊模型與 NER overlay | 已被 REDESIGN 明確取代；不可保留雙通道 |
| Merge（概念性） | T03/T05 corrections ownership | ledger.py 已在 T03 產物內（ledger.py:1-42）；T05 應是 REDESIGN schema migration + tests，非第二個資料層 owner |
| Split | disk codec 與 HanLP projection | disk 保持 JSON list；projection 才轉 tuple dict；不可讓 load API 同時承擔兩種 shape |
| Reframe | revision | mutation ledger version，不是每次檔案落盤 counter |
| Reframe | T06 | 不只是 CLI 命令；是 **NER dictionary state resolver**，public contract = `(dict_tags, identity)`，prepare CLI 只是 caller |
| Reframe | NER | 不叫 review correction entry；是可序列化、可注入的 HanLP N-gram mapping |

**Why not 保守兼容**：舊 NER entry 缺 N-gram context，無法安全轉換；兼容 loader 只能猜，會重新引入錯誤資料模型。

## 6. goudi 落地判斷

**判斷：Validate-first。**

落地順序：T05（凍結新 corrections schema + 遷移策略）→ T06（dictionary resolver、注入、三 consumer 共用 identity）→ T08（改 NER prompt/parser 產新 schema）→ T04（保留 digest 機制，只驗證 resolver 接線）→ T09（batch-scoped renderer + prompt 注入）→ 全流程 smoke。

**最小第一步**：T05 PRD 重寫成 REDESIGN-only executable contract；只定 on-disk shape、公開函式、validation、revision、legacy handling。不碰 CLI/HanLP/digest。全書 loop 不碰；建一章、4 stance fixture：manual NER dict 改一個 stance → sidecar NER 改 → translator 僅收到該 batch annotation → 僅 `k..k+N` 重譯。

**驗證命令**：
```bash
uv run pytest tests/test_nlp_digest.py tests/test_nlp.py tests/test_corrections.py tests/test_refine.py tests/test_overlay.py -q
uv run ruff check trans_novel
```
現況：前四 NLP/corrections/overlay suites 118 passed；digest suite 19 passed。

**Cut list**：不做 glossary `upsert_term`；不做 source-lexicon TSV；不做 POS dict_tags；不做 NER overlay；不做自動 legacy NER 推測轉換；不為 EOS 首版重構 segmenter。

**Stop rule**：
- 無法令「改 dict → sidecar 重標註 → digest 非 None → 僅窗口重譯」成立 → 停 T06/T08 擴張；保留 POS overlay loop，不以猜測替代 NER 通道。
- 無法定義 ner_dict_tags 重複 key 的 deterministic 覆寫規則 → 停 T05 實作，先收斂 T06/T08 interface。
- 若真 HanLP JA MTL pipe 無可注入 NER task → 停止宣稱 NER 通道；縮回 sidecar-only consumption。

## 7. 子任務契約對齊表

| 子任務 | 承載契約 | 狀態 |
|---|---|---|
| T01 r18-resume-nlp | sidecar index 同構、source_digest/analyzer_id validity | 完整；已落地 |
| T02 config | rolling_context_segments 作 N | 完整；已落地 |
| T03 glossary-llm-loop | v12 corrections / POS overlay 基底 | 與 T05 重疊；需移交 schema owner |
| T04 nlp-sentence-split | digest、skip、meta 寫入、EOS 降級 | 本體完整；被 T06 identity seam 阻塞 |
| T05 nlp-lexicon | 新 corrections schema、JSON tuple conversion、migration | **不完整**；migration policy 缺失、PRD 內部矛盾 |
| T06 prepare-nlp-cmd | dict resolver、manual/generated merge、inject、identity | **不完整 P0**；三 consumer wiring 未凍結、POS 注入契約衝突 |
| T07 prepare-nlp-set | 無現行契約 | kill execution；留歷史 |
| T08 prepare-nlp-review | POS entries；NER dict_tags 生成 | **不完整**；LLM output/parser contract 缺失、舊 kind=ner 混入 |
| T09 translator-nlp-consume | batch annotations、POS overlay、digest consumer | **不完整 P0**；chapter-vs-batch scope 必先定 |

## 8. 分歧點（三 lane 未完全一致處）

- Lane B 對 meta 給 GO-with-conditions，Lane A/C 對 T05/T06/T08 給 NO-GO——非真分歧，係審查對象不同：meta 方向正確但下游契約未閉合，故整體仍 NO-GO。
- **T03/T05 corrections ownership**：Lane B 主張 T05 應為「REDESIGN schema migration + tests」而非第二個資料層 owner（ledger.py 屬 T03 產物）；Lane A 視 T05 為 corrections 資料層本體。建議由主上裁示：T05 重新定義 schema 並擁有資料層測試，T03 既有 ledger 移交，避免雙 owner。
- **Legacy NER 遷移**：Lane A 主張 fail-fast 一律拒絕；Lane B 主張三選一（sidecar-assisted / 人工 / 拒絕並列清單）。兩者皆「不自動猜 N-gram」，可併：預設 fail-fast，輸出可人工轉換清單，migration 執行權在 T06。

## 9. 結論

先收斂 PRD，後實作。現在進入實作會把 REDESIGN 與 v12 舊碼混成第三種契約。建議 T05 進入 Phase 1 修正循環：重寫 PRD 為 REDESIGN-only（P0-1/P0-2/P1-1/P1-2/P1-5 必解），更新 jsonl manifests（P1-3），再行 review gate 後才 `task.py start` 實作。

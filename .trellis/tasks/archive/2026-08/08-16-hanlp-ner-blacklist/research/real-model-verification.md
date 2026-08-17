# HanLP NER blacklist — 真實模型實測結果（2026-08-16）

## 環境

- hanlp 2.1.3（`.venv`），模型已緩存 `~/.hanlp`。
- 模型：`CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH`（zh MTL）。
- 測試句：`我来自浙江金华，他是北京的王小明。`
- 輸出鍵：`ner/msra`。

## 1. HanLP 端 dict_blacklist 屬性（design.md 契約 1 複驗）

```
dict_blacklist attr: True
delimiter_in_entity: （空字串）
```

- `pipe.tasks["ner/msra"]` 有 `dict_blacklist` property setter（
  `transformer_ner.py:233-240`）。
- `delimiter_in_entity` 為空字串 → surface 為連續字串直接比對（`"金华"` ↔
  `"金华"`，無分隔符問題）。

## 2. 注入行為（AC1/AC2）

```
baseline ner:      [('浙江','LOCATION',2,3), ('金华','LOCATION',3,4), ('北京','LOCATION',7,8), ('王小明','PERSON',9,10)]
blacklisted ner:   [('浙江','LOCATION',2,3), ('北京','LOCATION',7,8), ('王小明','PERSON',9,10)]
cleared ner:       [('浙江','LOCATION',2,3), ('金华','LOCATION',3,4), ('北京','LOCATION',7,8), ('王小明','PERSON',9,10)]
```

- `dict_blacklist = {"金华"}` → 金华 實體完全移除（非改 O）；浙江/北京/王小明
  原樣輸出（非命中 span 不受影響）。
- 清空 blacklist → 金华 恢復（移除可逆）。

## 3. runner 端到端（S3 接線 + cache key 隔離）

```
PASS: runner 端到端 blacklist 生效
PASS: 空 blacklist 不注入，金华 保留
```

- `HanLPRunner("zh", ner_blacklist={"金华"})` → `_ensure_pipe` →
  `_inject_ner_blacklist` → `pipe.tasks["ner/msra"].dict_blacklist` 生效。
- **實測發現並修正 cache key 污染 bug**：直接建構 runner（無
  `dict_identity`）+ blacklist 時，`_pipe_cache_key` 與 plain runner 相同
  → 共用 `_PIPE_CACHE` pipe → blacklist 洩漏到無 blacklist 的 runner。
  修正：`__init__` 在 `dict_identity` 缺省時自動併入
  `blk:{sha256}` 段（runner.py `__init__`，與 orchestrator 合流格式一致）；
  orchestrator 路徑已提供 `dict_identity`（含 `|blk:`）時不重複併入。
  回歸測試：`tests/test_nlp_digest.py::test_runner_blacklist_derives_dict_identity`。

## 4. ja MTL 備註

ja MTL（`NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA`）ner task 是否具
`dict_blacklist` 屬性未實測（本機 ja 模型載入在全量測試環境有既有 flaky，
見下）。實作以 `hasattr` 檢查 + fail-fast（`invalid_ner_blacklist:
task_inject_failed:<name>`）區分，不假設 ja 一定有。

## 5. 既有環境問題（非本次引入）

- `tests/test_nlp_real.py` 7 個真實模型測試在全量跑時失敗（`pkg_resources`
  缺失遮蔽真實錯誤、模型載入 flaky）；**baseline（stash 本次改動）同樣失敗
  7 個**——既有問題，非本次改動引入。單獨跑 `tests/test_nlp_real.py` 全綠。

## 6. 驗收標準（AC1-AC3）自動化狀態（F3，code-review 補充）

- **AC1（金华 移除、移除後恢復）**：已自動化 + 手動實測（zh MTL，§2）。
  自動化：`tests/test_nlp_digest.py::test_runner_injects_ner_blacklist` /
  `test_runner_blacklist_derives_dict_identity`（mock pipe 注入 + cache key
  隔離）；手動實測見 §2 baseline/blacklisted/cleared 三列。
- **AC2（非命中 span 原樣輸出）**：已自動化 + 手動實測（zh MTL，§2 浙江/
  北京/王小明保留）。
- **AC3（誤標語料 `ＯＬ` / `Cover` 等加入黑名單後實體消失）**：**待主上於
  真實書 `state/` 驗證**——機制已由 AC1 同路徑證明（blacklist 命中即 prune，
  與 surface 內容無關），但真實誤標語料（`ＯＬ`/`Cover`/`　与野莉々` 等）需
  在實際書上建 `ner_blacklist.csv` 重跑 NER 目視確認。未塞入
  `tests/test_nlp_real.py`（該檔既有 flaky，見 §5；不為測試硬塞 flaky 檔）。
- **ja hasattr 契約**：**待 ja 模型可載入時實機驗證**（§4）——實作以
  `hasattr` + fail-fast（`invalid_ner_blacklist:task_inject_failed:<name>`）
  區分，不假設 ja 一定有；mock 測試已覆蓋無屬性路徑
  （`tests/test_nlp_digest.py::test_runner_ner_blacklist_fails_fast_ja_no_attribute`）。

## 7. F2 單一 owner 註記（code-review Standards）

`blk:` 段組裝已收斂到 ledger 單一函數
`ner_blacklist_identity_suffix(surfaces) -> "|blk:{sha256}" | ""`
（`ledger.py`，內部 reuse `ner_blacklist_identity`）；orchestrator
（`_resolve_ner_dict_state`）與 runner（直接建構時自動併入 dict_identity）
都呼叫此 helper，不各自組裝。§3 所述 cache key 污染修正的格式來源即此
helper（無 dict 段時去掉前導 `|`，與現況 byte 相同）。
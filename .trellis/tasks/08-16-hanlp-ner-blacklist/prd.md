# HanLP NER blacklist 功能

## Goal

補上 NER 誤標的「強制排除」通道：指定詞彙絕對不被標為命名實體（目前只有白名單正向注入，無黑名單）。

## Background（已確認事實）

- 專案依賴 **hanlp 2.1.3**（pyproject.toml:24 `hanlp>=2.1,<3`），NER 走 `trans_novel/nlp/runner.py` MTL 模型（zh/ja）。
- HanLP 2.1.3 **原生支援 `dict_blacklist`**：`TagNamedEntityRecognizer` 參數（`tag_ner.py:62`），decode 後對每個 entity 做 `delimiter_in_entity.join(tokens[start:end])` 重建 surface，命中黑名單即 prune 移除（`transformer_ner.py:93-100`）。官方 notebook 明言「黑名單中的詞絕對不會被當做命名實體」。
- 現有機制為「白名單 + dict_tags 正向注入」：
  - `runner.py:498` `_inject_dict_tags()` 注入 `pipe.tasks["ner/..."]`/`pos/...` 的 dict_tags（fail-fast）
  - `runner.py:564` `_phase_pipe()` per-phase 單任務模型（tok 用 dict_force、pos/ner 用 dict_tags）
  - `ledger.py:261` `ner_dict_tags_for_hanlp()`、`ledger.py:288` `resolve_ner_dict_state()`（corrections + 手動白名單合流）
  - `orchestrator.py:397` `_resolve_ner_dict_state()` T06 唯一注入 API（三通道 ner/tok/pos，manual-over-generated）
  - `cli.py:1708` fix-nlp 人工修正通道 → `nlp_dict.manual.json`
- **blacklist 缺口**：無「強制 O / 排除標註」通道。
- 真實誤標語料（blacklist 需求來源）：
  - `state/.../ch1.nlp.json:228` `"　与野莉々"` 標 PERSON（前導全形空格 + 截斷）；`:99,202,229,293,299` `"　羽根田女"`、`"　柊木静"`、`"グ　柊木"`、`"音＆与野莉"` 標 PERSON
  - `state/.../ch10.nlp.json` `"ＯＬ"`、`"チ×ポ"` 標 PERSON（常見詞/俚語誤標）
  - `state/.../ch0.nlp.json:100-113` `"Cover"`、`"n　睦"` 標 ORGANIZATION（封面頁誤標）

## Requirements

- R1. 提供 NER 黑名單資料通道：指定 surface（詞彙）清單，命中者不輸出為實體。
- R2. blacklist 注入 HanLP：走現有 `_inject_dict_tags` / `_phase_pipe` 途徑，注入 `dict_blacklist`（set），fail-fast 行為一致。
- R3. 資料檔：獨立 CSV `state/<book>/ner_blacklist.csv`（主上裁示選項 B；repo 首個被讀取的 CSV，需新建 DictReader 鏈路 + 校驗）。欄位 `surface,note`（主上裁示選項 A：surface 必填、note 可空記來源；空行/重複忽略，載入去重 sort）。
- R4. `dict_identity` 納入 blacklist 內容（orchestrator.py:397 四 consumer 共用，sidecar 才不失效；空 blacklist → 不改變 identity，與現況 byte 相同）。
- R5. 既有白名單/dict_tags 行為不變（回歸安全）。

## Acceptance Criteria

- [ ] AC1. 黑名單含 `金华` 時，含「金华」的句子 NER 輸出不再含 PERSON/LOC 實體；移除黑名單後恢復。
- [ ] AC2. 黑名單命中不影響其他實體（非命中 span 原樣輸出）。
- [ ] AC3. 誤標語料實例（`"ＯＬ"`、`"Cover"` 等）加入黑名單後，重跑 NER 對應實體消失。
- [ ] AC4. 白名單 + dict_tags 既有行為回歸通過（現有測試 + 樣章重跑比對）。
- [ ] AC5. 維護通道可用（CLI 或檔案編輯），持久化於 state，重跑冪等。

## Out of Scope

- 不新增 LLM 自動 blacklist 建議通道（除非主上要求）。
- 不改 glossary 機制。
- 不改 NER 模型/訓練。

## Open Questions

- Q1. blacklist 資料放哪、與 `nlp_dict.manual.json` 三通道關係？（待主上裁示）
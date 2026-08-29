# HanLP NER blacklist — Technical Design

## 邊界與資料流

```
state/<book>/ner_blacklist.csv (surface,note)
  → ledger.load_ner_blacklist()        # DictReader + 校驗 + 去重 sort → set[str] + canonical
  → orchestrator._resolve_ner_dict_state()  # blacklist 併入 dict_identity（sha256 段）
  → runner._inject_ner_blacklist()     # ner task.dict_blacklist = set（fail-fast）
  → hanlp tag_to_span prune            # transformer_ner.py:93-100 命中即移除
```

## 關鍵契約

1. **HanLP 端（實測確認，2026-08-16）**
   - zh MTL `CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH` 的 `ner/msra` task 有 `dict_blacklist` 屬性（`TaggingNamedEntityRecognition`，property setter 存 config）。
   - `delimiter_in_entity` 為空字串 → surface 為連續字串直接比對（"金华" ↔ "金华"，無分隔符問題）。
   - 行為：decode 後 prune，命中實體完全移除（非改 O）；非命中 span 原樣輸出。實測 `{'金华'}` 移除全部金华、`{'浙江'}` 只移除浙江。
   - ja MTL `NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA` 的 ner task 同為 TaggingNamedEntityRecognition（待實作時以同測試確認；若 ja 無此屬性 → 該語言行 fail-fast 錯誤碼區分）。

2. **資料檔**：`state/<book>/ner_blacklist.csv`，欄位 `surface,note`。
   - surface 必填、UTF-8、strip 後非空；note 可空。
   - 空行、重複 surface 忽略；載入後去重 + sort（canonical 穩定）。
   - 檔案不存在 / 空 → 空 set（行為退化為現況，不報錯）。
   - 非法 row（缺 surface、surface 空）→ 校驗錯誤（fail-fast，契約碼）。

3. **dict_identity 併入**：blacklist canonical（sorted surfaces 的 sha256）併入 `_resolve_ner_dict_state` 回傳的 identity（`|blk:{sha256}` 段）。空 blacklist → 不附加段（與現況 byte 相同，既有 sidecar 不失效）。四 consumer（runner / _load_lexical_evidence / _nlp_digest_map / _load_overlay_annotations）共用同一 identity → blacklist 變更自動使 sidecar 失效重跑（冪等）。

4. **注入**：runner 新增 `_inject_ner_blacklist(pipe)`（或併入 `_inject_dict_tags` 簽名擴充），遍歷 `pipe.tasks` 匹配 `ner`/`ner/...`，`task.dict_blacklist = set`；注入失敗 → raise ValueError（fail-fast，與 dict_tags 同契約風格）。空 blacklist → 不注入（byte 一致）。
   - cache key（`_pipe_cache_key` / `_phase_pipe`）已含 dict_identity 段 → blacklist 併入 identity 後自動防跨書污染。

5. **CLI**：不新增命令。CSV 即維護介面（人工編輯，UTF-8）。誤標來源可參考 `ner_candidates.csv`（fix-nlp --list-new 匯出）與 sidecar 目視。

## 相容性 / 回滾

- 無 blacklist 檔案 → 行為與現況 byte 相同（identity 不變、不注入）。
- 回滾 = 移除 CSV 或清空內容 → identity 回到無 blacklist 段。
- 舊 `nlp_dict.manual.json` / corrections 通道不動。

## 測試策略

- unit：`load_ner_blacklist`（正常/空檔/不存在/重複/非法 row/中文字元）。
- unit：identity 併入（空 blacklist 不變、非空附加 `|blk:` 段）。
- unit：`_inject_ner_blacklist`（mock pipe：匹配 ner task、無 ner task、注入失敗）。
- 實測（真模型 zh MTL）：blacklist 命中移除、非命中保留、白名單/dict_tags 共存不衝突。
- 回歸：現有 tests（test_nlp_surface、test_corrections、test_cli）。
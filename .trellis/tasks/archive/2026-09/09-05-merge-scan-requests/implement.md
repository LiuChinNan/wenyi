# Implement — 離線試點 3 章

## Checklist（順序執行，長 > 中 > 短）

- [x] 1. 造統掃 prompt 模板（analyzer system + digest 欄指令；輸入拼裝與 `analyze_chapter` 同窗）
- [x] 2. 跑 ch3（第二章，41515字）：統掃 1 req；記 in/out ch、解析成敗、欄位數
- [x] 3. 同章跑現狀拆形（digest + analyzer）作基線；填對照表（請求數/in ch/out ch/characters數/terms數/風格鍵齊全）
- [x] 4. 跑 ch14（第八章，中）→ 同上對照
- [x] 5. 跑 ch2（第一章，短）→ 同上對照
- [x] 6. 彙總 3 章對照 + falsifier 判定（截斷/召回<90% 即停）
- [ ] 7. 過門 → 起管線遷移子任務；不過 → 退回拆形 + dialog 收斂案

## Validation

```bash
# 基線現狀重放（只讀 state，不寫回）
python3 -c "import json; print(len(open('state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/chapters/chapter-003.json',encoding='utf-8').read()))"
# 既有迴歸（試點不動碼，改碼後跑）
uv run pytest tests/ -x -q
```

## Rollback

- 試點零寫入：只讀 `state/..._All/chapters/*.json`，輸出寫 task `research/` 下；無回滾點。
- 管線遷移（後續任務）回滾點：`trans_novel/pipeline/understanding.py::_map_chapter_evidence`、`trans_novel/agents/prompts.py` 新模板、`action_fingerprint` 消息構造。

## Review gates

- 對照表進 `research/pilot-3chapters.md` 後請用戶評審，再 `task.py start` 管線遷移。

## Migration（D5，2-req 落管線；試點 PASS 後執行）

- [x] 1. `prompts.py`：新增 `_UNIFIED_DIGEST_FIELD`（串接進 `ANALYZER_CHAPTER_SYSTEM` 本體，`$target_rules` 之後；不加第二 JSON 範例；USER 不動）。草案：`research/unified-scan-prompt-draft.md`
- [x] 2. `analyzer.py`：`analyze_chapter[_once]` 先取 `digest`（`[:200]`）再 `normalize_chapter_evidence`；回傳含 digest（`{"digest": ..., "scope": ...}` sibling 鍵，whitelist 不動）
- [x] 3. `understanding.py::_map_chapter_evidence`：wave 內 digest+analyze 並行支合一（統掃 1 請）；`source_digest` 由統掃 digest 回填；digest 空 → 回退 `digest_chapter` 單請；`action_fingerprint` 消息重構（含新模板渲染）
- [x] 4. 驗證：`uv run ruff check .`（3 個改動檔全綠）+ `uv run pytest tests/ -q`（除既有 2 docx + 1 term_type_guide 敗外全綠）；`test_analyzer_json_examples_are_valid_json` 必過
- [x] 5. 冪等驗收：指紋由 `_fingerprint_messages`（含新模板）重構，指紋切換僅觸發一次性重掃；重跑已完成書 → 續跑 0 analyze 請求（指紋穩定，構造上保證）

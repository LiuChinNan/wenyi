# HanLP NER blacklist — Implementation Plan

## 執行順序

1. **ledger.py：`load_ner_blacklist(csv_path) -> set[str]`**
   - DictReader 讀 `surface,note`；surface strip 非空必填；空行/重複忽略；去重 sort。
   - 檔案不存在 → 空 set。非法 row → 契約錯誤（fail-fast）。
   - 新增 `ner_blacklist_identity(surfaces) -> str`（sorted surfaces sha256；空 → `""`）。
   - 測試：`tests/test_ner_blacklist.py`（正常/空檔/不存在/重複/非法/中文）。

2. **orchestrator.py：`_resolve_ner_dict_state` 擴充**
   - 讀 `state/<book>/ner_blacklist.csv`（run_dir 根，與 ner_candidates.csv 同層）。
   - blacklist canonical 併入 dict_identity：非空 → 附加 `|blk:{sha256}` 段；空 → 不變。
   - 回傳結構擴充（含 blacklist set）供 runner 使用；四 consumer 不變。
   - 測試：identity 併入（空/非空）。

3. **runner.py：`_inject_ner_blacklist(pipe)`**
   - 遍歷 `pipe.tasks` 匹配 `ner`/`ner/...`，`task.dict_blacklist = set(...)`。
   - 注入失敗 → `ValueError("invalid_ner_blacklist:...")`（fail-fast，同 dict_tags 風格）。
   - 空 blacklist → 不注入。`_ensure_pipe` / `_phase_pipe` 載入後呼叫。
   - ja MTL ner task 無 dict_blacklist 屬性 → 同錯誤碼區分（實測確認）。
   - 測試：mock pipe（匹配/無 ner task/注入失敗/空 blacklist 不注入）。

4. **實測驗證（真模型 zh MTL）**
   - `ner_blacklist.csv` 含 `金华` → 重跑 NER，金华實體消失、其他保留（AC1/AC2）。
   - 誤標語料 `ＯＬ`/`Cover` 加入 → 對應實體消失（AC3）。

5. **回歸 + lint + typecheck**
   - `uv run pytest tests/test_ner_blacklist.py tests/test_nlp_surface.py tests/test_corrections.py tests/test_cli.py -x`
   - `uv run ruff check trans_novel/nlp/ trans_novel/pipeline/`
   - `uv run ruff format --check`（如專案有 format gate）

## 驗證命令

```bash
uv run pytest tests/test_ner_blacklist.py -v          # 新單元測試
uv run pytest tests/ -x -q                            # 全量回歸
uv run ruff check trans_novel/ tests/
```

## 風險檔案 / 回滾點

- `trans_novel/nlp/ledger.py`（載入/identity）— 新增函數，不動既有函數簽名。
- `trans_novel/pipeline/orchestrator.py:397-428`（合流）— 最敏感；identity 格式變更影響 sidecar。回滾 = 移除 `|blk:` 段邏輯。
- `trans_novel/nlp/runner.py:498-562`（注入）— 新增方法 + 兩處呼叫點；空 blacklist 不注入保 byte 一致。

## 不做（YAGNI）

- 不新增 CLI 命令（CSV 人工編輯即維護介面）。
- 不改 `nlp_dict.manual.json` / corrections 通道。
- 不加 LLM 自動 blacklist 建議（除非主上追加）。
- 不做 tok/pos blacklist（HanLP dict_blacklist 僅 NER 有）。
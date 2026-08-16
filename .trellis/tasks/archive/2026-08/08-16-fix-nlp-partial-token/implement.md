# Implement: fix-nlp partial token 錨定

> 依 design.md v2（oracle 審查後修訂）。執行順序 = 依賴序；每步完成跑對應驗證。

## 修改點清單（依賴序）

### Step 1: `trans_novel/nlp/refine.py` — `segment_surface_spans` 放寬保真 + surface_offset

- [ ] 移除 `"".join(tok) != source → []` 嚴格守則
- [ ] 對每個 `source.find(surface)` 出現：用 join 的 token offsets 映射 → start_tok/end_tok
- [ ] 座標保守契約：`source[:surface_end] == joined[:surface_end]` 才接受；不符跳過該出現
- [ ] span 增加 `surface_offset`（surface 在 `"".join(window)` 內的起始偏移）
- [ ] 驗證：join==source 既有案例（型態 1-4）offset/window 不變

**驗證**：`uv run pytest tests/test_nlp_surface.py -q`（既有測試須全綠；`test_join_mismatch_returns_empty` 改為「可對齊 mismatch 成功、不可對齊安全跳過」兩類）

### Step 2: `trans_novel/nlp/refine.py` — `collect_surface_variants` 型態 key

- [ ] key 改為 `(tuple(window), surface_offset)`
- [ ] variant 回傳帶 `surface_offset`
- [ ] 驗證：`tests/test_nlp_surface.py` TestCollectSurfaceVariants 更新 + 新增 partial 案例

### Step 3: `trans_novel/nlp/refine.py` — `locate_surface_occurrence` 渲染端

- [ ] 簽名加 `surface_offset: int | None = None`
- [ ] surface_offset 為 None（完整 token entry）：維持既有行為（tokens-form guard + join 保真 + source 驗證）
- [ ] surface_offset 非 None（render-only）：直接對 source 找第 occurrence 次 surface（不依賴 sidecar tokenization），驗證 `source[abs_off:...] == surface`

**驗證**：`tests/test_nlp_surface.py` TestLocateSurfaceOccurrence 更新 + 新增 partial 案例

### Step 4: `trans_novel/nlp/ledger.py` — 驗證器 + dict_tags 過濾

- [ ] `_validate_manual_ner_item`：加 `surface_offset` 可選欄位校驗（int ≥ 0、排除 bool、`"".join(tokens)[off:off+len(surface)] == surface`）
- [ ] `ner_dict_tags_for_hanlp`（或 `resolve_ner_dict_state`）：過濾帶 `surface_offset` 的 manual ner 條目（render-only，不進 HanLP dict_tags）
- [ ] `MANUAL_DICT_FILE` 相關載入路徑向後相容（無 surface_offset 舊條目正常）

**驗證**：`uv run pytest tests/test_nlp_ner_dict_tags.py -q`

### Step 5: `trans_novel/cli.py` — `_fix_nlp_ner` 寫入端

- [ ] `by_key` 改為 `(tuple(tokens), surface_offset)`（entry identity 統一，collect/CLI/entry 共用）
- [ ] entry 組裝加 `surface_offset`（僅 partial 型態）
- [ ] 衝突判定沿用 manual-over-generated

**驗證**：`uv run pytest tests/test_cli.py -q`；`uv run trans-novel fix-nlp <book> --idx 1/7/2 --to 与野莉々子 --tag PERSON:FEMALE` 成功

### Step 6: `trans_novel/cli.py` — `_apply_nlp_impl` 渲染端

- [ ] `locate_surface_occurrence` 呼叫傳 `surface_offset`（entry 有則傳）
- [ ] 驗證：`uv run trans-novel apply-nlp <book>` 後 chapter.json source_annotated 含 `<PERSON:FEMALE>与野莉々子</PERSON:FEMALE>`，source 未覆寫

### Step 7: 測試補齊

- [ ] `tests/test_nlp_surface.py`：精確 fixture（エピローグ標題）+ 前方 mismatch fixture（`XfooY`）+ 同窗口雙 occurrence + schema 拒絕案例
- [ ] `tests/test_nlp_ner_dict_tags.py`：partial entry 不進 dict_tags
- [ ] 全量：`uv run pytest tests/test_nlp_surface.py tests/test_nlp_ner_dict_tags.py tests/test_cli.py tests/test_corrections.py tests/test_nlp.py -q`

## 驗收指令（AC 對應）

```bash
# 1. 單元測試
uv run pytest tests/test_nlp_surface.py tests/test_nlp_ner_dict_tags.py tests/test_cli.py tests/test_corrections.py tests/test_nlp.py -q

# 2. fix-nlp 錨定（與野莉々子 + 柊木静音）
uv run trans-novel fix-nlp "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下" --idx 1/7/2 --to 与野莉々子 --tag PERSON:FEMALE
uv run trans-novel fix-nlp "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下" --idx 1/6/2 --to 柊木静音 --tag PERSON:FEMALE

# 3. apply-nlp 渲染 + 檢查 source_annotated
uv run trans-novel apply-nlp "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下"
# 檢查 chapters/ch1.json segments[].source_annotated 含 <PERSON:FEMALE>与野莉々子</PERSON:FEMALE>，source 未覆寫

# 4. ruff
uv run ruff check trans_novel/nlp/refine.py trans_novel/nlp/ledger.py trans_novel/cli.py tests/test_nlp_surface.py tests/test_nlp_ner_dict_tags.py
```

## 回滾點

- Step 1-3 失敗：`git checkout -- trans_novel/nlp/refine.py`（先備份）
- Step 4-5 失敗：`git checkout -- trans_novel/nlp/ledger.py trans_novel/cli.py`
- 全部完成前不 commit；manual dict 已寫入的條目（与野/莉々子/柊木/静音/ＯＬ）是本次測試產物，非程式碼，不影響回滾

## 不做（YAGNI）

- 不引入全域 sequence alignment（無此類真實語料）
- 不改 HanLP runner / sidecar 寫入路徑
- 不改 corrections 通道（_build_entry/_from_matches）
- 不新增 partial 維度（surface_offset 已是最小粒度）

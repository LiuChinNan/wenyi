# fix-nlp 支援 partial token begin/end 錨定（エピローグ標題 full name 錯切）

## Goal

讓 `fix-nlp --to <surface> --tag <label>` 能錨定「HanLP tok 錯切導致 `join(tok) != source`」的段——具體案例：エピローグ標題段 `【エピローグ　与野莉々子ルート】` 被切為 `['【','エピローグ','\u3000与','野莉々','子ルー','ト']`（缺結尾 `】`、`ルート` 切碎），`segment_surface_spans` 保真守則 `"".join(tok) == source` 不成立 → 回傳 [] → `fix-nlp` 錨定失敗、`apply-nlp` 渲染不出來。

主上定案（2026-08-16）：**partial token begin/end**——surface 的 minimal covering window 允許從 token 中間開始/結束（surface 不必對齊 token 邊界），並放寬保真守則為「source 包含 surface 且窗口 token join 包含 surface」。

## Requirements

1. `segment_surface_spans` 放寬保真守則：`"".join(tok) == source` 嚴格相等 → 改為「`surface in source` 且 minimal covering token 窗口的 join 涵蓋 surface」。錯切段（join ≠ source 但 surface 存在）也必須回傳 span。
2. span 需攜帶 **partial 資訊**：surface 在窗口首/末 token 內的字元偏移（begin offset / end offset），讓消費端知道 surface 只涵蓋 token 的一部分。
3. `collect_surface_variants` 型態分組 key 需區分 partial 差異：同 token 序列但不同 partial 偏移 → 不同型態（避免 `\u3000与` 的 partial `与` 與其他型態混淆）。
4. `locate_surface_occurrence`（apply-nlp 渲染端）支援 partial：abs_off 計算依 partial 偏移，驗證 `source[abs_off:abs_off+len(surface)] == surface`。
5. `bmeso_tags_for_surface` 對 partial 窗口的 tag 語義：width 依窗口 token 數（不因 partial 改變 BMESO 結構）。
6. manual dict 條目格式向後相容：既有條目（無 partial 欄位）行為不變；新條目帶 partial 資訊。
7. 既有測試（`tests/test_nlp_surface.py` 等）不得回歸——真書 ch4 型態 1-4 的 join==source 案例行為保持。

## Acceptance Criteria

- [ ] 對エピローグ標題段 `['【','エピローグ','\u3000与','野莉々','子ルー','ト']` / source `【エピローグ　与野莉々子ルート】`，`segment_surface_spans(..., "与野莉々子")` 回傳 1 個 span，window 含 partial 偏移（begin 落在 `\u3000与` 的 `与`、end 落在 `子ルー` 的 `子`）。
- [ ] `fix-nlp --idx 1/7/2 --to 与野莉々子 --tag PERSON:FEMALE` 成功寫入 manual dict（含エピローグ標題型態）。
- [ ] `柊木静音` 同理可錨定（`--idx 1/6/2` 或等效）。
- [ ] `apply-nlp` 渲染エピローグ標題段：`source_annotated` 含 `<PERSON:FEMALE>与野莉々子</PERSON:FEMALE>`，且 `source` 未被覆寫。
- [ ] `tests/test_nlp_surface.py` 全綠（含既有 join==source 案例 + 新增 partial 案例）。
- [ ] `uv run pytest tests/test_nlp_surface.py tests/test_nlp_ner_dict_tags.py tests/test_cli.py -q` 通過。

## Notes

- 觸發案例：`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下/nlp/ch1.nlp.json` seg6/seg7（エピローグ標題）。
- 已設成功：`与野`/`莉々子`/`柊木`/`静音`/`ＯＬ`（last/first name + ＯＬ，共 57+7 型態）——full name 是剩餘缺口。
- sidecar 只讀契約：寫入者僅 HanLP runner；本任務**不改 sidecar 寫入路徑**，只改 surface 定位/渲染的消費端。

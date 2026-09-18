# design — speaker全null根因與修復邊界

## 邊界

- 讀：`trans_novel/pipeline/understanding.py:535-617 (_prefill_dialog)`、`trans_novel/agents/dialog_attribution.py:1-413`、`trans_novel/agents/prompts.py:1203-1214,1353+`、`trans_novel/cli.py:1267-1350`。
- 寫：僅根因所在一處（候選判定 / 白名單 / 回包處理 / prefill 指紋跳過四選一）。不碰 glossary/analyzer/polish。
- 凍結：形狀口徑（候選段才寫 key；non_dialog 清 key；confirmed/mixed 跳過；`speaker=None+conf0+unresolved` 為 LLM失敗回退）。

## 資料流

`analysis.characters` → `select_chapter_characters` 過濾 → `dialog_fingerprint(eff+char_sig)` 門控 → `attribute_chapter(ch, filtered, digest, synopsis)` → 按 budget+40 段打包 → `_is_candidate(source, src==ja)` 過濾 → LLM `dialog_attribution_user` → `llm_map` + `non_dialog` → 白名單校驗 → 寫 `seg.meta[speaker/conf/status]` → `save_chapter`。

## 候選根因（需實測證偽，不空想）

1. **角色表空/過濾空**：`analysis.characters=[]` 或 `select_chapter_characters` 全濾掉 → 白名單空？注意空 whitelist 現行碼不擋（`if whitelist and...`），故空表不致全null，需驗證。
2. **候選判定錯殺**：`src!=ja` 或引號正則未命中真對話（半形 `"`、ー會話線、全形空白起行）→ 候選集小/偏，LLM 判非對話或回 null。驗：統計候選段數 vs 有引號段數。
3. **LLM 全失敗回退**：`_ask_attributions` 吃例外/截斷回 `[],set()` → `llm_map` 空 → 全段走 `else: unresolved`。驗：usage/log 有無 `dialog_prefill auto=0`、`dialog_truncation_unrecoverable`、`dialog_preflight_abort`。
4. **白名單誤殺**：LLM 回真名但不在 source/aliases（含大小寫/空白/別名缺失）→ 置 None。驗：抓一批回包原文 vs whitelist。
5. **指紋跳過假冪等**：`stored_fp==fp and 無auto/unresolved` → continue；若舊全null態被當完成態鎖死，重跑永不進 LLM。驗：`dialog_fingerprint` 存在且 needs_rerun 判斷是否漏 `speaker is None` 段。
6. **reduce/dialog 時序**：reduce 先於 dialog，若 characters 在 reduce 被清空/覆寫，dialog 讀空表。驗：`analysis.json characters` 現值。

## 取捨

- `geju` 開框：允許懷疑候選正則、src 閘、白名單三處任一為錯，但只取實測命中者修。
- `goudi` 落地：最小 proof = 單章（選有引號密度最高章）重跑 `attribute_chapter` 抓回包；不成則停，不擴大重構。
- 不做：prompt 模板大改、候選正則放寬到 en/zh、white-list 移除、白名單外 speaker 放行。

## 相容/回滾

- 相容：輸出形狀不變；舊 `None/unresolved` 段可被重算收斂（auto 段重跑語意）。
- 回滾：單 commit；重跑前備 `state/<book>/chapters/*.json` 時間戳拷貝；失敗則還原 + 清 `dialog_fingerprint`？不，還原即夠。

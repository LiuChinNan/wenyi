# implement — punct-boundary-classifier（direct change）

## Checklist（順序執行）

1. `span_hits`：跳過 `『』` span；`「」` span 內按 `STRONG_TERM` 切句，命中改為 `(display, span_idx, sent_idx, off)` 內部元組（對外回傳保持三元，句序只進 `ordered_pairs`？否——直接改 `span_hits` 回傳四元會破既有測試；定案：`span_hits` 內部切句，`ordered_pairs` 簽名改為同時接受三元（舊）與四元（新）？不。最簡：`span_hits` 仍回三元，但跨 `STRONG_TERM` 的候選對在 `ordered_pairs` 內用 span 文本重判。為免重掃，`span_hits` 回傳四元並同步更新既有測試的解包點——測試全倉 grep `span_hits` 僅兩處，改動可數。）
2. `ordered_pairs`：僅同 `span_idx` 且同 `sent_idx` 配對；同名連續去重保留。
3. `rules_to_regex_dump`：pair 渲染改 `[^」』。！？]*?`。
4. 測試：新增 `ordered_pairs(span_hits("「はあ」「そうだろ」"))==[]`；`ch11:393/ch12:9/ch4:79` 真實段零跨 span pair；純 `『はあ、そうだろ』` 非授權（`is_direct_quote==False` 已成立，補斷言鎖死）。
5. 對帳：同一語料跑基線→改後四態轉移 + 逐角色增益，存 `research/recheck-09-26.md`；若增益仍全屬單人，執行 stop rule（停家族，不宣稱達成）。
6. PUCT：`_PUCT_TERM_CORE` 唯一字面＋組合常數＋`_expand_punct()`（進 `__all__`）；final 家族改 `$SPAN_TAIL` 模板；choke points 全展開。
7. Dump：巢狀＋`__punct__`＋`$` 形；`TestVoiceRulesDump` 同步＋roundtrip 斷言；既有解包點同步。
8. grep 斷言標點字面單一來源；重跑 ruff/pytest＋四態對帳（預期與 R4 改後一致，matcher 零變）。
9. Harness（research lane）：寫隻讀腳本＋跑＋`recheck-per-chapter.md`；STATE_UNTOUCHED；口徑＝產品。
10. 文件收斂（implement lane）：09-26 prd R3 例外註記；`speech-web.md` §9/§10 DEPRECATED＋`$` 註記；09-25 prd、`speech_web.py` 不碰。

## Validation

- `uv run ruff check .` 全綠
- `uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` 全綠
- 章節 JSON / manifest / events 位元不變（除批准的 `voice_rules.json` 重建）

## Risky files / rollback

- 高危：`trans_novel/agents/voice_classifier.py:359-405`（`span_hits`/`ordered_pairs`）、`tests/test_voice_classifier.py` 解包點。
- 回滾：單 commit revert；對帳報表留檔。

## Follow-up before start

- `implement.jsonl` / `check.jsonl` 各 ≥1 實條目（seed 不算）。
- 用戶審查本 `prd/design/implement` 三件後才 `task.py start`。

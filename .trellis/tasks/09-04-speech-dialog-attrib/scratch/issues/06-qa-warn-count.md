# 06: QA 告警計數（REWORK speech_mismatch→pragmatics_mismatch）

**What to build:** QA 輸出 `pragmatics_mismatch` 計數（target_voice 規約違規段數），exit 0，不阻斷管線，供後續決定是否升級阻斷。

**Blocked by:** 04 (translator 語音鎖；計數口徑對標同一 target_voice SSOT）.

**Status:** ready-for-agent

- [ ] 計數準（串味段全命中，乾淨段零誤報；unresolved/mixed 段不計入）
- [ ] exit 0，管線不阻斷
- [ ] 既有 `tests/test_speech_qa.py` 按新口徑重寫（只改既有迴歸斷言，不新增 prompt 單元測試）

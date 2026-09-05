# 04: translator 語音鎖（REWORK speech→pragmatics target_voice）

**What to build:** translation batch 攜 characters.pragmatics＋各 seg `meta.speaker`，prompt 用 target language `target_voice` 重生成語氣；unresolved/mixed 段只用書級預設語域。換掉角色 pragmatics 即有可觀測差異。

**Blocked by:** 01 (analyzer 吐 pragmatics), 02 (dialog AI 預填；保留已實作，不重做）.

**Status:** done (tre-1: translator pragmatics lock tests + wiring verified; 33 analyzer/translator tests passed, ruff clean)

- [x] 与野≠柊木可觀測區分（target_voice 規約驅動，非 source echo）
- [x] OL 丁寧不串味（target_voice 禁用詞/偏好生效）
- [x] unresolved/mixed 段不套角色強規則（只用預設語域）
- [x] 既有 `tests/test_translator_nlp.py` 迴歸不斷（prompt 只靠既有 byte-identical/子串斷言守衛，不新增 prompt 單元測試）

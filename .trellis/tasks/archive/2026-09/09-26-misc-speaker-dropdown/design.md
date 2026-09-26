# Design — MISC speaker

## 邊界

- 前端：`SpeakerCombobox.tsx`（options 尾加虛擬項）、`FilterBar.tsx`（speakerOptions 尾加）、`types.ts`（可選常數）。
- 後端：`speech_web.py`（`MISC_SPEAKER="MISC"` 常數 + assign/confirm 放行）。
- 不碰：`dialog_attribution.py`、`RuleSuggestion`、`CharacterInspector`、prompt 模板、roster 構建。
- 例外（09-26 追修：MISC 洩漏進 `voice_rules.json`）：`voice_classifier.py` 只加排除守衛——`MISC_SPEAKER` 常數 SSOT 歸此層（`speech_web.py` 反向 import）、`build_voice_rules`/`build_ordered_pair_rules` 跳過 MISC 引文、`_top_speakers`/pair overlay 排除 MISC；dump 寫前再 `pop` 一次。零新 cue、不動匹配語義。

## 契約

- 常數：前後端各一處 `MISC = "MISC"`；前端顯示 `MISC（雜角）`，寫入值恆 `MISC`。
- 前端 options：`[...roster.map(...), {label: MISC_LABEL, value: MISC}]`；`speakerDisplayLabel("MISC", roster)` 回 MISC_LABEL（roster 無此 source 時不回退原字串歧義）。
- 過濾：既有 `label.includes(query)` 自然支援 MISC 搜尋；編號按過濾後重編，MISC 可被 1-9 快選（沿現有契約）。
- Filter：`speakerOptions` 同加 MISC；`matchesFilters` 既有 `m.speaker === filters.speaker` 零改即命中。
- 後端：
  - `_roster_sources()` 併入 `MISC`（或 assign 處特判二選一，推前者一處收斂）。
  - `_resolve_canonical("MISC", roster)` 首行回 `MISC`（confirm 路徑）。
  - assign 校驗 `speaker not in sources` 因 sources 已含 MISC 而通過；strip 後比較。
- 與旁白互斥：MISC 走 assign，narration 走既有 strip-meta 路徑，零交叉。

## Tradeoff

- 虛擬 vs 真角色：虛擬零遷移、零 glossary 污染；代價是前後端各一常數需同步（接受，單字串）。
- 置尾 vs 置頂：置尾防誤點，搜尋仍可達；接受多按幾下方向鍵成本。

## 相容

- 舊章無 MISC 段：下拉多一項而已，revision 計算不變（roster 未變）。
- 已有 `speaker=MISC` 段（手動寫入後）：confirm 重確認經 `_resolve_canonical` 放行，不報錯。

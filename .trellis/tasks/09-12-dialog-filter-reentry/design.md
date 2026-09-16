# Design：understand dialog 接線 chapter_character_index 與指紋 re-entry

## 邊界與契約
- **SSOT 函式（只 import，不改）**：
  - `agents/char_index.py:120` `chapter_character_index(characters, *, speakers, annotated_texts, chapter_text)` → 書級子集。
  - `pipeline/understanding.py:88` `action_fingerprint(input_text, messages, profile)` → MD5 戳記。
- **唯一改動檔**：`pipeline/understanding.py` 的 `_prefill_dialog`（`:530-554`）。
- **不改**：`extract`、`reduce`、`attribute_chapter`、`char_index.py`、CLI。

## 資料流（改後）
```
_for each chapter ch:
  characters = analysis.get("characters") or []
  ch_annotated = [s.annotated_or_empty() for s in ch.text_segments]   # X-NER 載體
  ch_text      = "\n".join(s.source...) + "\n" + "\n".join(ch_annotated)
  ch_speakers  = [s.meta.get("speaker") for s in ch.text_segments]
  filtered = chapter_character_index(characters, speakers=ch_speakers,
                                     annotated_texts=ch_annotated, chapter_text=ch_text)
  # fallback（照搬 translation.py:302-307）
  if not filtered:      log_event("chapter_char_index_empty_fallback", chapter=ci); filtered = characters
  elif len(filtered) <= 3: log_event("chapter_char_index_small_passthrough", chapter=ci, count=len(filtered)); filtered = characters
  # 指紋（re-entry）
  canon = store.load_canonical()
  canon_hash = md5(json.dumps(canon, sort_keys=True, ensure_ascii=False))
  dialog_input = "\n".join(s.eff for s in ch.text_segments) + f"\n#canonical:{canon_hash}"
  dialog_fp = action_fingerprint(dialog_input, _dialog_fingerprint_messages(ch, filtered), _analyzer_profile(runtime))
  # 章級閘（取代原 status-only 閘）
  stored_fp = ch.meta.get("dialog_fingerprint")
  if stored_fp == dialog_fp and all(seg.meta.get("status")=="confirmed" for seg in ch.text_segments):
      continue   # 指紋未變且全鎖定 → 跳過
  attributions = dialog_attributor.attribute_chapter(ch, filtered)   # 內部跳過 confirmed/mixed
  ch.meta["dialog_fingerprint"] = dialog_fp
  store.save_chapter(ch)
```

## re-entry 閘語意（關鍵）
- 原閘（`:553`）：`any(status in (auto,confirmed)) → skip` → **永不在 source_annotated 變後重跑**。
- 新閘：指紋驅動。
  - 指紋含 `eff` + `canonical` hash → `nlp-fix fix` 改任一即指紋變 → 觸發重跑。
  - 指紋未變：仍跳過（冪等），除非有非 confirmed 段需補（全 confirmed 才整章跳）。
  - `attribute_chapter` 內部 `confirmed/mixed` 守衛（`:185`）保證人工鎖定段不被覆寫——雙重保險。
- 這比「清 status」hack 更一致：與 extract 用同一 `action_fingerprint` 機制，且不清除任何 state。

## canonical hash 為何摺入指紋
- dialog 白名單來自 `analysis.get("characters")`，由 reduce 重建。
- 若用戶只跑 `--dialog` 不跑 `--reduce`，analysis 角色可能滯後 canonical；指紋含 `canonical.json` 內容 hash 強制重跑，但白名單來源仍是當下 `analysis`。
- **caveat**：本 task 假定用戶跑完整 `understand`（預設 extract+dialog+reduce），reduce 先刷新 analysis。不在本 task 範圍內強制 `--reduce`；若需保證，另開 task 讓 dialog 直接讀 canonical 派生角色。

## 風險與回滾
- 風險：過濾過嚴漏說話人 → 由 fallback（空/≤3→全量）緩解；且白名單僅為提示，LLM 仍可回任何名（`:242` 校驗失敗僅置 None，非硬拒）。
- 回滾：本 task 改動集中於 `_prefill_dialog` 一函式 + 新增 `dialog_fingerprint` 欄位（舊章無此欄 → `stored_fp is None` → 視為需跑，向後相容）。回滾只需還原該函式。

## 相容性
- 舊 state（無 `dialog_fingerprint`）：`stored_fp is None != dialog_fp` → 整章重跑（與現況首次跑一致），不破壞續跑。
- `segment.meta.status` 語意不變（auto/confirmed/unresolved/mixed 保留）。

# translator-rich-dedup design

## 架構與邊界

- 新增純函數模組 `trans_novel/agents/char_index.py`：`chapter_character_index(characters, *, speakers, annotated_texts, chapter_text) -> list[dict]`。
  章索引是書級 characters 的**子集過濾**，永不創造新角色（analysis.json 是權威）。
- 改動只走 translator 路徑：`pipeline/translation.py`（章級）+ `agents/translator.py`（批級）。
  章級邏輯收斂在 `TranslationService._chapter_char_index`（check 落地的 seam，純代碼搬移，
  供調用方層確定性單測）。
  `render_pragmatics_lock` 共用函數**不改簽名不改行為**；reviewer/polisher 調用點不動。
  （check 二輪補充：`render_pragmatics_lock` 新增 keyword-only `note_once: bool = False`，
  預設 False = reviewer/polisher 既有行為 byte 不變；translator 傳 `note_once=True` 實現
  R5 note 唯一性——同一說話人跨段 note 只注首段一次。）
- `analyzer.style_brief` 加可選參數 `include_note: bool = True`（預設保持舊行為，全倉 byte-identical）；
  translator 章 style 渲染傳 `False`。

## 資料流

```
analysis.characters（書級）
  → chapter_character_index（四信號併集，章級；空→書級回退+事件；count≤3→全量直通+事件）
  → chapter_style = style_brief({**analysis, characters: idx}, include_note=False)
  → process_batch(style=chapter_style, characters=idx)
      → _call_batch 內再分兩套：
          style 區：章索引全員身份短行（已在 chapter_style 內）
          lock/rich 區：idx ∩ 當批實際送入 speaker 集（translated_speakers 口徑，
            與 translator.py:208-226 一致；逐段 fallback 沿用同規則）
```

## 四信號契約（R0）

任一命中即入索引（大小寫/全半形經正規化；未知名忽略）：

1. `meta.speaker`：白名單口徑 source + aliases（`dialog_attribution.py:49-59`）。
2. `<X-NER …>`：解析 `alias-to` 屬性值 + 標籤內層 surface 文本，對 source/target/aliases 歸一匹配。
3. 章文本 grep 角色名：source/target 正規化子串命中（`source` + `target` 皆試）。
4. 章文本 grep 別名：aliases 正規化子串命中（複用 `terms_in` 跳 provisional 精神——角色無
   provisional 態，只取確定性命中；`store.py:1148-1168` 為口徑參照）。

章文本 = 本章全部 `source` 拼接 + `annotated_or_empty()` 拼接（X-NER 表面形在 annotated 內）。

## 永不空 + 小集合直通（R1）

- `chapter_character_index` 回傳空 → 調用方回退書級 `characters` 全量 + `store.log_event(
  "chapter_char_index_empty_fallback", chapter=ci)`。守衛（check 修訂）：**書級 characters
  非空時**回退後仍空即 `ValueError` 報錯不靜默（translation.py）；書級本無 characters 的書
  不受影響（`characters=[]` 是唯一真值，不報錯）。
- 空索引是異常信號（章無任何角色痕跡），回退保證翻譯不退化為無語用態。
- 過濾後 `count ≤ 3` → 直通書級全量 + `store.log_event(
  "chapter_char_index_small_passthrough", chapter=ci, count=N)`：小集合省 token 有限，
  直通保上下文，兼避小樣本誤殺。

## 去重（R2–R5）

- 索引外：style/lock/rich 全不注。
- 索引內非當批說話人：style 身份短行 `target(source)`，無 gender/note；rich 不注；
  lock  profiles 不列（傳預過濾 list 給共用 renderer，自然只列入選者）。
- 索引內當批說話人（status 非 unresolved/mixed）：rich（`analyzer.render_character_rich_brief(
  include_note=False, header="【說話人角色檔（rich）】")`，8 欄去 note；check 落地，
  rich_bible_brief 委託同一 renderer 保 SSOT）+ pragmatics_lock（含 `｜note:` 唯一一次）；
  兩區塊串接進 `$pragmatics_lock` 佔位（零模板改動，皆空 → 空串 byte 相容）。
- 批級 lock/rich 入選條件（check 落地）：`idx ∩ 當批 speaker` 且該角色存在任一
  「speaker 命中 + status 非 unresolved/mixed」段；無當批說話人 → lock/rich 全空。
- 匹配口徑（check 裁定）：speaker/鍵匹配一律 NFKC + casefold（`char_index.normalize_text`
  SSOT）；speaker 值由 dialog_attribution 對同一白名單字面命中產生，正規化匹配只會是
  字面匹配的超集，不引入實際誤配；`_character_note` note 查找仍字面相等不動。
- `note`：style 全去、rich 不帶、只留命中段 lock 行。
- `_pragmatics_field_text` 未知前綴語意不動；`_character_note` 字面相等口徑不動。

## 相容與回滾

- 相容：`style_brief` 預設 `True`，其餘 6 處調用點（preparation/polish/review/understanding）
  行為不變；共用 lock renderer 不動；舊 state 照跑（只影響新跑 prompt 內容）。
- 回滾：刪 `char_index.py` + 還原 translation.py 章調用 + translator 批過濾 + style_brief
  參數（純刪除，無 schema/落盤變更）。風險檔：`pipeline/translation.py`、
  `agents/translator.py`、`agents/analyzer.py`（可選參數一行）。

## 取捨

- 章級索引而非批級：旁白/敘事段無 speaker，但 X-NER/名 grep 能留住本章角色身份行；
  批級再做 speaker 強過濾，兩層各管一件事。
- 子集不過擴張：X-NER 未知名不建新角色（建新是 analyzer/extractor 職責），防捏造。
- 不碰 reviewer/polisher：三 consumer 共享 renderer，translator 只做調用側預過濾，
  零跨階段回歸面。

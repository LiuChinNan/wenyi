# design.md — Dialog attribution maximal-context payload（D1–D4）

> 對應 PRD：`.trellis/tasks/09-16-speaker-voiceprint-prd/prd.md`（R1–R6 + AC）。
> 狀態：planning；實作前須經用戶 review + `task.py start`。

## Why（為什麼做）

- 現行歸屬只傳角色名串（`dialog_attribution.py:109-112`），X-NER attrs 雖隨 `eff` 隱式進 prompt 卻無可執行契約（`prompts.py:1127-1141`）。
- 用戶硬指令：X-NER 屬性必消費（D1）、角色 FULL（去視覺）必傳（D2）、舉證倒置（D3）、章梗概+書綜述必傳（D4）。
- 實測 X-NER 真實 schema 為 `type/gender/extra/alias-to`（`nlp/refine.py:62`，`nlp/apply.py:93-105` 渲染；空屬性省略）——`prompts.py:93-102` 的 `INLINE_ANNOTATION_RULE` 只寫 `type/extra`，已落後渲染端（翻譯器側問題，本任務不修，歸屬側按實際屬性原樣消費）。

## What（要改什麼）

僅兩個檔案（+ 調用方穿線，見 `[VERIFY]`）：

1. `trans_novel/agents/dialog_attribution.py`
   - `_ask_attributions`：`chars_text` 名串改為結構化 roster block（14-key-minus-visual，見下）；新增 per-batch X-NER attrs block（與 `char_index.py:27-30,74` 同形解析 `alias-to` + surface）；新增 preflight 量測 + split-only overflow（R5）。
   - `attribute_chapter` 簽名可能需加 `digest/synopsis` 入參（`[VERIFY]`：先查調用方 `pipeline/understanding.py` 現行傳參再定；digest 來源 `chapter.meta["source_digest"]`（`synopsis.py:3-5`），綜述來源 `analysis["book_synopsis"]`）。
2. `trans_novel/agents/prompts.py`
   - `DIALOG_ATTRIBUTION_SYSTEM`：加 X-NER attrs 契約（attrs 是身份證據；`alias-to`/surface 連向 roster；缺失即缺失，不補 null；輸出仍只許 canonical `source`）。system 保持全靜態（快取約定 `prompts.py:7-12`），禁放批變量。
   - `DIALOG_ATTRIBUTION_USER`：按「靜態→動態」排序：角色表（章級恆定）→ 章梗概+書綜述（章/書級恆定）→ 本批文本（raw `eff` 不動）→ X-NER attrs block（批變）→ 待判定段號。persona 身份句就地改，不前置（§3）。
   - JSON 示例花括號內只放欄位，指令文本放收尾 `}` 之後（§9）。

Roster 單條形狀（`illustrate_reference` 唯一切除；其餘全留，D3）：

```json
{"source": "canonical", "target": "…", "reading": "…", "aliases": [],
 "gender": "…", "human": "…", "age": "…", "note": "…",
 "pragmatics": {"tenor": "…", "deixis": "…", "stance": "…", "act": "…",
   "modality": "…", "register": "…", "target_voice": "…"},
 "sexual_excitation_cues": "…", "sexual_inhibition_cues": "…",
 "sexual_desire_and_arousal": {}, "first_chapter": 0}
```

X-NER block 形狀（attrs 原樣，禁硬編碼白名單）：

```json
{"index": 257, "entities": [{"surface": "静音さん",
  "attrs": {"type": "PERSON/honorific_form", "gender": "女", "alias-to": "柊木静音"}}]}
```

## 不做什麼

- Host 寫入語義不動：speaker-key 形狀契約全部保留（候選門控、白名單集合、conf≥0.7、non_dialog 跳寫+清鍵、confirmed/mixed 跳過；見 spec `prompts-conventions.md` §11）。
- 輸出契約不動：`{"attributions":[...],"non_dialog":[...],"complete":true}`；`complete_json` 路徑不動。
- 下游不動：translator `pragmatics_lock`、`speech_qa`、`char_index`（輸出仍 canonical `source`）。
- `src != "ja"` 休眠閘不動；`INLINE_ANNOTATION_RULE` 翻譯器側落後不修。
- 不為 prompt 模板新增專門單元測試（調度硬約束；靠 §11 既有迴歸測試守衛）。確定性邏輯（roster 序列化、X-NER 解析、切分）照常寫測試。

## Data flow

```
analysis.json characters（FULL）→ roster builder（去 illustrate_reference）
chapter.meta[source_digest] + analysis[book_synopsis] → 章級上下文
seg.eff（含 X-NER）→ batch_text（不動） + X-NER attrs block（同形解析）
→ _ask_attributions → 既有寫回/白名單/非對話過濾（不動）
```

## Two-pass 行為（與 09-12 指紋re-entry 協同）

- 首跑無 X-NER：`_xner_block` 回「無 X-NER 標註」（`dialog_attribution.py:149-150`），模板照常渲染；roster 來自章級過濾後角色表（`_prefill_dialog` 傳 `filtered`，`understanding.py:594-596`），非全書表。
- 二跑重算：eff（手補 X-NER）或角色表（alias 修正）任一變 → 指紋變 → 重跑；auto 可覆寫，confirmed/mixed 不碰。
- 不為首跑錯 alias 加保守分支（空想錯誤不參與決策；待 Pass-1 wrong-auto 實例再議）。

## Tradeoffs

- 最壞 +~16.6k chars/批（sample 實測；字元≠token，R5 實測為準）。
- 快取：system 靜態 preserved；user 隨章/批變（預期代價）。
- 輸出側不受影響（max_tokens=2000 + 對半拆重試保留，見 `error-handling.md` 截斷契約）。

## Rollback

- Prompt-only 回退：模板 + roster builder 還原即回 A；host 寫路徑未碰，舊 state 形狀不受影響。
- A/B fail-stop：B 未過門即 revert B 改動，不自動留 A 以外的第三態；回報用戶待放寬指令（PRD AC）。

## Verify（對 PRD AC 映射）

- B payload 定義完備 → 本 design §What 兩形狀 + 排序。
- 指標/門限 → implement.md A/B 程序。
- fail-stop → Rollback 段 + implement.md 回滾點。

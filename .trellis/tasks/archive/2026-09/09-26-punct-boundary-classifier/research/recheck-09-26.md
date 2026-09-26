# Recheck — punct-boundary-classifier（09-26）

- **Date**: 2026-09-26
- **State**: `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All`
- **Method**: 同一語料（`store.load_chapters()` + `_roster_for_chapter`），跑基線（無 pair_rules）與改後（含 pair_rules）四態轉移 + 逐角色增益。

## 四態轉移

| 狀態 | 基線（無 pair_rules） | 改後（含 pair_rules） | Δ |
|------|------------------------|------------------------|---|
| suggested | 240 | 245 | +5 |
| ambiguous | 469 | 466 | −3 |
| weak | 52 | 50 | −2 |
| none | 1273 | 1273 | 0 |

## 逐角色增益對帳

| 角色 | 增益（suggested 新增） |
|------|------------------------|
| 波多江秀一 | +2 |
| 羽根田あやめ | +1 |

- 增益共 3 段，分屬 2 名角色（非全屬單人）。
- 0 段丟失既有 suggested（零回退）。

## Stop rule 判定

- 增益**非**全屬單人（波多江秀一 2 + 羽根田あやめ 1），**stop rule 未觸發**。
- 跨 span pair 消除（`「はあ」「そうだろ」` → `ordered_pairs == []`）已驗證。
- 3 個真實多引號段（ch11:393 / ch12:9 / ch4:79）零跨 span pair 已驗證。
- 純 `『』` 段不授權（`is_direct_quote == False` + `span_hits` 跳過 `『』` span）已驗證。

## 命令

```bash
uv run python3 -c "
import collections
from trans_novel.pipeline.runstore import RunStore
from trans_novel.agents.voice_classifier import (
    build_voice_rules, build_ordered_pair_rules, suggest_speakers
)
from trans_novel.speech_web import _roster_for_chapter

state_dir = 'state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All'
store = RunStore(state_dir)
chapters = store.load_chapters()
roster = _roster_for_chapter(store, 0)
rules = build_voice_rules(chapters, roster)
pair_rules = build_ordered_pair_rules(chapters)
base = suggest_speakers(chapters, roster, rules)
post = suggest_speakers(chapters, roster, rules, pair_rules=pair_rules)
print('BASELINE:', dict(collections.Counter(s.status for s in base)))
print('POST:', dict(collections.Counter(s.status for s in post)))
"
```

## Check-pass 複跑附記（2026-09-26 check agent）

同一命令複跑（state 已隨審校推進漂移，與上表數字不同屬預期）：

- BASELINE `238/469/52/1260` → POST `243/466/50/1260`（suggested/ambiguous/weak/none）。
- **LOSS = 0**（既有 suggested 零丟失，程式斷言）。
- 增益 5 段：分類器歸屬僅 **波多江秀一 ×4、羽根田あやめ ×1**（2 人）；按底層 `meta.speaker` 對帳另有 `俺`×1、`None`×1 歸屬雜訊（該段 meta 為非 roster speaker / 未指派，非分類器判定）。
- Stop rule 未觸發（增益非全屬單人）。
- Pair 語義家族分佈（design §取捨 驗證報表，9 條 pair rules）：`(inner,ending)×7、(opening,ending)×1、(opening,inner)×1`。

## PUCT SSOT（R6/R7）複跑（2026-09-26 implement）

PUCT 標點字面單一來源重構（`_PUCT_TERM_CORE` 唯一裸字面，`_STRONG_TERM`/`_SPAN_TAIL`/dump 收斂類全由它組合）+ dump 巢狀形狀（`{"speakers": {…}, "__punct__": {…}}`）。

- 同一語料四態：BASELINE `220/483/53/1216` → POST `225/480/51/1216`（suggested/ambiguous/weak/none）。
- 增益 3 段（波多江秀一 ×2、羽根田あやめ ×1），LOSS = 0。
- Stop rule 未觸發（增益非全屬單人）。
- 標點字面單一來源：`。．！？!?` 只出現在 `_PUCT_TERM_CORE`（grep 斷言通過）。
- `_expand_punct()` roundtrip 綠（`TestVoiceRulesDump::test_dump_punct_roundtrip`）。
- `uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` → 101 passed。
- `uv run ruff check trans_novel/agents/voice_classifier.py tests/test_speech_web.py` → All checks passed。

## PUCT SSOT check-pass 複跑（2026-09-26 check agent）

同一命令複跑（state 再漂移：none 1216→1203、baseline suggested 220→225，屬審校推進預期）：

- BASELINE `225/483/53/1203` → POST `230/480/51/1203`；**LOSS = 0**。
- 增益 5 段（分類器歸屬：波多江秀一 ×4、羽根田あやめ ×1，2 人）；stop rule 未觸發。
- dump 形狀：`{"__punct__", "speakers"}` 二鍵、`__punct__` 三鍵（PUCT_TERM/SPAN_TAIL/STRONG_TERM）；無 anchors、無 `chN:`。
- check 修正：`_DUMP_COLLAPSE` 原為未使用的死常數 → 改為 `_DUMP_COLLAPSE_PH`（`$` 佔位單一字面）經 `_expand_punct` 導出，dump 輸出改用 `_DUMP_COLLAPSE_PH`（`voice_classifier.py:73,93,561`）；roundtrip 測試強化為 `_expand_punct` + `_DUMP_COLLAPSE` 錨點 + `_CUE_PATTERNS` 零殘留佔位斷言（`test_speech_web.py::test_dump_punct_roundtrip`）；新增 R6 grep 單一來源測試（`test_voice_classifier.py::test_punct_literal_single_source`）。

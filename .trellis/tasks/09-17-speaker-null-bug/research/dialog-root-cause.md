# Research: dialog-root-cause

- **Query**: 定位指定書目 `understand` 重跑後全部 dialog speaker 為 `None/unresolved` 的唯一根因；只讀最新 `state/<book>/` JSON。
- **Scope**: mixed（指定 state SSOT + 對應程式鏈路）
- **Date**: 2026-09-17

## Findings

### Files Found

| File Path | Description |
|---|---|
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/analysis.json` | 最新角色 SSOT；18 個角色、book synopsis。 |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/chapters/ch*.json` | 21 章、6541 段、speaker/fingerprint/digest SSOT。 |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/events.jsonl` | 2026-09-17 最新 dialog 預填、preflight 中止事件。 |
| `trans_novel/pipeline/understanding.py:535-617` | `_prefill_dialog` 角色過濾、fingerprint re-entry、事件記錄。 |
| `trans_novel/agents/dialog_attribution.py:96-117, 167-191, 327-347, 379-410` | 完整 roster、mandatory preflight、abort、unresolved 寫回。 |
| `trans_novel/agents/char_index.py:177-214` | `select_chapter_characters` 過濾與非空 fallback。 |

## Unique Root Cause

**[KNOWN, HIGH] 每章完整角色 roster 自身已超過 1800 字元預算，`_preflight_split` 到單候選段仍回傳 `None`；`attribute_chapter` 在 `dialog_attribution.py:335-347` 對整個 top-level batch `continue`，故該 batch 的候選段都沒有 LLM 回包，最後在 `:400-403` 全部落為 `speaker=None/conf=0/status=unresolved`。**

鏈路證據：

1. `_roster_block` 以幾乎完整角色 record JSON 注入，僅刪 `illustrate_reference`（`dialog_attribution.py:96-117`）。
2. `_mandatory_chars` 把 roster、digest、synopsis、本批 `eff`、X-NER 全加總（`:154-164`）；`_preflight_split` 對「超預算且只剩一候選」直接 `return None`（`:177-183`）。
3. 呼叫端收到 `None` 只記 `dialog_preflight_abort` 再 `continue`（`:335-347`），`llm_map` 不會有該 batch 條目；寫回迴圈將缺條目候選段定為 unresolved（`:379-408`）。

### Reproduction Measurements

以下命令均只讀指定 state；候選判定直接 import `_is_candidate`，無手寫正則。

```bash
uv run python -c $'... select_chapter_characters(...); _roster_block(...); _mandatory_chars(...) ...'
```

輸出：

```text
budget 1800 synopsis 373
chapter filtered_roster_candidate_count
[(2, 10, 11017, 123), (3, 6, 7113, 619), ..., (19, 6, 6802, 124)]
candidate_single_mandatory count/min/max/over_budget 3035 7323 12893 3035
minimum (19, 187, 7323)
```

即使取**最小**單候選 mandatory payload（ch19 segment 187），仍為 7323 > 1800；3035/3035 皆超預算。因此不涉及模型選擇、白名單或 prompt 回包。

最新 run 的 state 事件亦直接對應：`events.jsonl:2259-2274` 先記 chapter 2 `dialog_char_filter`，再記多條 `stage=DialogAttributor` `dialog_preflight_abort`（chars 13303–16477），最後 `dialog_prefill auto=0 unresolved=123`。全次 15 章皆同型。

## Required Observations

### 1. Characters 與章級過濾

命令：

```bash
uv run python -c '... Chapter.from_dict(...); select_chapter_characters(lambda *a, **k: None, ...) ...'
```

輸出摘要：

```text
characters 18
chapter matched/filtered
[(0, 0, 18), (1, 2, 18), (2, 10, 10), (3, 6, 6), ..., (19, 6, 6), (20, 0, 18)]
filtered total 205 min/max 4 18
```

角色表非空；有對話的每章過濾後仍有 6–10 角色。`select_chapter_characters` 的空索引 fallback 會保留書級角色（`char_index.py:204-213`），非空角色表不可能在此變空。

### 2. 候選段掃描

命令：

```bash
uv run python -c '... from trans_novel.agents.dialog_attribution import _is_candidate; ... _is_candidate(segment["source"], "ja") ...'
```

輸出：

```text
segments 6541 speaker_keys 3035 null_speaker 3035 unresolved 3035 auto 0
candidates 3035
by_chapter [(2, 123), (3, 619), (4, 251), (5, 215), (6, 135), (10, 107),
             (11, 273), (12, 221), (13, 297), (14, 304), (15, 123),
             (16, 43), (17, 74), (18, 126), (19, 124)]
candidate keys 3035
```

候選集合恰好等於所有有 speaker key 的 3035 段。候選判定未錯殺為零；`_is_candidate` 的 JA src 閘也通過（`dialog_attribution.py:39-47`）。

### 3. Fingerprint / re-entry

命令：

```bash
python3 -c '... count("dialog_fingerprint"); any(status in ("auto", "unresolved")) ...'
```

輸出：

```text
chapters 21 fp_present 15
needs_rerun [(0, False), (1, False), (2, True), ..., (19, True), (20, False)]
```

15 個有候選章皆有 fingerprint，且皆 `needs_rerun=True`。`_prefill_dialog` 以 `status in ("auto", "unresolved")` 判定需重跑（`understanding.py:593-599`）；舊 null/unresolved 狀態**沒有**被 fingerprint 鎖死。

### 4. Latest usage/log 分布

命令：

```bash
python3 -c '... events.jsonl; ts == "2026-09-17T13:01:26+08:00"; Counter(event) ...'
```

輸出：

```text
last_run_events Counter({'dialog_preflight_abort': 248, 'dialog_char_filter': 15,
                         'dialog_prefill': 15, 'llm_response': 1, ...})
last_prefill [(2, 0, 123, 123), (3, 0, 619, 619), ..., (19, 0, 124, 124)]
all_preflight_abort 248
all_truncation_unrecoverable 0
```

唯一同 timestamp 的 `llm_response` 是 `stage="Analyzer"`（`events.jsonl:2256`），不是 DialogAttributor；隨後 dialog 全為 preflight abort。無 `dialog_truncation_unrecoverable`。

### 5. 白名單與候選文本點名

命令：

```bash
uv run python -c '... _build_speaker_whitelist(chars); _is_candidate(...); any(name in source for name in whitelist) ...'
```

輸出：

```text
whitelist_size 74 candidates 3035 candidate_text_with_whitelist_name 1030
```

白名單有 74 個 source/alias；1030 個候選段直接點名其中一個。例如 ch4:41 命中 `お姉さん`、ch4:75 命中 `波多江くーん`。其餘 2005 段沒有直接名字屬正常對話形狀，不能單憑文本推出 speaker；但本 run preflight 先中止，沒有 DialogAttributor LLM 回包可供白名單 `:387-389` 殺除。白名單不是這次全 null 的實際執行路徑。

### 6. Digest / synopsis 觀測

命令：

```bash
python3 -c '... len(analysis.get("book_synopsis", "")); len(chapter.meta.get("source_digest", "")) ...'
```

輸出：

```text
book_synopsis_len 373
digest_len_by_chapter [(2, 109), (3, 90), ..., (19, 131)]
```

15 個有候選章的 digest 皆非空（90–181 字）；synopsis 亦非空（373）。它們會增加 mandatory payload，非「空上下文」造成的異常。

## Falsification Table

| Hypothesis | Result | Evidence |
|---|---|---|
| 1. 角色表空／過濾空 | 證偽 | `analysis.characters=18`；有候選章 filtered=6–10。 |
| 2. 候選判定錯殺 | 證偽 | 用 `_is_candidate` 得 3035 候選，恰等於 3035 speaker-key 段。 |
| 3. LLM 請求失敗／截斷回退 | 證偽 | 248 `dialog_preflight_abort` 先於請求；DialogAttributor 無 response；truncation=0。 |
| 4. 白名單誤殺 LLM 名稱 | 證偽 | 74 白名單名、1030 候選直接命中；此 run 無 dialog LLM 回包可進 `:387-389`。 |
| 5. fingerprint 假冪等鎖住舊 null | 證偽 | 15/15 有候選章 `needs_rerun=True`；`unresolved` 明確觸發重跑。 |
| 6. digest/synopsis 空使 mandatory 異常 | 證偽 | synopsis=373；15 個對話章 digest=90–181，皆非空。 |

## Minimal Proof Chapter

**ch16**：43 候選段，為有候選章中最少；最新 run 仍為 `auto=0/unresolved=43`。可作最小章級 proof。其過濾 roster 為 8333 字元，已高於 1800 預算；故修復前必然重現 abort，修復後才有測量 LLM `auto` 的意義。

## Caveats / Not Found

- SSOT 限定已遵守：未讀 source epub、未查任何 `.before_*` / `.v*_bad` / `.good_v13` state。
- 研究未修改程式碼；依任務指示，未執行 ruff/pytest。

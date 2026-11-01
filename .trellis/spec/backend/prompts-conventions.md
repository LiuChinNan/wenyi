# 提示词模板约定（agents/prompts.py）

> 模块 `trans_novel/agents/prompts.py` 的 prompt 渲染约定与陷阱。
> 证据来源：`prompts.py:33-71`（常量化语用块）、`prompts.py:967-981`（`render()`）。

---

## 1. 渲染机制（契约）

`render(name: str, *, src: str = "ja", tgt: str = "zh", **kwargs) -> str`（`prompts.py:967`）：

- 取 `_DEFAULTS[name]`（`Template` 字符串），按 `src` 注入语言相关默认值，再 `tmpl.safe_substitute(**kwargs)`（`prompts.py:981`）。
- `render()` 已 `setdefault` 的占位（`prompts.py:971-980`，调用方可同名 kwarg 覆盖）：
  - `src_label` / `tgt_label` ← `langprofile.label(...)`（如 `ja→"日文"`、`zh_TW→"台灣繁體中文"`）
  - `lang_guidance` / `term_guidance` ← `langprofile.translate_guidance(src, tgt=tgt)` / `term_guidance(src)`。
    `translate_guidance` 是 source+target 高熵規則：`ja` 以 `ja→zh→zh_TW` 為工作假設，
    `ja`/`en` 在 `tgt=zh_TW` 時附「中文中介→台灣用語」pivot 規則。
  - `target_usage` ← `TARGET_ZH_TW_RULE` if target is zh_TW else `""`；只對 zh_TW
    注入 translator/reviewer/review-agent/arbiter/fixer/polisher×3/title system。
  - `punct_rule` ← `PUNCT_RULE_TW` if target is zh_TW else `PUNCT_RULE`（2026-10-27 起分流；
    見 §25。舊記載「一律 `PUNCT_RULE`」已過時）
  - `pragmatic` ← `PRAGMATIC_FAITHFULNESS`（语言无关，常驻）
  - `ja_pragmatic` ← `JA_PRAGMATIC if src == "ja" else ""`（`prompts.py:1434` 現行實作；
    舊註解「LEGACY 死位」已過時。只對日文來源注入，勿再寫成無條件空字串。）
  - `review_evidence_tools` / `nlp_annotations` / `ner_instruction`

**新增常驻块**：定义模块常量 → 在 `render()` 里 `setdefault` → 模板里用 `$placeholder` 引用。
**新增语言条件块**（如仅日文）：`kwargs.setdefault("ja_xxx", JA_XXX if src == "ja" else "")`——
非目标语言注入空串，块即消失（见 `prompts.py:977`）。

---

## 2. 陷阱：safe_substitute 不递归（CRITICAL）

`Template.safe_substitute` 是**单遍**替换。任何被注入为占位**值**的常量，
若其内部仍含 `$src_label` / `$tgt_label` / 任意 `$placeholder`，
这些内层占位**不会被解析**，会以字面量残留进渲染结果。`render()` 後再拼接到
system/user prompt 的常量同理：已经错过 `safe_substitute`，常量內禁止任何 `$...` 占位。

#### Wrong
```python
JA_PRAGMATIC = "仅当源语言为 $src_label 时适用：..."   # 含 $src_label
# render():
kwargs.setdefault("ja_pragmatic", JA_PRAGMATIC)
# 渲染 ja 时输出里出现字面 "$src_label"，未被替换
```

#### Correct
```python
# 常量内部用字面语言名（"日文"/"源语言"）或不含任何 $ 占位
JA_PRAGMATIC = "日语专属语用机制（仅当源语言为日文时适用）：..."   # prompts.py:56-71
# 若常量必须随语言变化：注入前用 langprofile.label(src) 预先解析成具体字符串，
# 或把 $src_label/$tgt_label 留在模板正文（由外层 setdefault 解析），不在常量内用占位。
# 若常量在 render() 之後追加（如 system += RULE），只能使用「源語/目標語」等通用措辭，
# 不能含 $tgt_label，否則會原樣洩漏進 prompt。
```

**验证**：`render(name, src="ja")` 结果不得含裸 `$src_label`/`$tgt_label`/`$placeholder`；
写 render 冒烟测试断言无残留。

---

## 3. 约定：persona 身份句就地替换，勿前置

每个 persona system prompt 开头**恰好一句**身份句
（形如「你是一位…」「你是精通…」「你是守序中立陣營的回译译者…」）。

- **扩充身份**：在原有短语上**就地替换**（如 `認知語言學教授` →
  含 `$src_label`/`$tgt_label` 语用学、对比语言学、文学语感的扩展列表）。
- **禁止前置独立身份块**：曾尝试 PREPEND 一个 `$identity_preamble` 块，
  导致开头出现两段「你是一位…」（`dd42b9c` 引入，`f588117` 回退）。
  回退原因：persona 已有身份句，再前置会重复开头、破坏单句契约。

**验证**（每次改 persona 开头必跑）：
```python
markers = ["你是一位", "你是精通", "你是一位精通"]
t = render(name, src="ja")
assert sum(t.count(m) for m in markers) == 1   # 恰好一句身份句（回译者用「你是守序…」另算）
assert "$identity_preamble" not in t
assert "認知語言學教授" not in t               # 旧短语已清
```

---

## 4. 验收矩阵

| 条件 | 期望 | 测试点 |
|------|------|--------|
| `render(name, src="ja")` | 含 `現代日文語用學`、语用保真块；**不含** `敵（とも）` 等 JA 标记（`ja_pragmatic` 已死，見 §1） | 直接断言子串 |
| `render(name, src="en")` | **不含** JA 专属标记（`敵（とも）`/`マンション`/`義理チョコ`） | `ja_pragmatic==""` 生效（全 src 皆空） |
| 任意 persona `src="ja"` | 身份句恰好 1 句；无 `$src_label`/`$tgt_label` 残留 | 见 §3 |
| 输出 JSON 契约不变 | translator `{"translations":[...]}`、polisher `{"polished":[...]}` 等 | 回归既有契约 |

---

## 5. 约定：双语填写政策 + 投票归并语言裁决（2026-08-24）

> 背景：`state/` 实测（target_lang=zh_TW 的日文源书）逐章证据描述栏位混入日文散文
> （最重 ch5/ch13 假名占比 >50%），归并后 character.json 24% 假名。
> 根因有二：① `_ANALYZER_FILL_RULE` 语言约束太弱、埋在 user 尾端，被日文主导输入压过；
> ② **MAJOR VOTING 是语言盲的**——同义的中/日两版被当不同候选值逐值计票，
> 日文版可靠多数票胜出。指令存在但输给计票机制。

### Convention: 双语政策抽共用常量，串接进模板本体

**What**：语言约束文本抽成模块常量（如 `_ANALYZER_BILINGUAL_POLICY`，
prompts.py），内容**只用 `$src_label` / `$tgt_label` 占位符，严禁硬编码具体语言名**
（「日文」「台灣繁體中文」等）——模板须对任意 src/tgt 组合成立。

**Why（与 §2 不矛盾，注意区分注入路径）**：
- 常量经**字符串串接进 `Template(...)` 本体**（`_ANALYZER_FILL_RULE = (... + _ANALYZER_BILINGUAL_POLICY)`）
  → 占位符随外层 `safe_substitute` 正常解析 ✅
- 常量经 **kwargs 注入为占位值**（§2 情形）→ 内层占位不解析，字面残留 ❌

### Convention: 投票/归并 system 必须带【語言裁決】规则

**What**：所有对 LLM 输出做投票/多数归并的模板
（`MERGE_CHARACTER_SYSTEM` 规则5、`VOTE_MERGE_CHARACTER_SYSTEM` 规则7、
`VOTE_MERGE_TERM_SYSTEM` 规则5）必须含语言裁决规则：

> 同義候選值同時存在 $tgt_label 版與 $src_label 版時，裁決必須取用 $tgt_label 版；
> 若多數票為 $src_label 版，仍須在輸出時改寫為 $tgt_label 版；
> source/reading 欄位與引用原文語句除外。

**Why**：计票按字面字符串比较，无法识别中日同义；不加此规则，上游漂移会被
多数票放大固化进 bible（下游 `render_rich_side_info` 再注入翻译 prompt，污染全链）。

**边界**：只靠 prompt 约束，**禁止加语言检测丢弃闸**（守
`llm-output-preservation.md`）；schema 内英文栏位说明应改中文，消除混语言信号
（模型会镜像 schema 说明的语言）。

### Common Mistake: 只改 user 端 fill rule，不改 system

**Symptom**：语言指令明明写了，输出仍漂。
**Cause**：约束埋在长 user prompt 尾端，权重低于 system + 输入语言惯性。
**Fix**：双语政策同时进 system（`ANALYZER_CHAPTER_SYSTEM` 等）与 user 尾端；
新增归并规则时编号接续既有条目，勿打乱。

---

## 6. 约定：target 语言规则走 `$target_rules` 变量注入（2026-08-27）

> 背景：规则引擎 v2（`LANGUAGE_PAIR_RULES`，见 `glossary-guidelines.md` §1.8.4.7）落地时，
> 曾在 `_ANALYZER_ENTITY_FIELDS` 模板硬编码「不得含日文假名、々」——
> `render(..., src="en")` 时该日文规则仍残留，违反「模板须对任意 src/tgt 成立」的既有约定（§5）。

### Convention: 语言规则由 `render()` 从规则数据生成注入

**What**：target 语言不变式（禁假名/々/括註含源文等）**不得写进模板正文**；
模板只放 `$target_rules` 占位，由 `render()` 从 `trans_novel/glossary/store.py`
的 `LANGUAGE_PAIR_RULES[pair]` 经 `_target_rules_text()` 生成人类可读规则句后注入。

**Why**：① 模板对任意 src/tgt 组合成立（src="en" 时不含日文规则）；
② 规则单一事实来源——改 `LANGUAGE_PAIR_RULES` 一处，prompt 注入与写入库校验同步生效。

**Example**：
```python
# Wrong：模板硬编码语言规则
_ANALYZER_ENTITY_FIELDS = "... target 不得含日文假名、々 ..."   # src=en 时仍残留
# Correct：模板只留占位，render() 注入
_ANALYZER_ENTITY_FIELDS = "... $target_rules ..."
kwargs.setdefault("target_rules", _target_rules_text())
```

**边界**：`_target_rules_text()` 生成的是**已解析的具体字符串**，2026-08-28 起语言名一律经
`langprofile` label 解析代入（对应 `$src_label`/`$tgt_label`），不得硬编码「日文」「台灣繁體中文」
等语言名；注入为占位值的常量内部不得再含 `$` 占位——string.Template 单趟替换，
替换值内的 `$tgt_label` 不会二次展开。

**验证**：`render(name, src="en")` 结果不得含「日文假名」「々」等语言专属规则字样；
4 个 target 生产者模板（extractor / analyzer fields / vote-merge / history・refiner）
断言含 `$target_rules` 注入（`tests/test_glossary.py::test_producer_prompts_have_target_rules`）。

### Common Mistake: 用原始 tgt code 直接查 `LANGUAGE_PAIR_RULES`

**症状**：`LANGUAGE_PAIR_RULES.get(f"{src}->{tgt}")`——config `target_lang="zh_TW"`（底线）
组出 `"ja->zh_TW"`，dict 键为 `"ja->zh-TW"` → `rules=None` → 写入闸**静默失效** +
`$target_rules` 渲染 fallback「本语言对暂无额外禁用规则」，kana 禁令从未进 prompt
（2026-08-28 v6 实证：31/235 条日文 target 过闸、书级 scope 全日文）。
**正解**：一律 `get_pair_rules(pair)`（键正规化，通用任意语言对；禁止新增写死键，
见 `glossary-guidelines.md` §1.8.4.7）。

### Convention: 双语填写政策须 system 与 user 双端都有

**背景（2026-08-28 事故）**：`_ANALYZER_BILINGUAL_POLICY` 只在 `ANALYZER_USER` 尾端
（经 `_ANALYZER_FILL_RULE`，位于 ~8KB 源文样章**之后**）；`ANALYZER_SYSTEM`
（3129 字、高注意力位置）没有 → 源文主导输入带走模型，书级 scope
（tone/narration/pacing/register/dialogue_style/rhetoric）全日文。非 info overload。
**正解**：描述栏位语言政策串接进 system（`ANALYZER_SYSTEM` 已补）；user 尾端保留双保险。
新增 analyzer 类模板时 system/user 两端都要有政策。

---

## 7. 角色 pragmatics 語用檔契約（2026-09-05）

### 1. Scope / Trigger

- Trigger：改動角色語氣、dialog speaker attribution、translator/polisher/reviewer 的角色語氣注入、或 analyzer characters schema。
- 目的：角色語氣不是日語 `jishou/keigo/habits` 抄錄；state 應保存「語用分類 + 目標語生成規約」，供後續 batch 重生成一致語氣。

### 2. Signatures

```json
"pragmatics": {
  "tenor": "權力/親疏/距離：平輩、親近、可直接說話",
  "deixis": "人稱與稱呼：中文用「我/你」，直呼名字，不升格為您/先生",
  "stance": "立場姿態：害羞但願意、吐槽式接受、非支配",
  "act": "言語行為：直接回應、低緩和、少客套",
  "modality": "情態：確定性中等，欲望高，義務低",
  "register": "語域：口語、短句、自然男性青年語感",
  "target_voice": "目標語生成規約：台灣繁中用自然口語；不用老子/本大爺/您；避免密集語尾詞模仿日文"
}
```

- 欄位固定為 7 個 flat string key：`tenor/deixis/stance/act/modality/register/target_voice`。
- `render_pragmatics_lock(characters, speakers=None, statuses=None)` 為 translator/polisher/reviewer 共用注入入口；模板 placeholder 為 `$pragmatics_lock`，`render()` 預設空串。
- QA counter/event 使用 `pragmatics_mismatch` / `pragmatics_qa_finished`。
- CLI `speech fix` 名稱保留；它修 speaker attribution (`Segment.meta.speaker`)，不是修 `pragmatics` schema。

### 3. Contracts

- `tenor`：SFL 人際語域（權力、親疏、距離、情感取向）合併欄。
- `deixis`：人稱、稱呼、社會指示；必須轉成目標語可用的稱呼策略。
- `stance`：角色立場姿態（害羞、挑釁、順從、吐槽、支配等）。
- `act`：言語行為與 politeness strategy（命令/請求/拒絕/調情、直接度、緩和度）。
- `modality`：確定性、義務、欲望、可能性等情態。
- `register`：正式度、口語度、節奏、粗細。
- `target_voice`：唯一目標語生成規約 SSOT；必須用 `$tgt_label` 寫，可含具體偏好/禁用詞；不得只重述 `$src_label` markers。
- 禁止第二 SSOT：不得另建 `keigo -> 中文規則` 或任一 source-language enum → target rule 映射表。
- 禁止 source-echo 主欄：`jishou/keigo/habits` 不得作 characters schema key；`俺/アタシ/ぞ/ぜ` 只能作欄內證據引用。
- 舊 `speech` 欄視為 legacy 草稿；新程式不讀、不轉、不 fallback。缺 `pragmatics` 即走無角色語用鎖路徑。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `pragmatics` 非 dict | 視為缺失，不注入語用鎖 |
| 子鍵不在 7 欄 | 准入閘丟棄該子鍵 |
| 缺任一 7 欄 | 補空字串，保持 shape 穩定 |
| 子值非字串 | 轉字串或空串；不因長度丟棄 |
| 子值含控制字元 | 丟棄/清空該值，防不可見注入 |
| 子值為空白、`不明...`、`未知...` | 視為 absence；render 時不注入角色語用鎖 |
| 角色 7 欄全為 absence | `render_pragmatics_lock` 排除該角色，避免把未知占位當規約 |
| LLM 回 `jishou/keigo/habits` | 子鍵白名單丟棄，不落盤 |
| 舊 state 只有 `speech` | 不讀；視為沒有角色語用檔 |

> LLM 輸出保護：`pragmatics` 是描述性欄位，**不得**因長度上限丟棄；只守 source 命中、控制字符、schema 白名單。

### 5. Good / Base / Bad Cases

- Good：`tenor="平輩親近"` + `deixis="中文用我/你"` + `target_voice="不用您/老子；短句自然口語"` → translator 可跨章重生成同一角色語氣。
- Base：角色無 `pragmatics` 或 segment `status=mixed/unresolved` → 不套角色強規則，只用書級語域。
- Bad：`speech={"jishou":"俺","keigo":"tame","habits":["ぜ"]}` → 日語本位 source echo；translator 還要猜中文，且不可審計。

### 6. Tests Required

- Analyzer 准入：`normalize_chapter_evidence` 對 `pragmatics` 只保留 7 欄、缺欄補空、`jishou/keigo/habits` 丟棄。
- Vote merge：`vote_merge_character` 對 `pragmatics` 走同一 7 欄收口，不把舊 speech 子鍵帶進 `analysis.json`。
- Prompt render：`render_pragmatics_lock` 輸出「角色語用鎖」，且無 `$speech_lock` / `render_speech_lock` 殘留。
- Prompt render：`render_pragmatics_lock` 輸出「角色語用鎖」，過濾空白/`不明`/`未知` 占位；全空角色不輸出；且無 `$speech_lock` / `render_speech_lock` 殘留。
- Translation/polish/review：kwargs 使用 `pragmatics_lock`；無鎖時 byte-compatible 空串路徑。
- Dialog attribution：`speaker` 非空字串且 conf 達標才 `auto`；`null`/空/非字串即 `unresolved`；`confirmed`/`mixed` 不被 AI 覆蓋。
- QA：`count_pragmatics_mismatch` 僅告警計數，不阻斷。

### 7. Wrong vs Correct

#### Wrong

```json
"speech": {"jishou":"俺", "keigo":"tame", "habits":["ぜ", "かなあ"]}
```

#### Correct

```json
"pragmatics": {
  "tenor": "平輩、近距離、可直接說話",
  "deixis": "目標語用我/你，不升格敬稱",
  "stance": "直率但不支配",
  "act": "低緩和、直接回應",
  "modality": "欲望高，義務低",
  "register": "口語短句",
  "target_voice": "台灣繁中自然口語；不用老子/本大爺/您；避免用密集語尾詞硬模仿日文"
}
```

---

## 8. 关联

- 语言标签/指南来源：`trans_novel/agents/langprofile.py`（`label` / `translate_guidance` / `term_guidance`）。
- 输出截断/JSON 修复：`error-handling.md`；
  LLM 输出保护（除 glossary SSOT 键外不得因长度丢弃）：`llm-output-preservation.md`。

---

## 9. 禁止：JSON 示例花括号内注入占位/政策文本（2026-09-01 事故）

> **事故**：merge V0.5 后 `_ANALYZER_ENTITY_FIELDS` 尾部为 `"}]\n$target_rules"`，
> `$target_rules`（多行语言对规则文本）被注进「仅输出 JSON」示例的**花括号内部**
> （最后一个字段与收尾 `}` 之间），4 个共用该常量的模板全中
> （`ANALYZER_SYSTEM`/`ANALYZER_CHAPTER_SYSTEM`/`MERGE_CHARACTER_SYSTEM`/`VOTE_MERGE_CHARACTER_SYSTEM`）。
> 渲染后示例畸形（括号配对扫描：`Expecting ',' delimiter`），book-scope
> `Analyzer.analyze` 照畸形示例输出 ~11 字退化 JSON（events：`content_len=11,
> reasoning_len=12344, finish_reason=stop`），`json_repair` 宽松修复成
> `{",": None}`，`analyze()` 顶层键无白名单 → `analysis.json` 残留 `","` 键 +
> `genre/tone` 全空（195 字节）。逐章模板同病但输出小，多数被模型容忍——
> 「逐章成功、书级崩」的错觉来源。

### Convention: 指令文本一律放 JSON 示例收尾 `}` 之后

**What**：模板内 JSON 示例的花括号之间只允许 JSON 字段；
`$target_rules` / `$speech_marks_rule` / `_ANALYZER_BILINGUAL_POLICY` 等指令文本
一律放在收尾 `}` 之后。正确范例：`VOTE_MERGE_TERM_SYSTEM` 的 `$target_rules`
位于 JSON 块外（prompts.py `VOTE_MERGE_TERM_SYSTEM` 定义处）。

**Why**：模型模仿 prompt 里的 JSON 示例；示例畸形 → 输出退化/畸形 JSON，
`json_repair` 把垃圾键（如 `","`）带进下游 state。

**守卫**：`tests/test_glossary.py::test_analyzer_json_examples_are_valid_json`
（括号配对扫描断言 analyzer 族模板 JSON 示例全部可解析；豁免
`vote_merge_character_system` rule 5 的中文伪 JSON 示意 `{子維度鍵: 值}`）。

### 伴生缺口（DONE — 2026-09-01 `09-01-log-final-analyze-traffic` 白名单收口；2026-09-01 晚間擴充）

- `Analyzer.analyze()` 顶层键白名单已落地（`analyzer.py:52-60` `_ANALYSIS_TOP_LEVEL_KEYS` = **11 键** = `content_rating/genre/tone/style_guide` + 6 风格键 + `characters/terms`，`_ANALYSIS_TEXT_KEYS` SSOT 派生）：`analyze()` 返回前白名单过滤丢弃垃圾键（`","` / `""` → `R-18+` 实证）；`tests/test_analyzer_whitelist.py` 3 用例守卫。
- **content_rating 白名單缺口修復（2026-09-01 晚）**：prompt schema 自 V0.5 起一直要求輸出
  `content_rating`、`rich_bible_brief`（analyzer.py:1071）一直消費，舊 10 鍵白名單卻靜默丟棄
  （v11 晨跑實證 cr=False）→ 補入 `_ANALYSIS_TEXT_KEYS` 成 11 鍵；書級鍵集合守卫
  （`tests/test_analyzer_prompt_skeleton.py::test_output_key_sets_unchanged`）斷言對齊。
- 盘上坏 `analysis.json` 的 `genre/tone` 由下次 `understand` 终局投票覆写；`","` / `""` 垃圾键已由白名单过滤，无需手动清理。

---

## 10. 事故教訓：雙根因退化（vLLM xgrammar 旗標 + 短值 schema）與排查紀律（2026-09-01）

> **事故**：書級/逐章 Analyzer 大面積吐退化 JSON——`{"": ""}`（content_len=8、
> reasoning 14k-29k、finish=stop）、空鍵有值（`{"": {"": [{"": "柊木", …真實值…}]}}`）、
> 垃圾鍵（`{",": null}`）。三輪 prompt bisect 未消除，主上最終雙管齊下定位。

### 根因一：vLLM server `--structured-outputs-config` xgrammar 旗標（主上實證）

- 旗標：`--structured-outputs-config '{"backend":"xgrammar","disable_any_whitespace":true}'`。
- **主上移除後 `analysis.json` 首次全量成功**。旗標在場時連 V0.5 長 schema 也 55% 退化
  （B 版實測 47 次 Analyzer 呼叫 26 次退化）。
- 症狀簽名：合法 JSON 但鍵/值退化；reasoning 巨量 + content 極短 + finish=stop；
  同 run 內短輸出呼叫（merge/extractor）存活、長輸出呼叫退化——與輸出長度×文法
  暴露量相關，與 prompt 文本無關。

### 根因二：C1 短值 schema（「…」佔位）——無旗標下仍失敗（主上裁決 GARBAGE）

- 無旗標對照：B 版（長 schema+新 identity+RULES 塊）→ 滿血成功；C1 精調版
  （短 schema+RULES 塊+新 identity）→ 仍空。差分 = schema 值風格。
- **本模型（Qwen3.5-27B + json_object）需要 schema 值內的可模仿具體內容**
  （V0.5 自我文件長 schema / canonicalize 具體例值皆健康）；抽象佔位 `…` 給不了
  模仿素材 → 思考迴圈 → 退化。主上判定精調版「低熵」，裁決回退 V0.5。

### Convention: LLM 退化排查順序——server 環境變數先於 prompt 文本

**What**：json_mode 大面積退化時，先查 **server 啟動參數/版本/後端**（vLLM
structured-outputs、xgrammar、量化、chat template），再 bisect prompt 文本。
prompt bisect 每輪成本 = 全書 prepare 重跑（~40min / ~40 萬 token）；server 環境
檢查成本 ≈ 0。

**Bisect 紀律（本日教訓）**：
1. **凍結 server 環境**再 bisect prompt——本日「回退 V0.5 成功」與「旗標移除」
   先後交疊，單變量歸因不可分離，浪費三輪。
2. 一次只動一個變量；每輪保留完整 events/responses 證據（v-bad 目錄快照）。
3. schema 值寫法歸入 prompt bisect 範疇時，先對照「同 run 內成功呼叫的 schema
   形狀」（merge/canonicalize 的具體例值）再改。

### 收尾狀態（2026-09-01 主上裁決）

- 分析模板**全量回退 V0.5**（byte-identical 對齊 v11 晨跑實證形狀）；C1 四段骨架/
  RULES 塊/短值 schema **PARKED**（設計與備份存
  `.trellis/tasks/09-01-analyzer-prompt-refactor/research/rollback-backup/`）。
- 保留真修復：①content_rating 白名單 11 鍵（§8）②CHAPTER_DIGEST persona 重複修復
  ③merge 族 identity 不動（V0.5 原文）。

---

## 11. 對話歸屬 speaker-key 形狀契約（2026-09-07 `09-06-speaker-null-fix`）

### 1. Scope / Trigger

- Trigger：改動 `DialogAttributor` 候選判定、attribution 輸出契約、`Segment.meta.speaker/conf/status` 寫入語義。
- 目的：非對話段不帶 speaker key（主上口徑）；`null` 只表示「候選對話未解」，不表示「非對話」。

### 2. Signatures

- `_is_candidate(source: str, src: str) -> bool`（`dialog_attribution.py:38-46`）
- `_coerce_index(raw) -> int | None`（同檔；bool/非整數浮點/非數字 → None）
- `_ask_attributions(system, segs, characters) -> tuple[list[dict], set[int]]`
  （attributions 清單，non_dialog 段號集；截斷遞迴合併，例外回退 `([], set())`）
- `attribute_chapter(chapter, characters) -> list[dict]`（僅實際寫入段；non_dialog 不入列）

### 3. Contracts

- 候選集：`_QUOTE_RE = [「」『』""'']` + 行首 `──/――`（U+2500×2+/U+2015×2+）；
  `src != "ja"` 恆 False（en/zh 來源書休眠，零 LLM；改閘另議）。
- Prompt 輸出（`DIALOG_ATTRIBUTION_SYSTEM` 規則 4-5）：非對話（術語引用/【】標題/
  第一人稱敘事）→ 列 `non_dialog`、不入 `attributions`；`conf < 0.7` → 省略該條；
  輸出 `{"attributions":[...],"non_dialog":[...],"complete":true}`。
- Host 寫入：候選＋判定 → 寫三鍵（`speaker` 非空字串＋白名單＋conf≥0.7 才 `auto`，
  否則 `unresolved`）；候選＋`non_dialog` → 跳寫並 `pop` 舊三鍵（重跑冪等）；
  候選＋缺條（省略/失敗/截斷）→ `null + 0.0 + unresolved` 回退；
  非候選 → 不碰三鍵，保留其他 meta。
- `non_dialog`/index 雙層候選過濾（批內＋全域）：非候選段號一律忽略（結構性反捏造）。
- `dialog_prefill` 事件口徑：`segments` = 實際寫入段數（non_dialog 不計入）。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `non_dialog` 含非候選段號 | 忽略（不過濾 attributions） |
| `non_dialog` 非 list | 視為空集 |
| index 為 bool/非整數浮點/非數字 | `_coerce_index` → None，丟棄該條 |
| LLM 例外/截斷不可拆 | `([], set())` → 候選段全回退 unresolved |
| 舊 state 殘留三鍵＋重跑判 non_dialog | `pop` 三鍵，不留 `null` |
| `understanding.py:530-531` 任一段 auto | 整章跳過（舊 null key 留存；重算策略另議，Q2 未決） |

### 5. Good / Base / Bad Cases

- Good：ch2:7「服を食う」術語引用 → `non_dialog` → 三鍵全無（重跑清除舊 `null/0.9/unresolved`）。
- Base：ch2:67「おります！すみません」真對話未解 → `null + unresolved` 保留，recall 分母（引用段）計入。
- Bad：ch2:7 寫 `speaker=null`（舊規則 4 行為）→ 形狀違例，非對話污染 `unresolved` 計數與 translator 過濾。

### 6. Tests Required

- `test_zh_quotes_are_candidates`：`“”/‘’` 觸發判定寫 meta；無引號段不寫（既有 `test_zero_candidate_batch_zero_calls`、`test_narration_segment_gets_no_meta` 同守）。
- `test_non_dialog_skips_meta_write_and_clears_stale_keys`：跳寫＋清舊鍵＋回傳列 `[0, 2]`＋缺條回退 `null/unresolved`＋非候選號 `99` 被忽略。
- Prompt 無專門單測（調度硬約束）；改 prompt 文本靠本節既有迴歸測試守衛。

### 7. Wrong vs Correct

#### Wrong

```python
# 規則 4 舊行為：術語引用判 null 並落盤
seg.meta["speaker"] = None  # 非對話段帶 key，污染 unresolved 計數
```

#### Correct

```python
# 模型列 non_dialog → host 跳寫並清除
if seg.index in non_dialog:
    seg.meta.pop("speaker", None)
    seg.meta.pop("conf", None)
    seg.meta.pop("status", None)
    continue
```

> 空想錯誤不參與決策：本契約每條行為皆有現場錨點（`state/全人類…_All/chapters/ch2.json:7,13-14`、
> `llm_request_logs.jsonl` DialogAttributor 段）；無實例的錯誤假設不得加分支。

---

## 12. 對話歸屬載荷（2026-09-16 voiceprint；09-17 speaker-null-bug 決策 B＋N/N-1 上下文）

### 1. Scope / Trigger

- Trigger：`DialogAttributor` 輸入從角色名串升級為 maximal payload（roster + X-NER attrs + 章梗概＋書綜述）＋ R5 preflight。改動 prompt 載荷形狀與 host 批量邏輯，觸發 code-spec 深度。
- 09-17 根因：FULL roster（18 角色 ≈ 18829 字元）＋ 獨立 `xner_block`（每批 1487–2849 字元）撐爆 1800 字元預算 → 248 `dialog_preflight_abort`、3035 候選全 `unresolved`（`research/dialog-root-cause.md`）。
- 決策 B（主上）：dialog 走獨立預算 `segment.dialog_max_chars_per_batch=4000`（翻譯共用 1800 不動）＋ X-NER PERSON 批級子集 rich roster。
- 第 4 輪（主上）：上下文改為 N-1＋N 章梗概（過去式，禁 N+1 未來劇透）；書級 `book_synopsis`（373 字，含結局劇透）移出 dialog payload，僅留章級 digest。

### 2. Signatures

- `dialog_max_chars_per_batch: int = 4000`（`config.py:181`，segment 段）：dialog 打包＋preflight 專用；`max_chars_per_batch=1800` 仍歸翻譯行為。
- `_extract_batch_persons(segs, characters) -> list`：批內 `eff` 行內 `<X-NER>` type 含 PERSON（大小寫不敏感）→ `alias-to`＋surface 對 source/aliases/target 做 NFKC＋casefold 匹配（與 `char_index.char_keys` 同口徑，`_normalize_for_match`／`_char_keys_match`）；有標籤 → 子集，無標籤／空子集 → 全量。
- `_roster_block(characters, fields=("source",))`：子集路徑傳 `("source","aliases","gender","deixis","target_voice","register")`，未知占位（空白/不明/未知）過濾；無標籤路徑 source-only 預設。空 roster 回固定佔位。
- `_mandatory_chars(roster_text, digest, segs) -> int`：roster + digest + 本批 `eff`（無 synopsis、無 xner 參數）。
- `_preflight_split(batch, budget, roster_text, digest, src) -> list | None`：固定開銷先扣，剩餘給段文本；`available<=0` → `None`；段文本超剩餘 → 對半拆；單候選段仍超 → `None`。**split 後每 sub 重算子集＋roster**（禁 parent-batch roster 一套到底）。
- `attribute_chapter(chapter, characters=None, digest="")`／`_ask_attributions(system, segs, characters, digest="", roster_text="")`：digest-only（無 synopsis）。
- 調用方 `understanding.py:_prefill_dialog`：`digest_by_chapter`（`loaded` 章序 → `meta.source_digest`）；N 章傳 `第{N-1}章：…\n第{N}章：…`（仿 `_translate_titles` 相鄰章模式，缺章跳行，禁 N+1）；`dialog_fingerprint` 仍 eff＋char_sig（不動）——**2026-10-25 起再加 `dialog_attributor.src`**，理由見 `chapter-bible-reconcile.md` §15.8 W2。
- 模板：user 佔位 `$roster/$chapter_digest（本章及前章）/$batch_text/$judge_ranges`（**無 `$book_synopsis`、無 `$xner_block`**）；`render()` 保留兩者 setdefault 作向後相容（其他模板調用方不動）。
- `REMOVED by 09-17`：獨立 `_xner_block`／`_parse_xner_attrs`（行內標註純重複）；`DEPRECATED`：FULL roster（不可回歸）。

### 3. Contracts

- 有 PERSON 標籤批 → 命中子集＋辨別欄位；無標籤／空子集 → 全章過濾人物 source-only。輸出仍只許 canonical `source`；白名單 source＋aliases 不動。
- 上下文過去式：只傳 N-1＋N digest；`book_synopsis` 永不進 dialog（斷結局洩漏＋省 373 字）。
- Preflight：固定開銷超 budget → 中止 ＋ `dialog_preflight_abort`（chars／segment_count）；`dialog_roster_compressed` 記 before＋`dialog_budget`；`dialog_roster_subset` 記 total／kept。禁靜默回退 names-only。
- Host 寫入語義（§11）與輸出契約 `{"attributions":[...],"non_dialog":[...],"complete":true}` 全不動；`src != "ja"` 休眠閘不動。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| roster 空 | 固定佔位块，prompt 可渲染（向後相容） |
| 固定開銷自身超 budget（available<=0） | 中止記 `dialog_preflight_abort`（chars／segment_count），禁靜默回退 |
| 段文本超剩餘 | 拆小 batch；單候選段仍超 → 中止記事件 |
| LLM 截斷/例外 | 既有對半拆重試／回退 `([], set())`（不動） |
| speaker 非 canonical | 白名單閘置 None → unresolved（不動） |

### 5. Good / Base / Bad Cases

- Good：批內 `alias-to=柊木静音` → 子集命中 → rich roster → `柊木静音/auto`。
- Base：批內無標籤 → 全量 source-only；N=0 無前章 → 僅 N digest。
- Bad（禁回歸）：FULL roster 回歸／獨立 `xner_block` 重加／dialog 套共用 1800／parent-batch roster 一套到底 → abort 回歸（09-17 實測 2→107）。

> **Gotcha（two-pass，09-16；09-17 更新）**：首跑 raw text 行內無 X-NER 標註且 alias 可能錯——錯 alias 仍在白名單內，模型可能輸出錯名；二跑（手補 X-NER / alias 修正）靠指紋變重算，auto 可覆寫，**人工 confirmed 的錯歸屬永不碰**——確認前須審。09-17 起「無標註」指行內無標籤（不再有獨立塊佔位）。

### 6. Tests Required

- `TestExtractBatchPersons`：命中／非 PERSON 忽略／無標籤回全量／空子集回全量。
- `TestRosterBlockFields`：fields 過濾＋未知占位過濾；`test_preflight_fixed_overhead_exceeds_budget_aborts`（available<=0）。
- `TestPerSubRosterPreflight`：per-sub 重算整合；`test_understanding_dialog_filter.py` 8 例（digest 上下文迴歸）。
- 既有 `§11 Tests Required` 全套迴歸（prompt 文本無專門單測，調度硬約束）。
- render 冒烟：dialog user 無裸 `$`、身份句恰一句、無 `$xner_block` 殘留；`book_synopsis` 只可作 setdefault 殘留，模板正文禁引用。

### 7. Wrong vs Correct

#### Wrong

```python
# parent-batch roster 一套到底：split 後子批人物已變，preflight 與送出不一致
sub_attributions, sub_nd = self._ask_attributions(system, sub, chars, digest, synopsis, roster_text)
# dialog 套翻譯共用預算：enriched 開銷 max 2194 必爆
budget = self.config.segment.max_chars_per_batch
```

#### Correct

```python
# 每 sub 重算子集＋roster，preflight 與送出同一份（09-17 決策 B）
subset = _extract_batch_persons(sub, characters)
roster_text = _roster_block(subset, fields=(...)) if subset_is_person else _roster_block(characters)
# dialog 專用預算（config.py:181），翻譯 1800 不動
budget = self.config.segment.dialog_max_chars_per_batch  # 4000
```

---

## 13. 未知值「不明」唯一字面契約（2026-09-17 `09-17-pragmatic-facet-merge`）

### 1. Scope / Trigger

- Trigger：改動逐章證據提取 prompt、vote_merge 裁決 prompt、或 unknown 值處理。
- 目的：統一未知值字面為「不明」，禁止 LLM 自造變體（如「未詳述」「未在本章直接描寫」）。

### 2. Convention: 未知值唯一字面 = 「不明」

**What**：所有 LLM prompt（逐章證據提取 + vote_merge 裁決）必須寫明：
未知值一律填「不明」，不得自造變體。Ingest 邊界漏斗（`_funnel_unknown_variants`）
把殘留變體歸一為「不明」；compound 值拆子句、丟棄含占位的子句、保留真實段。

**Why**：corpus 實證（`research/merge-dataset-review.md`）：
- `未在本章直接描寫` 出現 3×7 欄位
- `未詳述` 出現 8 個欄位
- 這些變體在投票中被當真值計票，導致 与野→未詳述 漏洞（抽樣 tie-break 接受非「不明」值）。

**正解**：
- Prompt 規則：未知 → 「不明」唯一字面。
- Ingest 漏斗：殘留變體 → 「不明」；compound 值拆子句保留真實段。
- 投票側 backstop：absence 集 = `None`/空白/`不明*`/`未知*`/`未在本章直接描寫`/`未詳述`。

### 3. Convention: facet-aware 歸併 prompt 規則

**What**：`VOTE_MERGE_CHARACTER_SYSTEM` 新增規則 9：
同 facet 互斥值才投票取一；不同 facet 並存值做 union（並存），不強行取一贏家；
未知值一律「不明」。

**Why**：pragmatics 7 欄位是不同 facet（tenor/deixis/stance/act/modality/register/target_voice），
跨章不同語境（如 ch5 電視正式 vs ch15 平輩口語）應並存，不該投票取一。

**邊界**：確定性 union（零 LLM）處理並存；LLM 只處理真正的同 facet 互斥衝突。

### 4. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| LLM 回「未詳述」/「未在本章直接描寫」 | Ingest 漏斗歸一為「不明」；投票側視為 absence |
| 抽樣值為 absence | tie-break 拒絕（不作為權威）→ 試 union → 仍無 → unresolved（LLM） |
| 平票 + 已知值 | 確定性 union（並存），零 LLM |
| LLM 回空 pragmatics dict | 逐子鍵從章節證據補救（R3 rescue） |

### 5. Tests Required

- `tests/test_canonical_vote.py::TestPlaceholderAbsence`：占位值 absence 判定 + ingest 漏斗。
- `tests/test_canonical_vote.py::TestUnionCap`：specificity 排序 + N=3 cap。
- `tests/test_canonical_vote.py::TestPragmaticsRescue`：LLM 回空時逐子鍵補救。

---

## 14. Reading 與 source-surface 分層契約（2026-09-17 `09-17-merge-prompt-kana-review`）

### 1. Scope / Trigger

- Trigger：改動 analyzer/merge/vote/glossary merge prompts 中 `reading`、`pragmatics.deixis`、`target`、aliases 的 schema 或裁決規則。
- 目的：防止「讀音 canonical metadata」與「源文表面證據」混界。實證根因見 task research：`ＯＬさん→オーエルさん`、`与野莉々子→よの`、`柊木静音→ひいらぎさん`、`羽根田あやめ→はねだせんせい`；另 `与野莉々子 pragmatics.deixis` 被 sampling tie-break 從 source-surface `アタシ` 改成 `あたし`。

### 2. Contracts

- `reading`：canonical 讀音 metadata。人名讀音以平假名全名為主；外來語轉寫等本無漢字訓讀者可用片假名。不得吸收章內可變敬稱、職稱、語氣拖音、急停、僅姓截斷、候選拼接或空格混入。
- `pragmatics.deixis`：人稱與稱呼的語用證據欄。可在 `$tgt_label` 描述中引用 `$src_label` source surface（如 `アタシ` / `あたし` / `お前` / `秀一くん`），引用時必須忠於源文 surface；不得被 `reading` 規則正規化。
- `target`：目標語 canonical/lexical mapping。`GLOSSARY_TARGET_BOUNDARY_POLICY` 只約束 target；不得拿 target 純中文規則去清洗 `deixis` 內的 source surface 證據。
- `aliases`：source surface evidence，不是固定中文譯文；可承載敬稱/表記變體，但不得反向污染 canonical `reading`。

### 3. Validation & Error Matrix

| 條件 | 行為 |
|---|---|
| `reading` 以 `さん/くん/ちゃん/先生/せんせい/教授/女史` 結尾 | prompt 要求留空或標待修；glossary merge apply 前去後綴 |
| `reading` 只有姓，且章證據含全名讀音候選 | 不得凍結為 canonical；留空或標待修 |
| `reading` 含多候選拼接（句號/空格混漢字等） | 不得凍結；留空或標待修 |
| `pragmatics.deixis` resolved 會改變假名 surface（如 `アタシ→あたし`） | 必須核對章證據/source surface；sampling tie-break 不得覆寫更強 surface 證據 |
| `target` 規則要求純中文 | 僅套 target；不套 source/reading/deixis 引用 |

### 4. Good / Base / Bad Cases

- Good：`reading="よのりりこ"`，`deixis="自稱「アタシ」，稱波多江為「秀一」"`。
- Base：無可靠全名讀音證據 → `reading=""`，保留 `source`/aliases/source-surface 證據，等待人工或 refine。
- Bad：`reading="ひいらぎさん"`、`reading="はねだせんせい"`、`reading="よの"`（全名證據存在時）、`deixis="自稱「あたし」"`（章證據多數為 `アタシ` 時）。

### 5. Tests Required

- Prompt-only wording changes不新增專門單測（調度硬約束）；靠既有 prompt/render、canonical vote、glossary tests 守 JSON/schema 與基礎契約。
- 若加 host/純函數歸一化（如 glossary merge apply 前去敬稱），用既有 glossary 測試覆蓋；至少驗證 `はねだせんせい→はねだ`、`ひいらぎさん→ひいらぎ`、無後綴透傳。

### 6. Wrong vs Correct

#### Wrong

```text
Force every kana to hiragana, then apply it to reading and deixis.
```

#### Correct

```text
Normalize only canonical reading metadata; preserve source-surface evidence inside pragmatics.deixis when surface itself carries voice.
```

## 15. B-for-all：target 承載合法渲染敬稱＋refine 出現文脈（2026-09-19 `09-19-refine-occurrence-context`，主上裁決）

### 1. Scope / Trigger
- `glossary.target`＝渲染後 surface 譯法（含合法敬稱如小姐/老師/先生），translator/polisher/reviewer 照讀；canonical 仍手工 `nlp-fix`。`refine` 出現文脈（前 5 hit × 前 6 段）治零上下文瞎猜。
  **[SUPERSEDED（消費端照讀語）by §16（2026-09-30 `09-30-glossary-contextual-phrasing`，主上裁決）：消費端改為「以 target 為語義與所指錨點，不必逐字照搬」；本節 refine 文脈與兩軌模型契約仍有效。]**

### 2. Signatures
- `GLOSSARY_REFINE_USER` ＋【出現文脈】`$occurrences` 槽（空串整段省略）；`build_occurrence_context(run_dir, term, max_hits=5, before=6)`（`nlp/grep.py` SSOT，固定 `skip_reviewed=False`）；`Refiner(client, config, run_dir=...)` 構造器注入。
- `GLOSSARY_REFINE_SYSTEM` 含 `$honorific_prosody_policy`（09-16 sync 漏接，09-19 補）；`Refiner.research` tier=strong（fast 瞎猜升檔）。

### 3. Contracts
- Boundary 收窄（2026-09-19 `09-19-glossary-surface-target-prompts` 更新）：
  - **舊裁決（superseded）**：合法渲染敬稱放行；註釋/語氣/韻律/角色說明/括號仍禁。Surface-PK 規則：source 含敬稱變體 → target 渲染該敬稱，note 記 canonical identity（例 `ＯＬさあん→OL小姐`）。
  - **現行裁決（2026-09-19）**：兩軌模型——canonical 軌（僅 understanding / character merge 可建立 canonical identity）；surface-PK 軌（source 含可觀測敬稱/韻律 surface → target 可承載 surface 效果，例 `ＯＬさあん→OL小姐～` 或 `OL小姐……`）。`classify_glossary_target_for_review` rule 3 豁免合法敬稱；`review_term_verdict`/`is_speech_marker` 垃圾閘門不動。
- I/O 審計：`config.llm.log_llm_io` 開時 CLI/web refine 經 `set_io_sink(store.log_llm_io)` 留 request/response 成對行；預設關零行為變化。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 零 hit | 文脈塊省略，無懸空標題 |
| 已審全覆蓋 | 仍出文脈（證據語義≠review 隊列；`skip_reviewed=False`） |
| refine 無 key | research 回 None → 200 `no_suggestion`（吞錯可觀測，另見 §10 對應修向） |

### 5. Good / Base / Bad Cases
- Good（2026-09-19 更新）：`ＯＬさあん`→`OL小姐～` 或 `OL小姐……`（さん拖音識別＋小姐配對＋note 記 canonical identity 與 surface 說明）。
- Base：零 hit 術語 prompt 無文脈塊。
- Bad：builder 誤用 `skip_reviewed=True`（全審術語永遠零文脈，09-19 實測事故）；handler 預持 run 鎖（fcntl 死鎖，同任務 speech_web 前例）。

### 6. Tests Required
- 構造器單測（封頂×2＋零 hit）；prompt 模板只調既有迴歸期望（禁新 prompt 單測）；tier 斷言跟隨（`test_glossary_refine_is_strong`）；I/O sink flag 開/關兩測。
- 全量 pytest 4 既有敗（test_docx×2、review_loop_integration、term_type_guide）與本節無關，見任務 context。

### 7. Wrong vs Correct
```python
# Wrong：證據用 review 隊列語義，review 過的等於沒見過。
occurrences = grep_term(term, run_dir)  # skip_reviewed=True 預設，全審術語零文脈

# Correct：證據蒐集固定全量。
occurrences = grep_term(term, run_dir, skip_reviewed=False)
```

## 16. Glossary target = 語義與所指錨點（2026-09-30 `09-30-glossary-contextual-phrasing`，主上裁決）

### 1. Scope / Trigger
- 改動 `trans_novel/agents/prompts.py` 中 glossary 相關 prompt 模板：translator / polisher（polish/expand/drill）/ reviewer / review-agent / arbiter / fixer / title-translator / `GLOSSARY_TARGET_BOUNDARY_POLICY` 消費者描述。
- 契約核心：glossary `source→target` 是**語義與所指錨點**，非逐字模板。專有名詞（PERSON/GPE/ORG）保持所指一致；敬稱/頭銜（TITLE）與描述性詞條（姿態/動作/狀態/擬聲）可依場景/目標語語用/書中語體做**情境化措辭**。

### 2. Signatures
- `TRANSLATOR_SYSTEM` 規則 3：「固定譯法」→「語義與所指錨點」＋專有名詞 vs 描述性詞條區分。
- `TRANSLATOR_USER` 標題：「（必須遵守）」→「（語義與所指參考）」。
- `REVIEWER_SYSTEM` 術語定義：所指/身份漂移判 terminology；描述性詞條的合理情境化措辭不報錯，源文關鍵姿態/動態遭抹除時報 mistranslation。
- `POLISHER_SYSTEM` / `POLISHER_EXPAND_SYSTEM` / `POLISHER_DRILL_SYSTEM`：「嚴格沿用…固定譯法」→「參照…語義與所指錨點」。
- `POLISHER_EXPAND_SYSTEM` 規則 1（line 486）：「固定譯法」→「語義與所指錨點」。
- `REVIEW_AGENT_SYSTEM`：新增「描述性詞條…不填 consistency」行。
- `REVIEW_ARBITER_SYSTEM`：新增「描述性詞條…不形成硬一致性衝突」行。
- `REVIEW_FIXER_SYSTEM`：新增「描述性詞條…不必逐字照搬」行。
- `REVIEW_FIXER_USER` 標題：「（必須遵守）」→「（語義與所指參考）」。
- `TITLE_TRANSLATOR_SYSTEM` 規則 3：「嚴格遵守…固定譯法（人名/地名/術語全書一致）」→ 敬稱/頭銜/描述性詞條可情境化措辭。
- `GLOSSARY_TARGET_BOUNDARY_POLICY`：「translator/polisher/reviewer 照讀」→「以 target 為語義與所指錨點…不必逐字照搬 target 字串」。

### 3. Contracts
- **專有名詞**（PERSON/GPE/ORG）：所指一致，全書同一所指用同一譯法。
- **描述性詞條**（姿態/動作/狀態/擬聲）：target 是語義錨點，可視場景/語體/語用調整措辭，不要求逐字一致；不得增添原文未支持的細節，不得抹除原文已有的關鍵姿態/動態。
- **敬稱/頭銜**（TITLE）：可視角色關係/場景/全書文風調整（如「老師」vs「先生」vs「小姐」）。
- **JSON 輸出形狀、模板變數契約、`render_glossary()` 資料形狀契約**：不動。
- **不新增 prompt 專門單測**（調度硬約束）；靠既有迴歸測試守衛。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 專有名詞所指漂移 | reviewer 判術語錯誤 |
| 描述性詞條情境化措辭 | 不屬術語錯誤，reviewer/arbiter 不填 consistency |
| 描述性詞條譯文丟失 target 明確承載的詞義（如姿態/動態被抹除） | reviewer 判 mistranslation |
| 敬稱/頭銜依場景/文風調整 | 不形成硬一致性衝突；surface-PK target 仍是合法譯法候選，非污染 |
| 語氣 issue | consistency 必空（既有契約不變） |

### 5. Good / Base / Bad Cases
- Good（主上原例）：`全裸で仁王立ちしていた` 可依場景譯「一絲不掛地岔腿站著」或「他一絲不掛，雙腿岔開，就這麼大剌剌地站在那裡」——姿態/態度不被固定譯名淡化；`ぶるんぶるん` canonical 記「有重量感地大幅反覆擺蕩」，正文依物體/場景選「晃蕩」「甩動」「彈晃」。
- Base：本批原文未出現的 glossary 詞條不得增譯進正文（`TRANSLATOR_SYSTEM` 規則 3）。
- Bad（主上原例）：`全裸で仁王立ちしていた` 只譯「一絲不掛地昂然而立」而淡化場景所需姿態；或把專名譯成另一人物，造成所指漂移。

### 6. Tests Required
- 既有 `tests/test_glossary.py` / `tests/test_style_vote.py` / `tests/test_review_polish.py` / `tests/test_review_agent.py` 守 JSON/schema 與基礎契約；不新增 prompt 專門單測。

### 7. Wrong vs Correct
```python
# Wrong：全裸で仁王立ちしていた → 一絲不掛地昂然而立（主上提供的場景對照：姿態被淡化）

# Correct：target 是語義與所指錨點，專有名詞保持一致，描述性詞條可情境化
```

## 17. Translator prefix 批級/章級 grep 契約（2026-10-22 `10-22-batch-grep-prefix`，主上定案）

翻譯 user prompt 的注入集合從「章級快照全包」改為 grep-driven：

1. **術語（batch 內事）**：`Translator._filter_batch_terms`（translator.py）在 `_call_batch` 開頭以 `GlossaryStore.terms_in(terms, "\n".join(sources))` 過濾（NFKC + source/alias 命中 + provisional 跳過，SSOT）。匹配性質＝性質選擇（grep），非長度截斷——LLM 輸出保護原則的「截斷餵給 LLM 的 INPUT」豁免類。`chapter_term_snapshot` 保留為章級候選池。
   **2026-10-25 擴及 review/polish**（`10-25-review-budget-glossary-bloat`）：`Reviewer` 逐 chunk、`Polisher.rewrite` 逐子批執行同一 `terms_in` 過濾；`ledger`（`cfg.llm.max_tokens`）已配置時，渲染後 prompt 另須通過 `input_budget_for(ledger, CLAMP_FLOOR)` 折半。估算與實送共用 `Reviewer.build_messages` / `Polisher.build_messages`（同一份渲染，禁第二份估算渲染——本事故根因即估算與實送漂移）。`ledger` 未配置 = LEGACY，注入與塊邊界皆 byte 等價。
2. **角色（chapter 內事）**：`pipeline/translation.py::_chapter_mentioned_characters`——`char_keys(c, include_target=False)`（source+aliases，**不含 target**，OQ1 主上定案）任一鍵 NFKC 命中章文本即入選；章首算一次、章內各批共用 → rich/lock 區塊跨批 byte 穩定，護前綴快取。
3. **SUPERSEDED**：`09-06-translator-rich-dedup` 的「非當批說話人只留身份短行、不進 rich」批級篩除已由本契約取代（角色=章級 grep）；`render_pragmatics_lock` 的逐段 speaker/status 邏輯（unresolved/mixed 豁免、speaker 三鍵 include_target 口徑）**不變**。
4. **重試拆半**：整批 `AlignmentError` 用盡 `align_retry_limit` 前一搏（attempt 3，config=3）按下標中點拆兩半各呼一次，成功半 zip 回填原下標；`align_retry_limit<=1` 維持原路徑。半批不遞歸深拆（YAGNI）。
5. **兜底可觀測**：`translate_batch(on_align_fallback=…)` 進逐段兜底前恰呼一筆 → `batch_align_fallback` 事件（見 logging-guidelines）。整批 path 與拆半 path 各自**至多一筆**，不得雙記。
6. prompt 模板文本零改動（translator_system/user 不動）；行為測試靠 `tests/test_translator_prefix_filter.py`（僅確定性邏輯，禁新增 prompt 模板測試檔）。

## 18. GlossaryExtractor aliases 硬規（2026-10-22 `10-22-extractor-alias-surface-gate`，主上定案）

- **契約**：aliases 只收同一指涉在【本章原文】中字面過詞形的原形寫法（全名/簡稱/變體字形）。dirty 四類拒收：a. target 語言譯文詞族（如 樱乳 aliases=[美乳,酥胸]）；b. 別條術語的 source/canonical 原文名（交叉引用進 note）；c. 語義說明/家族統一建議（merge 側職責）；d. 括號註/斜杠拼接。允許為空，輸出前逐 alias 自檢「原文本體有無此詞形」。
- **依據**：19:00 run 實證 13 條提案 10 條污染（research 见 `archive/2026-10/10-22-batch-grep-prefix` 的 alias 放大器.Data：R1 批級 alias-grep 拿譯文詞掃簡中源文 → 跨段誤配注入）。
- **執法位置**：`GLOSSARY_EXTRACTOR_SYSTEM` 條款（item 2 內嵌）+ schema 行一句話同步；`prompts.py:112` 共享邊界政策不動。
- **主上定案**：舊庫 aliases 清洗遷移不做（殘存誤配面已知並封存）；確定性守閘 stop rule——重啟後一章樣本污染率仍 >50% 才升級，重現才開案。
- **驗收**：重啟 pipe 跑一章抽樣污染率 <20%（基線 10/13 在任務 research 檔）。

## 19. GlossaryExtractor dump note 截斷（2026-10-22 `10-22-extractor-dump-batch-grep`）

- **契約**：`render_glossary(terms, *, note_max_len=None)`——note 超上限截補『…』，keyword-only 預設 None 後向相容；只有 extractor dump 端（`glossary/extractor.py`）傳 `note_max_len=24`，其餘 8 個呼叫點行為零變化。
- **定性**：INPUT 側截斷＝LLM 輸出保護原則許可例外；db/匯出/merge 的 note 本體保持全文，嚴禁把此例外溢出到 output 側。
- **實證**：era 分層（`tasks/10-22-extractor-dump-batch-grep/research/dump-era-evidence.md`）——terms_in 過濾後命中集仍佔全表 44%，行長大頭是 note 內嵌『本批出現於』引用；24 字上限預期中位 32k→~12k，實縮回放待 `pipe_p1.sh` 重啟一章收數。
- **槓桿不取**：top-N 命中上限（丟錨風險無實證）、glossary 家族合併（另案）。

## 20. USER 模板穩定區前置契約（M1b，2026-10-22 `llm-redundancy-fix`）

- **契約**：會重複呼叫的 USER 模板（`CANONICALIZE_USER`、`VOTE_MERGE_CHARACTER_USER`、
  `VOTE_MERGE_TERM_USER`、`VOTE_MERGE_TERM_BATCH_USER`）Section 佈局必須
  **穩定區在前、動區（per-呼叫變化）最後**——vLLM chained-block prefix cache
  以最長公共前綴命中；動區在前會整段失效（200k manual map + aliases 每次 miss，
  實證 79 次 canonicalize 10.3M chars 幾乎全 miss）。
- **現行序**：
  - `CANONICALIZE_USER`：`book_brief → existing（manual map）→ glossary_aliases
    → sampling → char_sources → term_sources`（delta 名單最後）。
  - `VOTE_MERGE_*_USER`：`book_brief →（per-叢/詞 canonical/aliases/證據/
    投票/裁決/FILL_RULE 動區，內部相對次序不變）`。
- **近零語意變化（誠實邊界）**：純 Section 次序對調，零文字/schema 改動；
  模型對 Section 順序有 recency 效應，行為非位元組級不變——以既有回歸測試
  （`test_style_vote.py` 內容子串 pin）+ 下輪 translate 實跑對拍為驗收邊界。
  禁新增 prompt 專門測試檔（主上硬約束）。
  禁新增 prompt 專門測試檔（主上硬約束）。
- **未來新模板遵循**：新 USER 模板一律穩定區在前；動區/待裁決區塊放尾端
  （「上述 JSON」類指涉若指向 system schema 則不受 USER 內排序影響——
  指涉契約要在 design 記錄）。

## 21. 標題批 prompt 注入與請求預算契約（2026-10-23 `10-23-title-batch-glossary-overflow`，主上定案）

### 1. Scope / Trigger

translate_titles（`pipeline/translation.py`）是 LLM 請求的第四條管線（正文 translate /
review / polish / **titles**）。本節固化其四項契約：術語/角色批級 grep、逐章摘要對位、
請求 token 預算拆分。事故實證：4018 條全表渲染 408,035 字符 ≈ 180,001 tokens >
vLLM `max_model_len=180000` → `title_translate` 階段 400 敗。

### 2. Signatures

- `_titles_batch_characters(characters, titles_text) -> list[dict]`——批級角色 grep。
- `_titles_batch_digests(batch_items, digests_by_entry_id, chapter_digests) -> str`——
  摘要按 pending 項位置一一對應（TOC 項 `toc_entry_id` 反查、spine 章按 index、
  無對應章 → 空行保位）。
- `estimate_prompt_tokens(system, user) -> int`——`ceil(chars / _PROMPT_CHARS_PER_TOKEN)`。
- `_split_title_batch(batch, render_batch, budget_tokens) -> list[list[...]]`——折半遞歸。
- `TranslationService._probe_server_window(store) -> int | None`。
- prompt 模板：`TITLE_TRANSLATOR_USER` 增 `$characters_rich`（零命中 setdefault "" 省略）；
  `$digests` 槽位既有、由 translate_titles 開始填充（此前恆空）。

### 3. Contracts

- **注入集合 = grep 命中，非全表**：術語 `GlossaryStore.terms_in(snapshot, titles)`
  （snapshot=`all_terms()` 循環外 1 次，rowid 序緩存契約不動）；角色
  `char_keys(c, include_target=False)`（source+aliases NFKC，不含 target，同 §17 OQ1 口徑）。
  兩者皆 SSOT matcher，禁止另寫。
- **預算基準 [LEGACY → Option A，2026-10-23 主上定案]**：
  LEGACY（`10-23-title-batch-glossary-overflow` 當時）：`input_budget = max_model_len − reserve`
 （`reserve = cfg.llm.max_tokens or 0`），探針即拆分基準。
  Option A（`10-23-qa-understanding-glossary-overflow` 起）：`cfg.llm.max_tokens` 重釋為
  **單請求 input+output 總帳 ledger**（本地 vLLM 單進程 200k，兩併發進程各分 100k，
  必須被尊重）；split 基準只依賴 ledger（`input_budget_for(ledger, output_need)`），
  與 probe 解耦。probe 降級為服務端現實校驗（`ledger > max_model_len` →
  `prompt_over_server_window` warn-only；探針自身失敗 → `prompt_budget_probe_failed`
  後 ledger 路徑繼續、LEGACY 路徑保持 raise）。共享實現見 §22。
- **字符→token 保守估**：`_PROMPT_CHARS_PER_TOKEN = 1.4`（2026-10-24 校准：
  术语表实测 ≈2.27 字符/token；CJK 译文散文实测 92,092 字符 ≈ 63,709 tokens
  （≈1.45）——旧值 1.5 在散文面低估 3.8%，改取 1.4（低于已观测最密 1.45，
  留约 3% 余量）；取小值使估計 ≥ 真實 → 拆分偏多，安全方向）。
- **摘要**：來=`chapter.meta["source_digest"]`（prepare 預掃 `synopsizer.digest_chapter`
  落盤產物；標題階段零新 LLM 調用）。LLM 輸出保護：原樣傳入，無長度上限；
  不做 grep 過濾（按章對位，非文本匹配）。

### 4. Validation & Error Matrix

- 探測失敗/缺 `max_model_len` → `prompt_budget_probe_failed` 事件 + ValueError（fail loud，
  不猜測；此時後續 LLM 調用本也必敗）。
- `input_budget <= 0` → `titles_budget_invalid` 事件 + ValueError。
- 單條標題批仍超預算 → ValueError（帶 chars/est/budget 數字；配置/數據錯誤不靜默截斷）。
- 實際發生拆批 → `titles_batch_split` 事件（before/after 批數，至多一筆/調用）。
- 客戶端無 `base_url`（離線 FakeClient）→ 探針回 None → 回退既有 40 項/4000 字符粗分
  （唯一許可的靜默回退點）。

### 5. Good/Base/Bad Cases

- **Good**（實測本書，2026-10-24 按 ÷1.4 重算）：40 目錄項 + 136 條術語子集 +
  部分 digest → user 21,295 chars，est 15,211 ≪ 總帳（ledger 100,000，
  split 預算 95,904），單批直送。
- **Base**：零命中批（無術語/角色/摘要）渲染 = 現狀 byte 相容。
- **Bad**（已被本節禁止）：`glossary_text = render_glossary(glossary.all_terms())`
  塞進任何按批重用的小請求——術語塊只許按批命中子集。

### 6. Tests Required

- `tests/test_title_batch_budget.py`（僅確定性邏輯，遵守「禁新增 prompt 模板測試檔」硬約束）：
  estimate ceil 邊界、折半遞歸（render 調用次數斷言＝重算子集）、單條超限 ValueError、
  char grep 三態（source/alias 命中/target 不參與/零提及）、digest 對位反查與全空回退。
- 回歸：正文 translate/review/polish 既 تست 不得受 $characters_rich setdefault 影響。

### 7. Wrong vs Correct

#### Wrong
```python
# 每批標題注入全量術語表（4018 條 → 408,035 字符 → 400）
glossary_text = prompts.render_glossary(glossary.all_terms())   # 循環外全表
user = prompts.render("title_translator_user", glossary=glossary_text, ...)
```

#### Correct
```python
terms = glossary.all_terms()                     # 快照 1 次（循環外）
for batch in batches:                            # 每批命中子集
    subset = GlossaryStore.terms_in(terms, "\n".join(titles))
    user = prompts.render("title_translator_user",
                          glossary=prompts.render_glossary(subset),
                          characters_rich=rich or "", digests=digests_text or "", ...)
```

同族注入口（已修，見 §22）：`agents/consistency.py:49`、
`pipeline/understanding.py:1060` 的 `terms_active()` 全表渲染——實測 408k 字符 ≈
est 272,024，同屬 400 溢出家族；consistency 套用本節批級 grep + 分塊模式，
understanding 雙胞胎實現已刪除（R2-Delete）。

## 22. 共享請求預算模塊與一致性分塊契約（2026-10-23 `10-23-qa-understanding-glossary-overflow`，主上定案）

### 1. Scope / Trigger

`trans_novel/llm/budget.py`：三站（titles / consistency / understanding-legacy）共用的
請求預算實現 + `LLMClient.complete` 一次接線覆蓋全部調用。事故實證同 §21
（全表 408,035 字符 ≈ est 272,024 ≈ 總帳 100,000 的 2.7 倍）。

### 2. Signatures

- `estimate_prompt_tokens(system, user) -> int`（自 translation.py 遷入，原签名不變；
  `translation.py` 留 re-export 保測試導入路徑）。
- `estimate_messages_tokens(messages) -> int`——base.complete() 接線用（D1：全消息求和）。
- `split_batch_by_budget(batch, render_batch, budget_tokens, *, item_label="批次")`——
  折半遞歸泛化；`translation._split_title_batch` 改薄殼（`item_label="标题批"` 保文案）。
- `input_budget_for(ledger, output_need) -> int`——split 基準；`<= 0` fail-loud。
- `clamp_output_tokens(max_tokens, est_input, ledger, floor=4096) -> int`——兩分支：
  顯式原樣或 fail-loud（floor 不殺顯式小參數）；None 派生 `ledger − est`，
  不足 floor fail-loud。無 clamp 專用事件（I/O 審計已記生效值）。
- `probe_server_window(store, client) -> int | None`——模塊級 1-slot 緩存
 （key=base_url，成功才寫）；無 base_url → None；失敗事件 + raise
  （ledger 路徑調用方 catch 後 warn-only 繼續，LEGACY 路徑保持 raise）。
- `LLMClient._ledger_tokens() -> int | None`——讀 `self.cfg.max_tokens`
 （`FakeClient` 無 cfg → None → clamp 恆等，fake 路徑零 churn；未配置 → 恆等，D4）。

### 3. Contracts

- **ledger = `cfg.llm.max_tokens` = 單請求 input+output 總帳**（Option A）；
  clamp 位於 replay-key 計算之前（key/日誌/審計一致記生效值）。
- **consistency 分塊**：摘要改結構化塊 `[(label, snippet)]`（600 字/章上限不變，
  空摘要章跳過）；按章序連續成塊、相鄰塊 1 章重疊；逐块 `terms_in` 命中子集 +
  cheap 請求 → `issues` 以 `(where, type, detail)` 精確三元組 dedup 合併；
  任一塊失敗 → 事件後繼續、最終 raise（agent 層 fail-loud；
  `review_workflow.run_consistency_qa` 轉為 `consistency_qa_error` + 返回 []，
  管線層保持韌性）。事件：`consistency_scan_split`（>1 塊才落）、
  `consistency_scan_chunk` / `consistency_scan_chunk_failed`。
- **understanding R2-Delete**：`_translate_titles` 零生產調用（僅兩測試點）→
  整函數刪除，標題唯一入口為 `TranslationService.translate_titles`；
  相鄰章 digest 窗口能力隨之退役（死代碼能力，不隨遷）；
  `tests/test_orchestrator.py` 相鄰章斷言同刪（契約變更）。
- **漂移檢測語義錨點**：术语漂移 = 摘要譯文 vs 表內 target 單一 SSOT 對照，
  分塊無損；跨章代詞/文風跨塊自比對降級為重疊章可見對（誠實邊界，不入硬閘）。

### 4. Validation & Error Matrix

- 實測收減（本書真實語料）：全表 408,035 → 命中子集 697 條 / 82,600 字符
  （20.2%，僅記信息項）；單塊 est 61,375 ≤ budget 95,904；
  est + 輸出下限 65,471 ≤ 總帳 100,000（且 ≤ 探針 180,000 窗口）。
- 回歸：`tests/test_title_batch_budget.py` 零改寫（純函數）；
  受 Option A 影響的是 provider-cfg 測試（全局回退期望值改為 `ledger − est`）；
  FakeClient 路徑（無 cfg）行為不變。
- 回滾點：revert `llm/budget.py` 新檔 / consistency.py / understanding.py +
  translation.py re-export；無 db/manifest 結構變化。

## 23. Regional 參考塊注入（2026-10-24 `10-24-localization-tw-integration`）

### 1. Scope / Trigger

`trans_novel/regional/` 與 `Config.regional`；改動 translator／title／review／polish／
glossary producer 的 vendor 規範注入時必讀。

### 2. Contracts

- `regional.enabled` 預設 false；false 時 `Agent.regional_block == ""`、
  `regional_lookup is None`，所有 prompt bytes 與舊版相同。
- **system block append-only**：`Agent._with_regional_system` 在 `prompts.render()` 後
  附加；**不新增模板 placeholder**。`$regional_terms` 草案已作廢，避免空 slot
  改變既有 template bytes。
- **user rows append-only**：`Agent._with_regional_terms` 只在命中非空時附加
  `【區域用語參考（僅列本批命中；依語境判斷，不硬套）】`；零命中不改 user。
- **pair 過濾**：`RegionalContext.rows_for(src,tgt,text)` 只查
  `zh->zh_TW`／`ja->zh_TW`；非 zh_TW target 回空。不得把 zh rows 給 ja 任務。
- **stage 文件**：`compile_stage` 以 shell 開頭、固定 file_id 順序；未知 file_id 是
  配置錯誤；單檔缺失跳過、全缺回空。vendor 全文不得進 `$lang_guidance`。
- **權威順序**：本地 `PUNCT_RULE`／`PRAGMATIC_FAITHFULNESS`／glossary 錨點／
  角色語用鎖 ＞ vendor 參考；shell 已寫明。

### 3. Injection points

- `translator._call_batch`：system 在 NLP/INLINE/PRAGMATICS 追加前；user 以當批
  source 命中。
- `translation.render_title_batch`：system `runtime.regional.block("title")`；
  user 以標題文本命中。
- `reviewer.build_messages`／`review_result`：**不載 vendor block、不載
  regional rows**（review stage 空）。
- `ReviewAgentLoop`／`ReviewConflictArbiter`：**不接 regional**；不得因
  `stage_files.review` 或 rows 命中而追加任何參考區塊。
- `ReviewFixer`：**不接 regional**；fixer 只看 source/current_target 與
  issue 證據。
- `polisher` 三模式、`glossary extractor/history`、`analyzer canonicalize/vote`：
  system block；無 rows。
- 已知缺口：CLI 直接建構的 `glossary.refiner.Refiner`／`GlossaryMerger` 尚未自動
  掛 regional context。
- **`$honorific_prosody_policy` 只在 `src=ja` 注入**；zh/en 來源為空字串，
  不得把日文敬稱政策塞進中文審校/翻譯 prompt（2026-10-25 修正）。

### 4. Validation

```bash
uv run pytest tests/test_regional.py tests/test_newfeatures.py -q
uv run trans-novel regional-build --vendor <vendor> --db <temp>
```

- `tests/test_regional.py` 覆蓋 loader/manifest/store/context/runtime 與 zh/ja pair
  隔離、簡體 variant、enabled/disabled byte 行為。
- review isolation 必須直接斷言：reviewer／loop／arbiter／fixer 的 messages
  不含 `【區域用語參考`，也不含 vendor `【參考文件`；不可只用
  `regional.enabled=false` 間接覆蓋。
- 新 guide 後 ja→zh_TW translate system 實測 5,797 chars；舊 100k 探針的
  translate 完整組 est 48,303／餘裕 51,697 是 guide 擴充前數字，需重測，
  不得直接沿用。

### 5. Good / Base / Bad Cases

- **Good**：`target_langs=[zh_TW]`、`stage_files={}`；translator 只帶本地
  guide＋命中 rows；title 同理；reviewer/fixer/loop/arbiter 完全無 regional
  區塊。
- **Base**：`regional.enabled=false`；所有 block 空、lookup None；prompt bytes
  與舊版相同。
- **Bad**：把 vendor 全文塞 `$lang_guidance`；把 regional rows 注入 review
  路徑；或把 `japanese.md` 無條件給 zh 任務。

### 6. Tests Required

- `tests/test_regional.py`：translator/title 有 rows、review 路徑無 rows；
  config opt-in review 仍無 vendor；`zh` 來源不含日文敬稱政策。
- `tests/test_newfeatures.py`：`TARGET_ZH_TW_RULE`／`$target_usage` 在
  translator/reviewer/polisher/title 模板均可渲染；pair guide 只對 zh_TW 生效。
- `llm_request_logs.jsonl` 生產驗證：`【台灣用語規範包`、`【參考文件：`、
  `【區域用語參考` 的 review 段計數為 0。

### 7. Wrong vs Correct

#### Wrong

```python
# review 路徑把命中的 regional rows 塞進 user
rows = runtime.regional.rows_for(src, tgt, "\n".join(sources))
user = f"{user}\n{render_terms(rows)}"
```

#### Correct

```python
# review/fixer/loop/arbiter 不接 regional；rows 只給 translator/title
messages = reviewer.build_messages(sources, targets, glossary_terms=terms)
```

---

## 24. 情緒增益檔位 emotion_gain（2026-10-27，任務 10-27-emotion-gain-profiles）

### 1. Scope / Trigger
- 觸發：改動翻譯/審校判準、情緒顯化許可、或新增強度檔位時必讀本節。

### 2. Signatures
```python
# trans_novel/config.py（檔位值 SSOT）
EMOTION_GAIN_PROFILES = ("faithful", "amplified", "loud")
EMOTION_GAIN_DEFAULT = "faithful"
Config.emotion_gain: str = "faithful"     # from_dict 讀 language.emotion_gain；非法值 ValueError fail-loud
# trans_novel/agents/prompts.py（文案 SSOT）
EMOTION_GAIN_FAITHFUL / EMOTION_GAIN_AMPLIFIED / EMOTION_GAIN_LOUD   # 全繁中判準
EMOTION_GAIN_CLAUSES: dict[str, str]      # 鍵集合＝config.EMOTION_GAIN_PROFILES（tests/test_config.py 守衛防漂移）
emotion_gain_clause(profile) -> str       # unknown/空白 → faithful fallback；八呼叫端一律經此
render(..., emotion_gain_clause=...)      # setdefault faithful；呼叫端以 config 值覆蓋
```

### 3. Contracts
- **判準本質**：譯文新增可驗證內容必須有**原文形式層直接錨點**——不是字數/信息量。
  三檔皆禁事實層放大（人物/因果/時空/數量）與曖昧指涉定型。
- **三檔語義**：`faithful`＝低承諾重建（`あっ→糟了` 型顯化**仍屬 added 可報**）；
  `amplified`＝允許並鼓勵把形式手段承載的心理狀態顯化為目標語具體語言
  （`あっ→糟了`、`嗚呼……覚悟→「啊……完了……」` 不算 added），原譯過淡以
  missing/語用損失報告；`loud`＝amplified 基礎上允許跨句情緒標記強化與
  R-18 氛圍段增密。
- **注入面**：8 個 system 模板（translator / polisher×3 / reviewer /
  review_agent / review_arbiter / review_fixer），佔位 `$emotion_gain_clause`
  固定緊接 `$honorific_prosody_policy` 之後；文案全靜態（快取契約）。
- **不注入**：glossary refine（術語不承載情緒）。reviewer `added` 定義句與
  translator 規則 1 均指向檔位判準（互參）。
- **回退**：未配置/非法/空白 → faithful；helper 收口，呼叫端不得各自映射。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| `language.emotion_gain=faithful` 未配置/非法值 | faithful 預設（未配置）；非法值 ValueError |
| 未知名經 `emotion_gain_clause()` | fallback faithful 文案 |
| faithful 檔 `あっ→糟了` | added 可報（低承諾閘） |
| amplified/loud 檔同案例 | 不算 added；`バ` 事實層新增仍報 |
| 原文情緒形式被譯文抹平 | 兩檔皆數 missing/mistranslation |

### 5. Good / Base / Bad Cases
- Good：loud 書 ch5 seg40 `嗚呼……と覚悟を決める→「啊……完了……」` 重審不再報 added
  （reviews/review-20261027-143028-855226 實證）。
- Base：構造集兩檔差分驗證方向正確、D 組命題型增譯兩檔 3/3 攔
  （task research/step4-report.md）。
- Bad（禁止）：跳過 helper 在呼叫端硬寫檔位→文案映射；事實層因 amplified 豁免。

### 6. Tests Required
- `tests/test_config.py::test_emotion_gain_*`：非法值 ValueError、
  三檔↔prompt clause 集合相等守衛。
- prompt 模板無專門單測（ORCHESTRATION 約束）；render smoke 內嵌於任務 scratch。

---

## 25. zh_TW 標點契約：正典引號「」＋ prompt 分流（2026-10-27 `10-27-zh-tw-punct-rules`，主上定案）

### 1. Scope / Trigger
- 觸發：改動 `postprocess/punct.py`、`PUNCT_RULE*`、或任何「引號/標點」相關 prompt 文案與後處理時必讀。
- 核心：本專案 target 只有 `zh_TW`（`config.py:352` 預設 `["zh_TW"]`；regional 只支援 `ja->zh_TW` / `zh->zh_TW`）。
  **不得把大陸（zh）標點慣例套到 zh_TW 輸出。**

### 2. Signatures
```python
# trans_novel/agents/prompts.py
PUNCT_RULE     : str   # 簡體大陸版；僅 tgt 非 zh_TW（如 zh）時注入
PUNCT_RULE_TW  : str   # 台灣繁體版；正典「」『』、句讀，。！？：；、省略號 ……、破折號 ——
render(name, *, src="ja", tgt="zh", **kwargs) -> str
    # punct_rule ← PUNCT_RULE_TW if langprofile.is_tw_target(tgt) else PUNCT_RULE
# trans_novel/postprocess/punct.py
normalize_zh(text) -> str
normalize_zh_segments(texts, continuations=None, sources=None) -> list[str]   # 名稱保留，語義已改 zh_TW
count_missing_dialogue_quotes(texts, sources, continuations=None) -> int
restore_missing_dialogue_quotes(target, source) -> tuple[str, bool]
logical_group_spans(count, continuations) -> list[tuple[int, int]]
```

### 3. Contracts
- **引號正典**：「」『』 原樣保留；**禁止**再轉成彎引號 “”‘’（舊 `_convert_quotes` 的
  `maketrans({"「": "“", ...})` 已移除，勿復活）。
- **反向收斂**：彎引號 “”→「」、‘’→『』；撇號例外——詞內/詞尾撇號（前一碼為 ASCII
  字母數字）保留 `’`（`James' book → James’ book`）。
- **直引號**：`"` 依出現次序交替配對為 「」；`'` 為 『』，詞內撇號不改狀態。
- **不變項**：半角 `,.!?:;` 緊鄰 CJK → 全形（`9.11`、`Mr.王` 不誤傷）；`...`/`。。。`/`・・・`/`…`
  → `……`；`--`/`—` → `——`；`cont` 續段狀態傳遞；普通段不污染下段。
- **`_CJK` 字元集**：必須含 「」『』（否則 `」，` 不轉全形、`」 他` 不去空白）。
- **幂等**：同一輸入重複 normalize 結果不變（「」→「」、"→「」後不再變）。
- **注入面**：`render()` 是唯一注入點；53 個模板（`len(_DEFAULTS)` 實測）中 6 個產文 system 帶 `$punct_rule`
  （translator / review_fixer / polisher / polisher_expand / polisher_drill / title_translator），
  其餘 48 個豁免（見 `10-27-zh-tw-punct-rules/research/punct-rule-coverage.md`）。新增產文模板時照此清單加佔位。
- **下游引號計數同步**：`agents/review_fixer.py:73-79` `_dialogue_quote_pairs` 已同時計
  `"`、`“”`、`「」`——改引號字形時必須確認此處仍能數到，否則「Fixer 丟對話邊界」守衛會失效。
- **確定性補引號（`10-28-seg55-quote-loss-rootcause`，2026-10-28）**：翻譯端會整段不回引號
  （實證：漏失段 **295/312（94.5%）在 Translator 原始回應即無引號**，非下游洗掉，
  見 `llm-io-forensics.md`）。因此 postprocess 允許**唯一一種增字**：
  邏輯段源文為完整對話外殼 `「…」`、而譯文**完全不含** `「」『』“”‘’"'` 任一字形時，
  補 `「`（組內首段）與 `」`（組內末段）。契約要點：
  - **三條件全成立才補**；源文 `「…」他說…`（外殼後還有敘述）與行內詞語級
    `…、「恋バナ」…` **一律不補**（實測行內型全書僅 1 段，不做語義級插入）。
  - **只加首尾字元**，不刪、不截斷既有譯文（LLM 輸出保護原則）。
  - **先補再規範化**：補引號發生在 `_normalize_with_quote_state` 之前，標點規則照常處理整段。
  - **幂等**：補完後譯文已有引號 → 條件②失敗 → 再跑不變（21 章全量回放實測冪等）。
  - **判「有無引號」必須測全集合** `_QUOTE_GLYPHS`；只測左引號會把 `」`-only／‘’ 誤判為漏失。
  - **向後相容**：`normalize_zh_segments(..., sources=None)` 行為與舊版**逐字相同**；
    呼叫端（`pipeline/translation.py:740-778`、`annotations.py:208-217`、`docx_styles.py:187-196`）
    一律傳 `sources`。傳入的 `texts` 列表不得被就地修改。
  - **偵測閘**：章末經 `runtime.log_event` 寫 per-book `events.jsonl` 事件
    `punct_dialogue_quotes_restored {chapter, candidates, repaired}`；新書 `candidates`
    非 0 即代表翻譯端不合規仍在發生（gate 語義，非錯誤）。
  - 實測回放（唯讀）：本書 `candidates=242`、`repaired=242`、零引號邏輯段 `3549→3307`、
    以「開頭邏輯段 `0→2939`（2697 為 “” 字形收斂 + 242 為補回）。
- **診斷邊界（`10-27-zh-tw-punct-rules` 實證）**：`state/<book>/chapters/*.json` 只存最終
  `target`，**沒有** translate_raw / polish_raw / review_fix_raw / postprocess_before 欄位，
  所以「某段引號何時消失」無法事後歸因。要定位必須重跑最小批次並逐階段留證
  （見該任務 `research/seg55-quote-loss.md`）。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| `normalize_zh("「你好」")` | `「你好」`（不轉字形） |
| `normalize_zh("“你好”")` | `「你好」` |
| `render(tgt="zh_TW")` | 含 `PUNCT_RULE_TW` 全文；不含 `PUNCT_RULE` |
| `render(tgt="zh")` | 含 `PUNCT_RULE`；不含 `PUNCT_RULE_TW` |
| 引號未配對（`「未關`） | 原樣保留，不補不刪、不影響下一段 |
| 既有語料重跑 postprocess | 歷史 `“”` 會被改寫為 「」——屬預期，重跑前須主上批准 |
| 源文 `「…」` 外殼 + 譯文零引號 | 補 「」（`restore_missing_dialogue_quotes → (…, True)`） |
| 譯文已有 `「」『』“”‘’"'` 任一 | 不補（原樣僅做字形/標點收斂） |
| 源文非外殼（行內詞語級／外殼後有敘述） | 不補 |
| `sources` 與 `texts` 長度不符 | `ValueError("texts 与 sources 数量必须一致")` |
| `sources=None` | 與舊行為逐字相同（不補任何引號） |

### 5. Good / Base / Bad Cases
- Good：`normalize_zh("「外『內』」") → 「外『內』」`（幂等、層級保留）。
- Base：`normalize_zh('等等...走了--他笑了') → '等等……走了——他笑了'`。
- Bad（禁止）：恢復「」→“” 映射；把 zh 版 `PUNCT_RULE` 注入 zh_TW；在 postprocess 任意增刪引號字元（10-27 原文；2026-10-28 起唯一放行例外＝§3「確定性補引號」，除此之外仍禁）。

### 6. Tests Required
- `tests/test_newfeatures.py::TestPunct`：正典引號恆等、彎引號收斂、撇號、cont 傳遞、
  未配對不外溢、長度不符 ValueError；**補引號（2026-10-28）**：外殼源文補回、
  全集合任一字形存在即不補（`test_any_existing_quote_glyph_blocks_restoration`）、
  行內詞語級不補、外殼後有敘述不補、cont 組首尾補、冪等、`sources=None` 與舊行為相同、
  不入內修改 `texts`、`sources` 長度不符 ValueError、計數器不改动輸入。
- prompt 文案無專門單測（ORCHESTRATION 約束）；分流以 `render()` 實測指紋驗收
  （tgt=zh_TW / zh 各一）。

### 7. Wrong vs Correct
#### Wrong
```python
# 舊版：把 prompt 要求的正典引號洗成彎引號
text = text.translate(str.maketrans({"「": "“", "」": "”", ...}))
kwargs.setdefault("punct_rule", PUNCT_RULE)      # 不分 tgt
```
#### Correct
```python
text = text.translate(str.maketrans({"“": "「", "”": "」"}))   # 反向收斂
kwargs.setdefault(
    "punct_rule",
    PUNCT_RULE_TW if langprofile.is_tw_target(tgt) else PUNCT_RULE,
)
```

## 26. Glossary 分級語義走 render_glossary 段標，不走散文複製（2026-10-28 `10-28-glossary-binding-tier`）

- **契約**：hard/soft 約束的注入語義只由 `render_glossary` 依 `binding_of` 分的兩段區塊
  標題承擔（`GLOSSARY_RIGID_HEADER`／`GLOSSARY_ANCHOR_HEADER`，無 `$` 佔位）。禁止在模板
  散文新增第六份「哪些 type 該一致」的自然語言複製；既有五處軟性條款（描述性词条語義錨）
  維護時只收不放。共用規則句提及 glossary 一致性時必須限定專名（先例：
  `TARGET_ZH_TW_RULE` 第 2 句、`langprofile.py` zh 支線「同一人物所指全书一致」）。
- **依據**：五處散文複製措辭漂移＋`:57` 全表硬鎖與軟性條款雙重綁定（P1/P2 實測）。
- **邊界**：行格式、逐 source 去重、`note_max_len`（INPUT 側截斷例外）、空集「（暂无）」
  不變；extractor note 規格已禁「全书/必须/统一/一致」式樣板句（約束由段標承載）。

## 27. render_glossary 的 note 遮蔽：先剝離後截斷（2026-10-28 `10-28-legacy-note-render-mask`）

- **契約**：`render_glossary` 渲染 `备注:` 前先套 `store.strip_note_boilerplate(t.note)`，
  **再**套 `note_max_len` 截斷；剝離後為空則整個 `备注:` 欄省略。`prompts.py` 只呼叫
  函數，**不得持有樣板 pattern**（SSOT 在 `glossary/store.py`）。
- **依據**：`render_glossary` 是全部 glossary 注入的唯一渲染器（9 個消費端：
  `pipeline/translation.py`、`assemble/translator.py`、`agents/{review_fixer,consistency×2,
  polisher,reviewer,translator}.py`、`glossary/extractor.py`），改一處即覆蓋存量樣板
  （主庫 13.5%、那些年 75.6% 的 note 含「全書/統一/一致」）。
- **邊界**：**DB 零改動**——`glossary dump`／CSV export／人工檢視仍見原 note；本條只治
  prompt 面。段標（rigid/anchor）、逐 source 去重、單行格式、空集 `（暂无）` 一律不動；
  `note_max_len` 的 INPUT 側截斷例外範圍不變（先剝離使 24 字上限保留更多語義）。
- **驗收**：`tests/test_glossary.py` 的渲染端三案（存量樣本無樣板句、純語義 note 逐字
  不變、`note_max_len` 交互）。

## 28. 編者註記層 editor notes：preset registry 與平行註記契約（2026-10-28 `10-28-editor-notes-layer`；2026-10-29 `10-28-r18-preset-male-gaze-coach` 四 preset；2026-10-29 `10-29-r18-supplement-immersion` 五 preset・正交化・detect strong）

- **定位**：編者註是**譯文之外的平行層**（`Segment.meta["editor_notes"]`），不是譯文的一部分。
  `target`、polish 等長契約、review 判準、postprocess 標點規範化、A2 annotation 子系統
  （`pipeline/annotations.py`，語義不同勿混用命名空間）全部不動；R-18 補充永不進正文。
- **preset SSOT 在 code**：`agents/editor_notes.py::EDITOR_NOTE_PRESETS`（`EditorNotePreset`
  frozen dataclass：key/kind/persona_clause/action_clause/marker_label）。preset:kind 必須
  1:1（import 時 `_build_kinds_by_key` 對重複 kind、registry key 與 `preset.key` 不一致
  fail-loud）。擴展 = registry 加一條 + config 加一行，pipeline/渲染零改動。
  現行五條（`10-28-r18-preset-male-gaze-coach` 立四條；`10-29-r18-supplement-immersion`
  增 director、編補重寫。male-gaze-coach 輪曾把編補降級 LEGACY，immersion 輪重設主線）：
  `preset_translator_master`→`lang_teaching`（編注）、
  `preset_R18_literary_master`→`r18_literary`（**編描**，男凝 AV 導演×官能小說家）、
  `preset_R18_coach_master`→`r18_coach`（**攻略**，PUA 大師×男凝 AV 編劇）、
  `preset_R18_female_master`→`r18_supplement`（**編補**，key/kind/marker 不動，
  action_clause 已重寫為**女角第一人稱意識流**——見下表）、
  `preset_R18_director_master`→`r18_director_supplement`（**編導**，AV 編導×女性情慾
  觀察者，第三人稱手法×機制×下一拍，10-29 immersion 新增）。
- **職能正交（2026-10-29 `10-29-r18-note-roles-split` 立分工；同日 `10-29-r18-supplement-
  immersion` 主上裁決改「正交方向」）**：preset = 職能，不是口氣；每條是獨立鏡頭，同段可多條
  並存、互不否決——品質靠各條自己的證據門檻與禁限守，不靠跨條劃界。
  | preset | kind／標籤 | 只寫什麼 | 硬禁 |
  |---|---|---|---|
  | `preset_R18_literary_master` | `r18_literary`／編描 | 譯文因忠於原文而丟失的**語文層**：原文怎麼玩、裝置類型（雙關/掛詞/歧義/俗諺/慣用/擬音雙義/審查替字/語域落差）、譯文取哪支、被丟那支的場景效果 | 生理機制、解剖名詞、神經傳導、激素 |
  | `preset_R18_coach_master` | `r18_coach`／攻略 | **可操作**拆解：這一步做什麼（節奏/角度/體位/語言引導）、訊號判讀、下一步選項與風險、常見錯誤；第二人稱對男讀者 | 解剖學、神經叢、交感/副交感、不應期 |
  | `preset_R18_female_master` | `r18_supplement`／編補 | **女角第一人稱意識流**（immersion 重寫）：通篇「我」直接落筆、零編輯旁白（禁「此處是/需補寫/本註」定位句）、禁【】小標與編號，體感・念頭・想說的話交織成一段流；**機制無痕**——正確性以女性性心理學與女性性生理為基準，禁生理學/心理學名詞入文（交感神經/充血/不應期/閾值/黏膜/皮質/盆底肌/蒙太奇），只準體感語言＋至多一個半吊子詞自我吐槽；**三態加料契約**：未插入＝肉體＋心理＋言語三軸演「很想要」且身體不自己動手／中途態（剛破處）＝只自身小動作不加索求台詞／已插入＝加話加動作（摳乳頭/掰穴/挺腰送穴）加好加滿、動作尺度≤原文當前進度；三態共通硬界＝不新增事件、不改變互動結果（**LEGACY：2026-10-31 `10-31-editor-note-female-agency` 加法自由接管——三態降為火候敘事參考刻度，見 §28 末「10-31 主動化」條**）；反差弧三軸長在角色基線上；**互斥消解與優先序（10-29 prompt-contract-p0）**：反差弧其四限「心裡先跨過去」，現實動作與台詞仍受三態；兩段力度曲線移出想像豁免段成**現實**獨立條；加「想像層 vs 現實層」優先序句（想像不受場面事實/三態約束，現實一律以原文為準）；director「下一拍」明定為**操作建議非事件預測**；GENERATE 規則 7 例外補**指令類**；female 語種改用 `$tgt_label`（不硬編碼「繁體中文」）。擬台詞可用淫語；單條 ≤1200 字（第四輪 400→800、第六輪 →1200：實測 1133 字高品質條目不可因長度丟棄）；**意淫是超前進度的合法管道**（三輪增補）——①開關自開（光念頭就濕燙顫、不算新增事件）②超前伏筆（想象後來真的會發生的場面，以梗概＋原文走向為限）③想象比現實強勢（慕強想被強迫＝暗自渴望非他真做了）④**力度兩段曲線**（第四輪，女網友自述實據）：春夢可全程被壓姦，現實**溫柔啟動**→**開關開了要被壓著強制到高潮**，順序不可逆、換檔寫進她的反應；三態上限只管現實動作與台詞、不管想象強度；**全文目標語言**（第四輪，實測舊版整條寫成日文、假名 242/281）——念頭與台詞禁假名/日文詞，呻吟語聲轉中文擬聲（イく→要去了），名字隨譯文，專有名詞引用照譯文用字／無則中文譯名（實測殘留「マルシェ」類）；**場面事實原文優先**（實測「裙子往上推」vs 原文已全裸＝常識道具捏造）；**精簡版（10-30 主上五點，v2 全量重寫作廢、以 454d5fc 版為基線最小編輯）**——①心裡話＝男凝市場的 **DIRTY WORD 火力全開**（提高詞彙火力、不提高文學力）②三態＋意淫超前保持原句 ③**禁文藝腔**（髒多於美、白多於文）④表恥裡無恥不再強化、反差弧原句保留 ⑤一字不漏句「用海明威式STYLE，並且禁止使用无意义的、装饰性的状语、补语」；**兩張詞表**：可用白話淫語（示例非封閉，含動詞級：操/幹/被操壞/被幹到）；禁文藝借代對照（兩坨肉→奶子、腿心/花心→小穴、花徑/蜜瓣禁）；兩段曲線錨更新（春夢/溫柔愛撫/被壓著強迫）；擱置錨（TestPromptAnchorLock 負向斷言）：表恥裡無恥（**2026-10-31 主上解封，已移入 survive 鎖，見 §28 末「10-31 主動化」條**）/痴女度分級/事後餘韻/淫語語氣層；coach/director 各加一條同向契約短句（DIRTY WORD＋禁文藝腔＋海明威式短句）| 編輯旁白、機制講課腔、第三人稱、主張改寫正文、把想象寫成他真的做了 |
  | `preset_R18_director_master` | `r18_director_supplement`／編導 | **第三人稱編導拆解**（10-29 新增，承接自編補拆出的機制分析——實證舊編補寫成交感神經生理課）：依序寫足這一拍的幹活（姿勢/角度/深淺/節奏/手腰協同/語言引導）→她的身體逐拍應答（濕/緊/收縮/顫抖/拱腰/呻吟音質強度階梯讀成儀表板）→手法與身體對位（哪個動作为何有效，用體感與動作語言寫、不寫名稱）→下一拍指令；機制無痕同上；只拆已發生的幹活、不預測之後行為；**下一拍指令照力度兩段曲線給**（開關前慢與重、開了釘住壓深，順序不可倒）；**本體全用目標語言**（擬音轉寫為中文、正文不寫假名）、場面事實不臆造衣服道具；單條 ≤400 字 | 她的第一人稱自述（那是編補職責）、術語講課腔、主張改寫正文 |
  偵測判準（`EDITOR_NOTE_DETECT_SYSTEM` 判準 1–5＋規則 3）逐 kind **獨立判定**、不受其他
  kind 是否成立影響——各自過閘就全部列出（一性描寫段同時出兩三條不同種類註記是預期行為，
  不是瀆職）；沒有自己證據的 kind 不得湊數。實測 96 段有 62 段重複的根因靠各條只寫自己
  那一眼治，不靠跨條踢出場。

### 判準由 registry 派生（2026-10-30 `10-29-detect-criteria-derivation`，單一 SSOT）

- **問題（實測）**：判準 1–5 手寫在 `EDITOR_NOTE_DETECT_SYSTEM`，registry `action_clause`
  另寫一份同職能描述，4-gram 交集僅 1–21%（literary 21%、director 6%、coach 7%、female 1%）
  ——各自演化，新增 kind 必漏改一處（漏改＝該 kind 永無候選）。
- **契約**：`EditorNotePreset` 新增 `evidence_clause`（該 kind 的證據門檻，唯一來源）與
  `criterion_label`（判準行的人類可讀標籤，如「語文教學註記」）。detect 模板只留通用規則
  1–4 與 `$editor_note_evidence_criteria` 佔位；`_evidence_text(kinds)` 按 registry 插入序
  渲染「N. kind（label）：evidence」，**未啟用的 kind 不進 prompt**（省 token）。
  編號固定為 registry 插入序（1=lang…5=director），不因未啟用而重排——判準 3 內文引用
  「第 5 類」故編號必須穩定。
- **§2 陷阱沿用**：`evidence_clause` 內含 `$src_label`，注入前由 `render()` 先行
  `safe_substitute`（與 persona/action clause 同一迴圈）。
- **錨點**：`TestPromptAnchorLock.test_detect_anchors_survive` 改掛 registry
  （female 淑女→痴女／意識流素材；coach 第二人稱攻略服務／第 5 類；director 下一拍怎麼打；
  literary 語文裝置／語域落差；translator 語法結構／文化專有表達），模板端只鎖通用規則
  （拿不準就不列／正交）與佔位存在。另有 `test_evidence_injected_only_for_enabled_kinds`
  鎖「未啟用不注入＋編號固定」。
- **coach×director 量測（零 LLM）**：152 個註記段中 coach 107、director 13、同段雙發 10
  （director 段 76.9% 與 coach 同段），4-gram Jaccard 中位數 **0.0038**（最高 1.3%）
  → 同段卻幾乎零文字重疊，正交設計成立；建議 **keep（不合併）**，若日後要動走 prove
  而非 merge。報告：`.trellis/tasks/10-29-detect-criteria-derivation/overlap-report.md`。
- **進度感知注入（同任務第二輪，2026-10-29 主上定案）**：editor-notes 偵測/生成 prompt
  注入【本章梗概】（`chapter.meta["source_digest"]`）＋【本章角色】（章級角色索引 →
  `analyzer.style_brief(include_note=False)`，與 translation 同機制）＋生成端【章內上下文】
  （章原文節錄 ≤12000 字）。三來源皆可缺席（舊書渲染為空）。配端改動：
  ① 統掃 digest prompt（`_UNIFIED_DIGEST_FIELD`）強制記 per-pair 關係/性進度（條件句：
  含親密描寫的書才記），截斷語義 200→300 字；**10-29 immersion 第五輪**：同條件句
  另強制**逐角色衣著與隨身道具狀態**（章末＋關鍵轉折點、穿著/脫除/凌亂照原文明寫、
  重要持有物出現消失；實測動機＝舊註記給全裸角色捏造「裙子往上推」），截斷 300→400 字
  （analyzer `[:400]` 同步）；
  **10-29 `10-29-chapter-digest-contract-razor`（razor 重構）**：digest 拆**兩欄各自 400 字**
  預算——`digest`（情節梗概，`DIGEST_MAX_CHARS`）＋`state`（章節狀態：關係/性進度＋
  **主要角色**衣著/道具，路人與一次性登場者不記；`state` 為「角色 → 狀態」物件，
  **每角色各自** ≤`DIGEST_STATE_MAX_CHARS`(400)，**整章不設總量上限**），
  「只寫原文明寫的狀態、沒寫寫『未述』」；主產出（統掃）與備援（`CHAPTER_DIGEST_SYSTEM`）
  **同吃一份 `_DIGEST_PLOT_SPEC`/`_DIGEST_STATE_SPEC`**（實證漂移：衣著欄曾只進主產出）；
  落盤 `meta["source_digest"]`＋`meta["source_state"]`；**state key 正規化**
  （`10-29-state-key-canonicalization`：canonical 索引取 `analysis.characters`、
  別名/日本新字收斂（実→實、去假名取 CJK 本體）、**≥3 章**才算主要角色、
  描述型 key（主角/金髮女子/黒縁眼鏡）丟棄、索引為空時原樣保留；事件
  `source_state_keys_normalized` 記 kept/renamed/dropped），來源可觀測；**10-29 `10-29-prompt-contract-p0`**：①`state` **與 `digest` 都不做 OUTPUT 截斷**
  （`llm-output-preservation`：描述性欄位不得因長度丟棄），超長只發
  `digest_state_over_cap`／`digest_over_cap` 事件；
  **prompt 重構的錨點保護（2026-10-29 主上點名「razor 把 high-entropy term 抺成骨架」）**：
  審查/重構 prompt 只准砍「概念是否該存在」與抽象重複句；**high-entropy 錨點**——具體例子
  （「衣服已全部脫除」）、擬聲映射（イく→「要去了」）、身體動作（摳乳頭/掰穴/挺腰送穴）、
  場景物件（路人/海報）、角色口癖（「聽說這叫什麼來著」）、反例（「裙子往上推」）——
  必須原樣保留或整段搬移，**不得改寫成抽象句**。守衛＝`TestPromptAnchorLock`
  （`tests/test_editor_notes_validate.py`）+ 錨點帳 `anchor-ledger.md`。②備援 `max_tokens =
  DIGEST_MAX_CHARS + DIGEST_STATE_MAX_CHARS*4`（不以單角色封頂，否則多角色 JSON
  截斷→digest/state 同時全失）；③主/備援共用 `agents/digest_state.normalize_state`
  （dict/list/str 同形狀）；④未述/無消歧（衣著沒寫＝未述、關係無進展＝無）＋
  state 記「章末＋關鍵轉折點」；⑤角色名要求 canonical 譯名（別名由
  `normalize_state_keys` 兜底）＋state **鍵**也過字形純化；
  ⑥常數接線 `NOTE_CONTEXT_WINDOW`/`DIGEST_SOURCE_WINDOW`（去 12000/8000 魔數）；
  **10-29 `10-29-r18-kana-and-glyph-p1`**：⑦detect 規則 2 由「寧缺毋濫」改寫為
  「**不要硬加**」——沒有自己證據的段不列、不得湊數，但也**不要過度保守**
  （證據明顯成立就列；**不設章級配額、不必每章都有**——主上否決「每章硬加」的
  確定性補種子做法）；⑧**假名/旁白殘留只觀測**——supplement/director 的 `text`
  偵測假名（`editor_note_kana_residue`，含半角片假名）；**旁白只掛 female**
  （`editor_note_narration_residue`，匹配裸「此處」/「本註」/「需補寫」——director 的
  規則 3 反而示範「此處……」的第三人稱寫法，掛 director 會誤報），**不修改不丟棄**
  （llm-output-preservation）；
  ⑨female 目標語言段加硬句「連呻吟、語尾、稱呼都不得出現假名；引號內照譯文逐字搬」
  `meta["source_digest_source"]`（`analyzer`/`fallback`）；備援走 `_ask_json` 並過字形純化
  （實測曾漏→輸出「列举」）；`runstore.source_chapter_digest` 更名 `source_content_hash`
  （同名異義：內容雜湊 vs LLM 散文）；
  ② `GENERATE_SYSTEM` 規則 3（編輯第三人稱）與規則 7（禁編造）加 **kind 例外**：
  行動契約要求的第二人稱實戰指令／女角沉浸＋擬台詞照辦，角色基線內的推演不算編造，
  但不得寫還沒發生的行為。
- **`--clear` 回爐閘（2026-10-29 `10-29-editor-notes-clear`）**：偵測端決定論性造成
  缺口——既有註記段一旦偵測不再提出，無任何 revisit 路徑（實證：ch12 三連 run，
  segs 15/21/74 穩定不提出 → 4 條契約違反舊生理註記永久殘留；「全書重跑自然覆蓋」
  被證偽＝同 prompt 同結果）。`editor-notes --clear` 先清範圍內**啟用 kind** 的既有
  註記再整輪重生成（非啟用 kind 保留，對齊 `_apply_notes`「降級不刪」）；
  **先清後跑＝明示資料損失**，清除後生成失敗不自動回復（P0 只保護非 clear 路徑）。
  未帶 `--yes` 為預覽閘：只報將清除數量（`count_chapter_notes(ch, only_kinds=enabled)`
  與 clear 範圍一致；另列 `preserved`）＋ 0 次模型呼叫 ＋ 狀態逐字不動，確認後補
  `--yes` 才執行（同 kind 無法機械辨識的 legacy 付費註記靠此閘保護）。
  清除逐章主線程、`editor_notes_cleared` 事件帶逐 kind 計數；摘要新增 `notes_cleared`，
  預覽路徑另有 `clear_preview` 且 `ran=False`。主流程 hook 預設 `clear=False`，
  非 clear 路徑行為與事件序逐字不變。
- **config 契約**：`language.editor_notes`（yes/no 總閘）+ `language.editor_presets`
  （preset key → bool 分閘，**未列出預設 off**）；未註冊 key／非 bool → ValueError
  fail-loud（防拼錯靜默失效，比照 emotion_gain 模式）。全鏈唯一取用點
  `Config.enabled_editor_note_kinds()`（總閘 off → 空集）。注意 `config → agents.editor_notes
  → agents.prompts → config` 模組層循環，config 端用函式內 lazy import。
- **prompt 契約**：兩模板靜態注入（`prompts.py:1443-1520`）——偵測批
  `editor_note_detect_system/user`（**strong tier**，2026-10-29 `10-29-r18-supplement-
  immersion` 主上裁決 cheap→strong：五 kind 證據＋進度嗅探是判斷活，實測 cheap 漏提
  ch12 segs 15/21/74；候選判準 + `$editor_note_kinds_allowed`）、
  生成批 `editor_note_generate_system/user`（strong tier，身份句
  `$editor_note_persona_clause`＋`$editor_note_action_clause` 就地替換禁前置；persona 只
  影響判準與口吻：`lang_teaching`/legacy 學術走**編輯聲音客觀第三人稱**；兩男凝 r18 preset
  的 action_clause 內嵌**強制四段因果鏈**——刺激（身體／心理）→性開關（部位／機制）→
  性感受（主觀質地）→性反應（可見身體表現），逐項寫足、越詳細越好
  （LEGACY：`10-29-r18-note-roles-split` 已把因果鏈剝離編描/攻略、限編補獨有；
  `10-29-r18-supplement-immersion` 再把編補化進意識流（上限經 400→800→1200 兩輪放寬）；literary 口吻＝
  **男凝描述體第三人稱**（鏡頭語言／感官詞彙，禁第一人稱攻略），coach 可對男讀者點出
  訊號判讀與實戰含義；**兩者皆嚴禁主張改寫正文**）。兩個 prompt 的 index 皆為**批內
  0-based**，caller 負責映回 `Segment.index`。persona 文案在 registry、不在 prompts.py
  硬編碼。偵測判準含五個型別（lang_teaching + 四 r18 kind，r18 同共享「明確性描寫場景、
  暗示調情衣著不算」場景閘與寧缺毋濫）。
- **三閘校驗**（`validate_editor_notes`，比照 analyzer 先例）：quote 必須是該段 source 的
  字面子串（防捏造）；控制字符（防注入）；kind/preset/`at`/欄位白名單（防越權）。
  越權欄位剝離該欄、不丟整條註記；`quote`/`text` **不設長度上限**
  （`llm-output-preservation.md`）。
- **冪等／失敗保護契約（(段, kind) 粒度，2026-10-29 hardening P0）**：只有本輪**該段該
  kind 生成成功**（`GenerationBatch.ok=True`）才替換舊註記；生成成功但模型回空 → 視為
  「判定不需要」照舊移除；**生成失敗（LLM 例外／JSON 壞形／回應全被三閘擋掉）一律保留
  既有註記**（實測過：舊實作會把候選段已付費註記清成 `None`）；非候選段與不在啟用集的
  kind 註記同樣保留（降級不刪）。
- **渲染契約**（`assemble/editor_notes_render.py`，postprocess 之後純函數）：渲染端必須
  復跑三閘並按當前啟用 kinds **再過濾一次**（關閉 preset 後 state 殘留不得洩漏）；
  啟用集為空 → 零註記產出（`tn-note--` 計數 0、`tn-note-style` 注入 0）。
  **EPUB 呈現**：台詞＝整段引號的 `fieldset.tn-dlg` 泡泡（`meta.speaker` 只決定 legend，
  相鄰同說話人合併成一個框多個 `<p>`）；注記＝行內內縮卡片。詳見
  [Assemble Rendering](./assemble-rendering.md)。
  **腳註機制整套退役（2026-11-01 主上定案：卡片取代，不是並存）**：
  `blockquote.tn-note` 外層承載 label＋注記正文，巢狀 `blockquote.tn-note-supplement`
  承載引例（`quote_label` 依 `preset.text_base` 分派「原文／引文」）；卡片插在該段
  `</p>` **之後**（`<blockquote>` 在 `<p>` 內是非法巢狀——舊 `noteref` 是 `<sup>` 才能
  塞進去）。三條路徑共用 `note_card_markup`：模板回填走
  `epub_note_cards_by_anchor`（按錨點）、章節重建走 `chapter_note_cards`（按段落）。
  **腳註機制整套退役**：`noteref_markup` / `note_aside_markup` / `_note_markup_pair` /
  `epub_note_plan` / `chapter_note_blocks` / `EPUB_NOTE_NAMESPACE` 已刪，EPUB 不再宣告
  `xmlns:epub`（原書自帶的宣告不受影響）。
  txt 段尾 `〔編注：…〕`/`〔編描：…〕`/`〔攻略：…〕`/`〔編補：…〕`/`〔編導：…〕`
  （標籤取自 registry
  `marker_label`），bilingual 只掛譯文側。首版只渲染 epub/txt，markdown/pdf/docx 不渲染。
- **ebooklib `<head>` 陷阱（2026-11-01 實測）**：`epub.EpubHtml.content` 內寫的
  `<style>` 在 `write_epub` 後**被丟掉**（實測章節 head 只剩 `<title>`）。章節重建／
  html 模板兩條路徑的樣式只能靠寫盤後 zip 重寫補回：`_inject_chapter_styles(out,
  chapter_filenames, lang, *, bilingual, narration)`（原 `_inject_bilingual_style`），
  以 `id` 判重故冪等。字串階段拼 `<style>` 是無效動作，不要再加回去。
- **掛點／步驟序（2026-10-29 主上定案：notes 不依賴 review）**：註記只需定稿譯文
  （translate＋polish），故 `notes` 是 `ALL_STEPS` 一級 step，在 **review 之前**執行
  （`_finish_steps_locked` 開頭）；`run_all` 依 `config.editor_notes` 決定是否加 step；
  CLI `translate --notes/--no-notes` 覆寫總閘；`run_review` **不再**隱式跑註記（`review`
  指令只審校）。獨立入口 `trans-novel editor-notes [--chapter N]` 保留。全部入口共用
  `pipeline/editor_notes_run.py::EditorNotesService`（單一 SSOT）。
- **回報契約**：`run_steps`／`run_all`／`run_review`／`run_assemble` 的回傳 dict 一律帶
  `editor_notes` 鍵（摘要或 `None`）；`translate` CLI 印「編者注记：N 条（K 章，替换 M 条）」。
- **併發契約**：`pipeline.editor_notes_concurrency`（`ge=1, le=8`，預設 1）。wave 內
  章級並行 LLM（worker 只 `load_chapter` 唯讀＋呼叫模型），**主線程依章序 `_apply_notes`
  ＋`save_chapter`＋發事件**（比照 `chapter-bible-reconcile §10`）；`=1` 與序列實作
  逐位元組相同（`tests/test_editor_notes_run.py::test_concurrency_matches_serial_state`）。
- **驗收**：`tests/test_editor_notes_{validate,config,agent,run,render}.py`；prompt 無專門
  單元測試（調度硬約束）。

### 10-30 第二輪（`10-30-r18-female-rewrite-v2`）：衣著／專名／本色／直呼四契約

- **GENERATE_SYSTEM 規則 8（衣著硬約束，男女角皆同）**：服裝道具以**該章**【本章狀態】
  衣著欄＋該段原文為硬約束（不跨章套用前一章穿著）；全裸場面不准出現裙子/褲子/內褲
  （比喻/意淫/回憶須明標過去式）；未述不准預設具體衣物（「女孩子一定穿著裙子」
  「男人一定穿褲子」皆常識捏造）；**指令語境同理**（不預設褲子等衣物詞）；羞恥感從
  「沒有東西可遮」寫出來。實證：llm log 顯示【本章狀態】早已 pass 且寫明全裸，模型仍寫
  「裙子已被解開扣子拉鬆」「內褲那片棉布正在變沉」（10-30 00:06/00:07/00:09 三例）
  → 屬契約層收緊，非 prefix 接線問題。
- **GENERATE_SYSTEM 規則 9（專名照譯文用字）**：作品名/角色名/海報角色一律照該段譯文
  用字；譯文沒給就寫中文譯名，**不得搬原文假名形**（實證：原文「マルシェかわいい」
  譯文「馬希露好可愛」，註記卻寫「マルシェ」）；語文層類引用原文片段屬取材，例外。
- **絕世痴女＝本色（10-30 主上）**：女角都是**隱藏的絕世痴女**——心裡話從第一個字起就是
  男凝市場 DIRTY WORD 水平（不是高潮限定火力）；表面教養/矜持/害羞只是社會面具
  （面具攔得住嘴、攔不住心）；反差弧的「痴女化落點」只管她**敢不敢**（現實動作與臺詞
  仍受三態上限，**LEGACY：2026-10-31 加法自由接管，三態降為火候參考刻度，見 §28 末
  「10-31 主動化」條**），不管心裡話火力。**除痴女本色外其餘個性照原作**：性格/說話習慣/稱呼/
  價值觀/身分/教養一律以【本章角色】＋章原文為準，痴女是藏在這個人裡面，不是換人。
- **直呼（10-30 主上點名）**：「腿中間那個地方」不是直呼而是借代；機制無痕例句改
  「小穴自己濕了」，並刪掉「體感直述相容」後門——禁令無例外，拿模糊詞代替器官直呼
  一律算借代。ch12 第二輪實證殘留後再收緊：**「腿中間」連位置描述也禁**（寫大腿內側
  或穴口）、**「兩瓣」禁**（讀者分不清大腿還是屁股，寫大腿根／屁股）。
- **ch4 重跑實證（同輪）**：舊註記三句捏造衣物（「隔著裙子聞不到」「裙子往上推」
  「腿中間那兩瓣…裙子內側」）已被新產出覆蓋；殘留 1 處「**兩腿中間**那一小片
  **深了一號的痕**」——「兩腿中間」是禁令變體未鎖到，且「深了一號的痕」暗示布料
  （衣著未述時等於捏造內褲）。收緊：禁令補「兩腿中間」變體；規則 8 補「濕了要寫在
  穴口或大腿內側的皮膚上，不得寫暗示布料（內褲／褲底）的濕痕」。
- **稱呼假名殘留（ch12 第二輪實證）**：註記寫「駿馬くん」，全書譯文是「駿馬君」
  （135 次、無一次 くん）→ female clause 補示例「譯文寫『駿馬君』就寫『駿馬君』」；
  coach 禁詞清單補「充血」（與 female 同清單對齊，實證「雞巴從下垂狀態直接充血回硬」）。
- **錨點**：`TestPromptAnchorLock` female 新增（絕世痴女是她的本色／面具攔得住嘴／
  其餘個性一律照原作／不是把這個人換掉／小穴自己濕了／沒有體感直述例外）；
  `test_generate_clothing_rule_survives` 增（男女角皆同／不得跨章套用／男人一定穿褲子）；
  新增 `test_generate_proper_noun_rule_survives`。

### 10-31 主動化：加法自由接管三態（2026-10-31 `10-31-editor-note-female-agency`）

主上定案原話：「可以放寬限制，允許新增原作沒有的性互動」；並列 P1 痴女主動（餵奶頭／掰穴／
挺腰磨陰蒂／追求五感刺激）> P2 表恥裡無恥成長線。觸發證據：兩本書 286 條 `r18_supplement`
實測——含主動自刺激僅 14%／16%，含被動框架（被他／被看／身體自己動／我做不了什麼）
85%／71%。

- **病灶不在 preset 而在 GENERATE_SYSTEM 規則 7**（第一性原則：先找限流器再改文案）。
  規則 7 的反捏造例外白名單原本只有 ①內在補寫與擬臺詞 ②指令類——「新增性互動」不在
  白名單，系統層明文「不得編造原文未支持的事實」，preset 層放寬幾次都會被壓回。故本輪
  同時改 `trans_novel/agents/prompts.py` 規則 7 例外為三項（新增 ③加料契約明示允許的
  新增性互動：她對自己／對男角／對場內其他女角、主動回應、五感主動徵用），並保留
  「衣著、道具、既發事件仍以【本章狀態】與原文為硬約束（規則 8）」作唯一剎車。
- **加料契約＝加法自由、減法為零**：新增、加重、延長皆可；原文已發生事件照樣發生，
  只加不減、不改寫既有互動與結果、不挪時序。**放行四方**：她對自己、她對他、**他對她**、
  她對場內其他女角（2026-10-31 主上追加：男角對她的新增互動同樣解禁，否則她的主動缺
  承接對象）。三態（未插入／中途／已插入）**降級為火候
  敘事參考刻度，不再是禁手令**——態①「身體不自己動手」禁令與「避免動作尺度≤進度」
  一併拆除；態①改為「身體從第一拍起就在找刺激」（夾腿蹭大腿根／腰往椅角磨／奶子往
  視線裡挺／舌頭繞唇／穴口無意識張合），想動手、想掰開、想餵奶頭可直接落成動作。
- **主動翻譯義務**：每一處被動承受必並寫她的主動回應（被壓→抬腰往回頂、被揉→把奶子
  送進掌心、被看→故意再分開一寸、被含→自己捧著餵、被灌→夾緊自己挺腰再要）；被動
  框架句無主動回應搭配＝不算完稿（殘次品）。**五感主動徵用**：主動豎耳、主動深吸氣味、
  主動舔唇、主動挪胯換節奏、主動問身體要下一輪——五感被動只是素材。
- **加害其他女角**：場內有其他女角（女友達／共同被攻略對象…）時主動往對方身上使——
  把奶頭餵到女角嘴邊、含住對方奶頭、手伸進對方大腿間、自己的穴磨對方的、帶對方一起
  到高潮；同受加料契約管、同一剎車（衣著道具既發事件）。
- **成長線：表恥裡無恥雙軸階梯**（P2）：表＝敢不敢（遮→敢出聲→敢說→敢索）；裡＝
  剩多少羞恥（羞恥從阻力退化成燃料：越羞越濕、他看一眼穴口就熱一分、臉越燒心裡越髒）。
  沿章序單調爬階、只准進不准退（原文明寫退場事件除外）；每條註記先對照【本章梗概】＋
  【章內上下文】定位階段，寫成該階的極限動作。「剛剛好」＝成長線定位後本階頂點，
  取代舊「進度貼合原文＝現實互動沒走到那一步就不準寫」。
- **evidence_clause 同步**：被動承受不構成排除理由（＝主動翻譯起點）；場中還有其他女角
  的段落一律列為本類候選（共犯加料素材）。
- **體位相容性／AV 動作導演（2026-10-31 主上追加，全域 `EDITOR_NOTE_GENERATE_SYSTEM`
  規則 10）**：落筆動作前先逆推這一鏡的體位與空間關係（誰在上／誰背對／手撐哪／膝跪哪／
  體重壓誰／臉與手離多遠）；原文有跡象就從跡象逆推，完全沒跡象時只寫不需空間假設的反應；
  同段體位不漂移、跨段延續。動作必須在該體位下物理可行——背對後入能後頂／拱腰／夾／
  轉頭／伸手往後抓／自己掰給對方看，**不能**餵奶頭、正面接吻、含對方手指（手在撐地）；
  正面對坐或騎乘能餵奶頭／掰開自己／挺腰自己磨，**不能**後頂。決策：**只寫原則、不建
  體位動作矩陣**（主上定案：彈性優先，不為可測試性犧牲覆蓋）。**原作自身體位矛盾時轉成
  欲望落空**——想餵奶頭卻被頂得抬不起腰、嘴搆不到、手抽不出來、想掰開卻被撞得手指打滑；
  落空寫成騷動（想要、搆不到、更想要），不抱怨、也不偷偷改成做到了。適用範圍＝涉及性
  描寫的註記類型（編補／編導／攻略），語文層類（編描）不動。
- **錨點鎖同步**（`tests/test_editor_notes_validate.py::TestPromptAnchorLock`）：11 個
  主動化新錨進 survive（加法自由，減法為零／主動翻譯義務／身體從第一拍起就在找刺激／
  把奶頭送到他嘴邊餵他／挺腰自己磨陰蒂／加害其他女角／把奶頭餵到女角嘴邊／成長線：
  表恥裡無恥的雙軸階梯／羞恥從阻力退化成燃料／只准進不准退／殘次品）；「表恥裡無恥」
  自 2026-10-30 shelved 負向鎖**解封**移入 survive；P0 錨「現實的動作與臺詞仍受下面
  三態上限管」改鎖「現實的動作與臺詞照下面的加料契約燒——加法自由，減法為零」；
  `test_generate_clothing_rule_survives` 增鎖規則 7 例外 ③（加料契約明示允許的新增性
  互動／性互動、主動回應與五感主動徵用）。
- **驗收與未竟**：ruff clean、editor_notes 測試 91 passed、全倉 2381 passed（
  `test_strata_outputs_zhtw_smoke` 為本地服務 flaky，隔離重跑綠）。**重生成未做**——
  主動佔比 ≥50% 的量化覆掃屬後續重生成任務驗收指標（PRD 已列），本輪只交付契約與測試。

### 10-31 第二輪：重生成實測回饋（`.1031` 舊目錄 vs 現行目錄）

`editor-notes --clear --yes` 於 13:54 重跑（新契約已載入），半成品對照（已重建章節）：
**主動動作 14%→43%、被動框架 85%→58%**（口徑待修：58% 內多數是「被動＋主動回應」並存，
決策用的應是純被動率）。同一段重寫 10 條，代表改善：ch8 seg23「鼻子自己動了，吸進他汗味
與前液的腥氣」（五感主動徵用落地）、ch4 seg46「想被他掰開。想讓兩條腿大大張開給他看」
（欲望先行）、ch14 seg50 改為她主動踮腳親上去。

三類殘留（實測，非推測）：

| 殘留 | 量 | 樣本 |
|---|---|---|
| 第一人稱破功 | 3/46（6.5%） | ch12 seg3「他的手臂箍在**她**…肚子上」、ch12 seg25「有人看著**她**…**她**接過紙巾」、ch7 seg74「**她**聽得見」 |
| 假名殘留 | 6/46（13%） | ch6 seg55 `えへへ`、seg75 `ひゃあ`、seg93 `だよ`、ch8 seg47、ch14 seg31/50 |
| 自稱漂移 | 同章 人家↔我 | ch6 seg76 舊「人家」→新「我」 |

- **治方（主上定案：只加強 prompt＋觀測，不碰輸出、不重試）**：
  female clause 加「**第三人稱零容忍**（『她』只准指場中另一個女角，指自己一律我・人家・
  老娘）」與「**自稱鎖**（同章只用一種自稱，照【本章角色】口癖與該章譯文）」；假名條補
  笑聲與感嘆詞轉寫示例（えへへ→嘿嘿、ひゃあ→呀啊、だよ→「……的啦」）。
  觀測層新增 `editor_note_third_person_residue`（引號外「她」計數＋sample；**已知假陽性**
  ＝她指另一個女角的合法用法，故只觀測、不改寫、不丟棄）。
- **明確未做**：純被動率口徑、假名確定性詞表轉寫、LLM 重試清假名——皆為後續選項，
  不在本輪。體位規則（規則 10）在已重建章節 0 樣本（無後入場景），**不得宣稱有效**。

### 10-31 第三輪：自稱基線與 glyph 新字體（主上定案）

重生成實測的第二批缺陷與處置：

- **自稱與譯文脫鉤（最嚴重）**：該書譯文全 20+ 章**零次「人家」**（全用「我」），
  重生成註記卻出現 133 次「人家」（ch4 22／ch6 63／ch10 20／ch3 13／ch7 26）。
  根因：`_chapter_context` 的 `char_brief` 走 `style_brief(include_note=False)`
  ＝只有 `target(source)` 身份短行，**pragmatics 完全沒進 prompt**，模型無基線可依。
  主上裁決：**自稱由角色基線決定**（基線 あたし → 中文形可選人家，但一經選定全書不換）。
  實作：`editor_notes_run._pronoun_brief`（regex `自稱「([^」]+)」`）把章內角色的自稱
  抽成「自稱基線：」區塊接在 `char_brief` 後注入；female clause 的「自稱鎖」改三級優先序
  （①【本章角色】自稱基線 → ②該章譯文她的用語 → ③「我」），並要求全書一致不換。
- **假名／日文新字體**：主上裁決「改 glyph 保護區」而非詞表或重試 → 詳見 §29 的
  `_JP_SHINJITAI` 條（引號外轉繁、引號內引文保留）。**假名本體不在本次範圍**：
  `ま、また……` 這類假名殘留無法由字形轉換修掉，仍靠 prompt 與
  `editor_note_kana_residue` 觀測（實測新產出 9%，舊 14%）。
- **未解**：`ch8 seg8` 語法破損（「我從未有人這樣觸碰過這裡」）屬流暢度缺陷，
  無確定性判準，暫不處理；`editor_notes_generate_invalid` 3 次（validation_dropped）
  屬三閘正常工作，不算 bug。
- **操作面教訓**：本書 10-31 被跑了兩次 `editor-notes --clear`（事件 2×cleared／
  2×started），第二次 clear 把第一次 46 條洗成 33 條。重跑前先確認沒有同名 run 在跑。

### 10-31 第四輪：三軸量測與三槓桿（主上定案 3 > 2 > 1）

重生成 103 條／17 章（run 至 ch26，仍在中）的三軸量測（同一定義、可比）：

| 指標 | 舊 .1031 | 新 | 
|---|---|---|
| 意志動作（故意／我主動／我伸手…） | 34% | **45%** |
| 自動化身體（小穴自己夾／腰自己送…） | 57% | **46%** |
| 被動承受（被他／被看／動不了） | 84% | **69%** |
| 「被」字密度（每條） | 4.19 | **2.67** |
| 平均長度 | 396 | **331（-16%）** |

**同段配對 26 條**：純主動 0→2、主動+被動 8→6、純被動 15→16、無動作 3→2。
→ 配對上幾乎沒變；整體改善主要來自新覆蓋段落，不是同一段被改寫得更好（如實記錄）。

主上裁決的三槓桿（優先序 3 > 2 > 1），全部落地：

1. **精簡 clause（3）**：扣掉約 350 字重複——四段假名/稱呼規則併一（427→約 250）、
   五感線索與五感主動徵用併一（355→約 240）、成長線與進度貼合併一（446→約 330）、
   詞表／意淫／加料三態／力度曲線各收斂（合計約 -120）。淨長度 4958→4939，
   **但同時新增下兩條契約**——即「等量新增換掉冗餘」，不是變胖。
2. **場合能動性（2）**：新增「能動性看場合不看進度」——私密放到最開；公開場合改用
   可做的（主動迎合、接觸式索求、目光挑釁、故意不遮、壓成氣音的淫話、自己張開），
   當眾自摸／展示屬高風險，只有原文給得起遮掩物或人群縫隙才寫，否則寫「想卻不能」。
   解決實測病灶：電車／食堂／路邊段落沒有合法主動清單，模型只能被動。
   **（同日主上推翻硬編場合分類）**：場合規則必須**從本書設定歸納**，不得寫死
   「公開不能／私密可以」——測試書設定是「公開全裸社會」，公開場合什麼都能做。
   改寫為「**規範落差＝引擎**」：先推定本書世界的性規範（允許什麼／禁止什麼／旁人怎麼看／
   誰能制止），再找她的舊習慣與「合法」之間的落差；全裸合法社會的羞恥**失去藉口**
   （她仍用舊世界眼睛審自己，路人卻不制止不驚訝，無人阻止的羞恥更徹底）；
   **突破＝以前不行、現在突然可以**（先偷看有沒有人管→發現沒有→當場做多年不敢做的，
   第一口放縱要比第一百次更燙）；**男凝驗收**＝每條至少一個男凝鏡頭（誰在看／視線落在
   哪塊皮膚／看多清楚／被看時身體先於意志回應），合法不是收工而是把展示推到更淫蕩的許可；
   禁止型社會反向操作（越禁越想，遮與藏裡找縫隙）。
   **第二輪追加（同日主上）**：張力還要包含「**別人在做**」——她的舊規範不是靠道理崩的，
   是靠看見旁人當場做得更開、還被默許；那一瞬「不行」失去最後支點（別人都可以，憑什麼
   我不行），燒起來的是不甘心：她要做得比她們更痴、更騷、更放得開，被看見時要讓人記住的
   是她。**競爭心＝痴女 max 化的引擎**，寫成她自己的驕傲與貪婪，不是被說服、更不是被強迫。
   男凝鏡頭改由**她自願加碼**驅動（把尺度推到比旁人更前，再從被看的反應取燃料），
   避免寫成被動展示。女性第一人稱視角不變（persona＝男凝市場王牌官能編輯兼女視角小說家）。
   **第三輪（同日主上校正，最重要的設計轉向）**：prompt **不得寫死任何一本書的答案**
   （全裸合法、路人、路人也在性交都是測試書的實例，不是通用契約）。改為**推導程序**
   六步：①世界規範（允許到哪／禁止什麼／誰在看／誰能制止／違規代價）②她帶來的舊規範
   ③落差＝恥的來源（判本段落在落差哪一側）④突破曲線定位（發現可以→試探→放開一次→
   加碼→被看後自我認證→成為新常態；寫這一格，不寫下一格）⑤社會示範＝許可與競賽
   （旁人做得更開卻被默許→「不行」失去支點→不甘心→更痴更騷更放得開；競賽只在同一格
   內加碼，不越格）⑥男凝賣點自檢（誰在看／看哪塊皮膚／看多清楚／身體先於意志／她如何
   利用鏡頭加碼）。**推導是內部的**：禁輸出清單、編號、小標或「本段賣點是…」，
   落筆只有她的第一人稱意識流——否則破壞零旁白契約。旁人與旁人的行為只取原文與
   【章內上下文】給得起的，沒有就寫想像中的注視或「沒人看也照做」，不得捏造。
   **第四輪（同日主上兩次校正；以最後一次為準）＝規範落差寄生在既有角色掃描＋章內曲線座標**：
   * **不做獨立掃描步驟**：一度實作 `EDITOR_NOTE_NORM_SYSTEM/USER`＋`derive_norm()`＋
     `Chapter.meta["editor_norm"]`，主上裁定撤除（「don't add new step for scan」）。
     現行：`_DIGEST_STATE_SPEC` 的第③子欄位（**僅主要女角**）＝舊規範／世界規範／相撞位置＋
     本章落在哪一側／本章曲線格（發現可以→試探→放開一次→加碼→被看後自我認證→新常態，
     寫起點與可到的終點）／**場內旁人是否在性行為（有／無／未述）**。**不加頂層 key、
     不新增 LLM 呼叫**（測試 `test_norm_subfield_reaches_prompts_without_extra_call`
     斷言只允許偵測＋生成 2 次呼叫）。
   * **旁人預設在場（主上定案）**：摘要與原文都沒寫旁人時，clause 規定預設「隨時有人在做
     或正要做」——用氛圍寫（聲音、視線、喘息、體液），不指定編造的具體身分、不得捏造誰在
     性交；有寫就照寫。這是競爭（⑤）與羞恥（③）的支點，不因摘要沒記而斷。
   * **突破曲線改用章內座標**（主上裁決「只看章內」）：成長線寫「本章起點→本章可到的終點」，
     章內只准進不退、不跳格，**跨章不繼承前章高點、不比對前章進度**。
   * **世界設定必須顯式抽取（同日主上：「why extracted book setting 沒有特別提？」）**：
     舊 analysis.json 只有 genre/tone/book_synopsis，synopsis 對世界的描述是泛稱
     （例：「性愛自由國…群交常態」），**沒有「公開全裸合法」這條規則**，且
     `digest_chapter(src)` 不帶 setting → 摘要的規範落差只能從單章猜（ch8 實測寫成
     「周圍環境催化」）。修法：
     - book-level `ANALYZER_SYSTEM` 新增 **`world_setting`**（3–6 句，只寫樣章撐得起的）：
       ①性與裸露法規／社會常態（公開全裸是否合法、公然性行為是否常態、違規後果）
       ②誰在看、誰能制止、旁觀者典型反應 ③可用公開場景與限制 ④禁忌與羞恥來源
       ⑤本書特有的突圍刺激（以前不行、現在突然可以）。`_ANALYSIS_TEXT_KEYS` 收白名單
       （否則被靜默丟棄；骨架測試白名單同步 12 鍵）。
     - `Analyzer.world_brief(analysis)`（**與 style_brief 分離**，不動 6 個既有呼叫點）：
       優先 `world_setting`，fallback genre／`book_synopsis`。
     - 注入三處：①章節摘要 `digest_chapter(book_setting=…)`＋章節分析 `book_brief`
       追加【本書設定】→ ③ 規範落差有依據；②編補偵測／生成 prompt 新增【本書設定】；
       ③六步 ①「以【本書設定】為第一權威，沒有設定才從原文逆推」。
   * **旁人升級（主上定案）**：clause 由「遠處有人在看」升級成「**遠處有人在看，也有人
     正在公開做愛**」——氛圍級（遠處人影、交談與喘息、腳步、體液、被目光掃過），不指定
     身分、不寫對方細節、不得指名誰在性交。實測動機：只寫「有人看」時競爭加碼率仍是 0。
   * **R-18 清單欄位（同日主上追加）**：book-level 再加三鍵——`r18_acts`（行為類型清單）、
     `r18_scenes`（場景類型清單，標公開/私密）、`r18_dirty_talk`（淫語與稱呼語域，
     含原文→譯文對應示例）。全進 `_ANALYSIS_TEXT_KEYS`（白名單 15 鍵；骨架測試同步），
     `world_brief()` 依序注入「R-18 行為清單／場景清單／淫語與稱呼語域」。
   * **樣章擴到 6（同日主上定案）**：位置抽樣（開頭／中部／結尾）之外，加 3 個
     **R-18 密度最高章**（`_r18_score` 確定性關鍵詞計分、`_top_r18_indices` 分數降冪＋
     章序升冪，零 LLM、可重現）。實測動機：只抽 3 章位置樣本（2803/2537/3023 字）時，
     最高密度章完全不在樣本內；`max_tokens=89437` 遠未用滿——瓶頸是欄位設計不是預算。
   * **抽取驗證（同日重跑 book-level）**：6 樣章生效（开头／中部／结尾＋高密度R-18樣章1-3，
     樣本 16,367 字；密度榜 ch24/31/35 入選）。四欄實際輸出：
     `world_setting`＝「全裸於公共場所完全合法…公開性行為被視為國民日常…旁觀者無羞恥反應
     甚至會加入…日本性壓抑與該國性自由的極端落差」；`r18_acts`＝正常位/後入/騎乘/手交/
     口交/中出/手指/對面立位/駅弁；`r18_scenes`＝街邊(公開)/便利店(公開)/巴士車內(半公開)/
     主題樂園(公開)/透明觀覽車(半公開)/酒店房間(私密)；`r18_dirty_talk`＝チンポ→小弟弟、
     おまんこ→小穴、シゴく→套弄、手マン→手交（女方用おちんちん，語域「可愛直白」）。
     `world_brief()` 合計 1,117 字注入摘要與編補。**副產品**：場景清單自帶公開/半公開/
     私密標註 → 場合能動性不必寫死，模型自己歸納。
   * **state 權威條（同日定案）**：【本章狀態】是段落事實的權威——state 寫她已解禁／
     已享受／羞恥降低時，**不准**同段寫成「不敢說／想停／逃不掉」的純羞澀；羞恥只能是
     燃料（越羞越濕、越羞越敢），不得倒退回阻力。實測動機：ch8 B 輪 state 已寫「羞恥感
     大幅降低、開始享受被注視」，註記卻寫「人家想停的，可是停了就是承認人家在享受」
     ——直接反向。
   * **偵測動作空間優先（同日定案）**：evidence_clause 加「動作空間優先」——同樣有主觀
     素材時，優先選她手能動／腰能動／能自己送上去的段，純旁觀或無動作空間的段排後面
     （只影響優先序，不是排除條件）。動機：偵測段選變異主導了指標（同章兩輪 9/10 vs 0/8）。
   * **量測口徑＝只報同段配對（主上定案）**：兩輪整章比例不可直接比較；工具改為在給舊
     目錄時只統計共同段並列段號，單一目錄只列段號不下跨輪結論。
   * **更新既有書的命令序列（2026-10-31）**：`prepare` 在既有狀態目錄會 resume 短路
     （不重跑書級分析、不重打 digest），`editor-notes` 只重寫註記——**都不會**讓新的
     摘要 prompt 生效。正確三步：①書級分析走 `analyzer.analyze(sample_text(doc))`
     （或刪 state 目錄重 prepare）；②章級 digest/state 用
     `trans_novel understand "<epub>" --chapters N --clear --yes --no-dialog --no-reduce`
     （`--clear` 清 `source_digest`/`source_state`，**不動** `chapter_analysis`；
     未帶 `--yes` 為預覽，零 LLM）；③`editor-notes --chapter N --clear --yes`。
     契約實現：`understanding.CLEARABLE_STATE_KEYS`／`count_chapter_state()`／
     `clear_chapter_state()`（純函式、可測；測試 `tests/test_understanding_clear.py`）。
   * **ch12 實測回饋（2026-10-31）**：3 條／77 段；男凝 3/3、痴女詞與羞恥＝燃料達標、
     假名／第三人稱／拉丁 0。缺陷：①**意志詞被例句綁死**——例句全用「我故意／我偏要」，
     但自稱基線是「人家」，模型改用「人家偏要」（內容達標、字面不命中）；已把例句改成
     代詞中性「（我／人家／老娘）故意…」。②**自動化連續**（`穴口自己張開、自己吞`＋
     `腰已經自己拱起來`）違反「至多一次」；③**自稱漂移**（人家 19 vs 我 2）無觀測。
     ②③ 以**觀測事件**處理（不改輸出）：`editor_note_automation_run`（連續自動化句 ≥2）、
     `editor_note_pronoun_drift`（引號外自稱混用）；helpers `automation_run()`／
     `pronoun_mix()`，測試 4 條。
     ④**覆蓋率 3/77 → 主上裁決「不動」**（品質優先；提高召回會讓條數與成本暴增）。
     ⑤**副詞禁令與器官級直白（同日主上退回）**：主上指出「海明威式，禁用副詞又不見了?」
     與 ch12 樣本「胸口拱上去餵他」——部位級模糊、無器官直呼。修法：
     (a) 禁文藝腔段加「**副詞也禁**」——無意義裝飾性副詞與形容詞堆疊（慢慢地／狠狠地／
     深深地／不由自主地／輕輕地／不知不覺間）一律刪，動詞與器官當主語；原海明威引句
     保留（錨點）。
     (b) 新增「**動作要器官級直白（部位借代也算文藝腔）**」：每個主動動作寫出「哪個器官＋
     怎麼動＋什麼觸感」，硬映射 胸口→奶子/奶頭、腿腰下半身→胯/大腿根/穴口、
     「進得更深」→「龜頭頂開穴口」；有主動肢體卻全條無器官直呼＝未達標。
     (c) 觀測：`editor_note_adverb_residue`（裝飾性副詞清單命中→事件，只觀測不改寫），
     測試 1 條。clause 4815→5133（+318，主上要求換取直白度）。
     ⑥**引號漏洞堵死（同日 ch12 複審）**：ch12 新註記出現「お仲間」「なんで」「じゃ～ん」——
     譯文全章 0 假名，故屬註記層違規：模型把「引號內照譯文逐字搬」讀成「可搬原文台詞」。
     修：括號加硬界「**譯文沒有假名，所以引號內出現假名就是違規**：這類台詞寫成中文
     （「同好～」「為什麼」），不得為了原汁原味搬原文形」。錨點新增同名句。
     觀測已有 `editor_note_kana_residue`（ch12 19:49/19:50 各一筆，證明可觀測）。
     ⑦**state「旁人在性行為」門檻 → 主上裁決「dont care」**：不加證據門檻（路過者被標
     「有」導致競爭規則空轉，接受現狀）；競爭規則保留，但不再為此改 digest。
     ⑧**旁人素材強制使用（主上定案）**：【本章狀態】寫「旁人在性行為：有」時，本章
     **至少一條**註記必須寫出競爭（別人在做→我也想／不甘→加碼），不得只寫「有人經過」
     就交差；同批多段時挑最合適的一段，其餘不必重複。動機：ch12 state 已標「有」，
     3 條註記卻只寫「遠處有人經過」，競爭 0/3——素材在場卻沒被消費。
   * **輸入面分層（2026-11-01 主上定案）**：`EditorNotePreset.text_base` 決定生成端看到什麼，
     quote 閘與渲染標籤都跟它走：
     * `target`（預設）＝編補／攻略／編導：**只餵定稿譯文**。理由是第一性原則——
       假名殘留（お仲間／なんで）與「裙子/全裸」捏造的共同病根是「生成端同時看到兩份事實」；
       只給譯文，這兩類病在結構上不可能發生，不必再靠 prompt 禁令。
     * `source+target`＝語文教學（lang_teaching）與文義補充（r18_literary）：本質需要原文
       的語言裝置（雙關/掛詞/語域）。
     * 實作：`prompts.numbered_targets()`（`[i] 譯文：…`）vs `numbered_pairs()`
       （`[i] 原文：… 译文：…`）；章內上下文對應 `EditorNoteContext.chapter_target`
       ／`chapter_source`；`validate_editor_notes(anchor=…)` 對 tgt-only 傳譯文。
     * 渲染：`note_card_markup`（行內內縮卡片，2026-11-01 起腳註整套退役）內的
       `_quote_supplement` 依 preset 分派標籤——source+target→「原文」、
       tgt-only→「引文」，避免把譯文標成原文。
     * 測試：`test_generate_prompt_respects_text_base`（tgt-only prompt 不得出現「原文：」）、
       `test_generate_injects_context_into_system_and_user`（章內上下文走譯文節錄）。
   * **per-segment hash 快取／失效（2026-11-01 主上定案，已落地）**：
     * 指紋＝`sha1(契約簽章 ⊕ 輸入文字)`；`契約簽章＝sha1(kind, text_base, persona, action,
       evidence)`——**prompt 文案一改就全失效**（否則舊 hash 會吃掉新規則）。
     * 存點 `Segment.meta["editor_notes_hashes"] = {kind: fingerprint}`。
     * **正向快取**：生成成功 → 寫指紋（失敗不寫，下次重試）。
     * **負向快取**：偵測**成功**但判定「不需要該 kind」→ 也寫指紋（否則每輪都重偵測）；
       `detect_batch()` 回傳 `(candidates, ok)`，`ok=False` 時**不寫**——避免一次
       provider 故障把整批永久跳過（測試 `test_detect_failure_is_not_cached_negatively`）。
     * `--clear` 會一併清掉對應 kind 的指紋（否則清完仍被 hash 跳過）。
     * 驗收：第二輪 **0 LLM 呼叫**；改一段譯文只重打該段（偵測 1＋生成 1）；
       改 clause → 全失效重打；`review-apply`／`polish` 改譯文後自動吃到新術語。
   * **量測工具**：`tools/measure_notes.py`（離線零 LLM）固定三率口徑＋殘留率，
     詞表註解記錄「競爭初版誤判 0%」的教訓；用法
     `uv run python tools/measure_notes.py <新 chapters> [舊 chapters]`。
   * **ch8 三輪實測（同日）**：①原契約 5 條／意志 0%②加「遠處有人在看」→ 8 條／
     意志 3/8、被看 4/8③帶 `world_setting` state ＋「有人在看也有人在做」→ 10 條／
     **意志 9/10、競爭 3/10、被看 4/10、假名 0、第三人稱 0**。樣本：seg25「廣場那邊有人
     在叫、有人在啪啪響…這國家全裸都是合法的，我偏要叫」、seg95「因為他們在操，我也想操」。
     **量測教訓**：舊競爭詞表只收「比她們／更痴」→ 誤判 0%；實際競爭以「他們在操／
     我也想」表達——指標詞表必須隨語料迭代。
   * **clause 精簡**：5407→4549（歷史實測註解移 spec、合併意淫/力度曲線/優先序、
     收斂詞表與機制段），錨點全數保留。

## 29. LLM 中文產出字形純化：zhconv s2t ＋ 日文保護區（2026-10-29 `10-29-llm-zh-glyph-purity`）

- **實測病灶**（該書全 21 章）：`editor_note.text` 污染 92/177＝51%、`chapter.meta
  ["source_digest"]` 7/32＝21%、書級 `analysis.json` 1/1、定稿譯文 11/3036＝0.4%——
  病灶在非譯文的 LLM 中文產出（譯文有 prompt 紀律＋postprocess 所以乾淨）。
- **契約**：`postprocess/glyph.py::purify_zh_glyphs(text, *, target)`——純函式、零 LLM、
  確定性、冪等。**語言閘** `is_tw_target`（zh_CN/英文目標逐字直回）；**日文保護區**＝
  含假名的 CJK 連續段逐字不動（實測 zhconv 對日文 shinjitai 發/経/実/範囲/機能天然安全，
  但 `会うために会った`→`會う…`、`売却`→`売卻`、`台風`→`臺風` 會改壞日文引文；只護假名
  本體不夠，兩個 `会` 會漏網，必須整段護）；其餘段 `zhconv.convert(chunk,"zh-tw")`
  （**既有依賴**，`analyzer._norm_name` 同引擎；歧義字一簡對多繁交給其片語字典：
  `心里→心裡`、`干部→幹部`，比人工白名單準）。1:1 映射長度不變、不截斷
  （守 llm-output-preservation）；zhconv 異常該段原樣保留（寧可漏轉不可吞字）。
- **掛點（7 處寫回點明確呼叫，不在 RunStore 收口——store 是啞的、不持 target_lang）**：
  譯文五點統一走 `PipelineRuntime.purify_target_text`（目標語單點取用，標點規範化**之後**；
  標點關閉分支也要純化——兩者獨立契約；`_apply_segment_target` 內施加，echo 守衛已在
  呼叫端用**純化前** raw target 判定）；註記層在 `generate_batch` **三閘之後**只轉
  `note.text`（`quote` 源文逐字不動）；analyzer 兩處 digest 取出點（截斷後套用）＋
  `analyze()` 返回值＋逐章 `scope`（准入閘後）經 `purify_target_values` 遞迴——
  **源語字面鍵 `source/reading/quote/evidence/literal` 跳過**（改了破壞源文命中比對；
  reconcile 比對走 `_norm_name` 本就容忍簡繁變體）。
- **保護區收斂（10-29 `10-29-r18-kana-and-glyph-p1`）**：含假名段改**逐字**判斷——
  只有「繁簡同形且日文常用」的歧義字（`_JP_AMBIGUOUS`，由常用漢字候選集以 zhconv
  實測推導：会/台/来/医学数点/与…）跳過，其餘漢字照 s2t。實測動機：整段跳過會放過
  緊鄰日文的中文簡體字（`グリグリ的拟态语双义层` 的 拟/态/义/层 未轉）。
- **已知殘留（如實回報，不假裝 0）**：保護區外、無假名相鄰的日文漢字仍可能被轉
  （`会社`→`會社` 類）；zhconv 表外的日本新字（`体`/`売`本字）則完全不轉——ch12 實測
  新生成註記真簡體污染 0，僅剩教學註記引文 `体に入っている` 一處（表外字，任何 s2t
  引擎都救不了）。
- **範圍決策（主上定案）**：只管**新產出**，不做既有 state 一次性修復（舊污染等全書重跑）；
  不做第二次 LLM 呼叫；不改 prompt 語言契約文案。
- **日文新字體對照（2026-10-31 主上：改 glyph 保護區；`10-31-editor-note-female-agency`
  第二輪）**：實測重生成後 `r18_supplement` 仍有 `処女`、`我菜実？` 這類**裸新字體**——
  zhconv 表內根本沒有 処/実/図/変/対/発/経… 所以既有假設「保護區外的日文漢字會被轉」
  不成立（不是轉壞，是**根本不轉**）。治法：新增 `_JP_SHINJITAI` 映射表（48 字，
  処→處、実→實、図→圖…），只套在**引號外**的中文側；引號內視為引文（可能是純漢字日文
  「発射」「実験」）原樣保留。切分在 `purify_zh_glyphs` 層級（`_QUOTED` span → 引號外走
  `_purify_plain`），含假名段仍走 `_purify_mixed` 原樣保護。**行為變更**：裸 `発射`
  由「不轉」變成 `發射`——`test_japanese_shinjitai_not_in_table_are_safe` 已改寫成
  「引號內保留／引號外轉繁」兩組斷言。實測：処女→處女、我菜実？→我菜實？、
  実はそうだ→不動、「発射」→不動、冪等維持。
- **驗收**：`tests/test_postprocess_glyph.py`（轉化/保護/冪等/no-op 矩陣）、
  `tests/test_analyzer_glyph.py`（digest/analysis/scope＋源語鍵不動）、
  `test_editor_notes_agent.py`（text 純化 quote 不動）、`test_orchestrator.py::
  TestTargetGlyphPurify`（寫回點契約）。

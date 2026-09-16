# Research: prompt-audit-honorific-prosody

- **Query**: Deep audit of translation, polish, review, review-agent, arbiter, fixer, glossary rendering and producer prompts against honorific/prosody preservation and glossary-target boundary.
- **Scope**: internal
- **Date**: 2026-09-16

## Executive verdict

**Partial — no.** Current prompts preserve generic punctuation, character voice, and some honorific relationship information, but they do not establish required R-18 speech-performance policy or glossary-target boundary through all consumers. Multiple templates still call every glossary target a fixed translation. This can flatten source-side surface aliases and can hard-push polluted targets through reviewer → agent consistency → arbitration → fixer.

Evidence quality: all findings below are repository evidence. The existing `大胸（乳首）` incident is already recorded in task `prd.md:20-24` and `design.md:14-19`; prompt/path findings cite current code.

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py` | All relevant system/user templates plus `render_glossary()` and `render_pragmatics_lock()`. |
| `trans_novel/agents/translator.py` | Translator injects glossary, source annotations, and pragmatics lock. |
| `trans_novel/agents/polisher.py` | All three polish modes inject glossary and, in user prompt, source/pragmatics context. |
| `trans_novel/agents/reviewer.py` | Initial review prompt consumer; its issue schema has no consistency field. |
| `trans_novel/agents/review_loop.py` | Review-agent validation and terminology consistency-key normalization. |
| `trans_novel/agents/review_fixer.py` | Fixer consumes rendered glossary plus confirmed issue suggestion/consistency. |
| `trans_novel/pipeline/review_workflow.py` | Initial review → agent → normalize → arbiter → fixer path. |
| `trans_novel/glossary/extractor.py` | Extractor accepts LLM source/target/aliases then stores validated terms. |
| `trans_novel/agents/langprofile.py` | Japanese translation guidance and configurable honorific strategy. |
| `japanese_fiction_honorific_prosody_parser_prompt.md` | Required four-layer source-side parsing/translation contract. |
| `test.sh` | Concrete aliases containing honorifics and expressive prosody. |

### Coverage map

| Surface | Current coverage | Gap / risk |
|---|---|---|
| Translator | Generic pragmatics and punctuation preservation; speaker pragmatics injected (`prompts.py:39-60`, `:104-130`; `translator.py:87-155`). | No explicit identity/honorific/prosody/emotion four-part rule; calls glossary targets fixed (`prompts.py:140-142`). |
| Polisher | Generic voice preservation and punctuation policy (`prompts.py:377-388`). | No explicit R-18 voice-performance preservation; fixed-glossary rule remains (`:383`). |
| Polish expand | Preserves generic literary effect (`prompts.py:407-427`). | No explicit honorific/prosody safeguard; fixed-glossary rule (`:423`); expansion may alter voice without a direct guard. |
| Polish drill | Generic voice preservation (`prompts.py:446-456`). | Directly instructed to cut repetition/redundancy (`:448-449`), conflicting with expressive repetition, moans, pain, teasing, and calling rhythm. |
| Reviewer | Checks literary effect and character pragmatics (`prompts.py:187-203`). | Terminology calls glossary mappings fixed (`:192-193`); no explicit “do not flatten” or polluted-target exception. |
| Review-agent | Treats glossary as fallible evidence and supports empty consistency (`prompts.py:233-273`). | No R-18 prosody/honorific policy; no instruction that pragmatics issues must have empty consistency; does not receive rendered glossary, only tool access. |
| Arbiter | Can mark unresolved for conflicting term/note/source evidence (`prompts.py:291-313`). | No speech-performance or polluted-target policy. Can select a glossary-driven proposed value as final hard recommendation. |
| Fixer | Minimal-change and punctuation preservation protect some existing form (`prompts.py:323-340`). | No explicit prosody/honorific rule; user calls glossary “must obey” (`:353-354`), while issue payload forwards terminology/arbitration pressure (`review_fixer.py:177-188`). |
| `render_glossary` | Exports target, note, aliases for every consumer (`prompts.py:1288-1315`). | No lexical-only policy; source aliases shown beside a target with equal authority. |
| Analyzer / canonicalizer | Supports aliases and pragmatics schema (`prompts.py:563-573`, `:723-737`). | Character `source` may include honorific (`:648`); no required surface/honorific/prosody decomposition. |
| Glossary extractor / history / refine | Existing auto writer rejects speech-marker sources (`glossary/extractor.py:207-215`; spec `glossary-guidelines.md:376-404`). | Extractor template still authorizes independent honorific variant entries and fixed recurring calls (`prompts.py:892-931`). History/refine can recover a context-specific target as reusable canonical target. |
| Vote merge / glossary merge | Target pair hygiene and aliases exist (`prompts.py:811-858`, `:1108-1123`). | No lexical-only/honorific/prosody boundary. Merge template has no `$target_rules`; it can recommend target/note from a group induced by shared target/alias (`glossary/merge.py:17-62`). |

### Bug table

| ID | Severity | Prompt/template/function | Evidence | Observed bug | Why it violates requirement | Proposed minimal fix |
|---|---|---|---|---|---|---|
| P1 | Critical | `render_glossary()` | `trans_novel/agents/prompts.py:1288-1315`; consumed by translator `translator.py:135-155`, reviewer `reviewer.py:83-92`, polisher `polisher.py:449-465`, fixer `review_fixer.py:237-260` | Renders `source → target` with note and aliases but no lexical-only policy, contamination marker, or source-surface semantics. | All main generators receive target as authoritative text. Existing documented incident shows this path can push `大胸（乳首）` into body text (`prd.md:20-24`). | Prefix rendered glossary with policy: target is canonical lexical/identity only; aliases are source evidence; honorific/prosody derive from current source/context; suspicious annotation targets must not be copied to body or used for hard terminology correction. |
| P2 | Critical | Reviewer terminology policy | `prompts.py:187-203`, especially `:192-193`; consumer `reviewer.py:83-92`; path `review_workflow.py:1626-1698` | “Table gives fixed translation” has no exception for target annotations, honorifics, or prosody. | Initial reviewer can label natural contextual speech as terminology mismatch; later review stages receive that candidate. Contradicts R7/R8/R12/R13. | State terminology only checks lexical mapping; honorific/prosody/speech performance are `mistranslation`/pragmatics, never terminology consistency; reject target-annotation-driven corrections. |
| P3 | Critical | Review-agent consistency protocol and normalization | `prompts.py:252-273`; `review_loop.py:583-630`, `:661-715`; `review_workflow.py:402-463` | Agent may emit `kind:"term"` for any confirmed/new issue. Normalizer creates `term:glossary:<canonical>` solely from subject resolution, with no target-policy guard. | Once consistency is populated, arbitration may unify and rewrite suggestions, recreating documented glossary hard-push mechanism. | Prompt: prosody/honorific/voice issues require `{}` consistency. Deterministic guard at normalization: disallow hard term consistency when resolved glossary target is polluted or issue concerns surface pragmatics. |
| P4 | High | `REVIEW_ARBITER_SYSTEM` | `prompts.py:291-313`; invoked `review_workflow.py:405-463` | Only generic unresolved rule exists; no distinction between lexical mapping and contextual speech performance. | Arbiter can select one proposed canonical/plain value for a speech-performance conflict and `apply_review_arbitrations()` turns it into replacement guidance. | Require unresolved for surface honorific/prosody/voice conflicts; forbid recommending glossary target to settle them; only lexical values qualify for `suggested`. |
| P5 | High | `REVIEW_FIXER_SYSTEM` / user | `prompts.py:323-375`, especially `:328-336`, `:353-360`; `review_fixer.py:177-188`; `review_workflow.py:609-640` | Fixer must minimally fix every issue and “must obey” related glossary. No preserve-or-strengthen R-18 performance instruction. | Confirmed bad terminology issue or a reviewer claim that a drag/repetition is redundant can be converted into plain canonical prose. | Explicitly protect source-evidenced honorifics, drags, abrupt stops, repetition, wave marks, moans/pain/teasing/embarrassment; forbid copying annotated/polluted glossary targets; pragmatics fix stays local with no canonical consistency. |
| P6 | High | `POLISHER_DRILL_SYSTEM` | `prompts.py:446-456`, especially `:448-453`; consumer `polisher.py:443-465` | “Cut redundancy, repetition, excess concepts” directly includes text that can be intentional vocal repetition. | Violates requirement that R-18 voice performance must not be considered redundancy/overdone/unnatural then flattened. `PUNCT_RULE` preserves punctuation count but does not protect lexical repetition or prosodic function. | Add an exception before deletion rule: never delete/flatten source-evidenced vocal repetition, dragged sounds, acute stops, wave marks, moans, pain, teasing, embarrassment, or calls; decide functional equivalence from source/context. |
| P7 | High | Translator + Japanese profile | `prompts.py:134-158`, `:140-145`; `langprofile.py:30-51`; parser rule `japanese_fiction_honorific_prosody_parser_prompt.md:570-601`; aliases `test.sh:3-13`, `:21-33`, `:40-57` | Generic voice/punctuation and honorific guidance exist, but no concrete functional prosody mandate. Configured `normalize`/`drop` policies permit flattening relation marking. Glossary is described as fixed mappings. | Cannot assure `波多江くぅんっ`, `静音さんっ`, `莉々子ちゃーん`, `羽根田先生っ`, etc. generate target-language performance rather than only canonical identity. | Add four-part rule: identity semantic; honorific relation pragmatic; prosody functional; emotion contextual; prohibit mechanical kana mapping and canonical-only output. In R-18/light-novel mode require target-language voice symbols/tempo where source function warrants. |
| P8 | High | Polisher and expand templates | `prompts.py:377-405`, `:407-443`; `polisher.py:449-465` | Generic “do not dilute voice” has no operational examples or special R-18 default. Both say fixed glossary mapping must be followed. | Generic instruction does not resolve conflict between “smooth”/“fixed” and required drag/stop/repetition performance. | Add same source-surface policy as translator; prohibit using glossary target to regularize honorifics/prosody; require preserving/improving natural functional compensation in all three modes. |
| P9 | High | `GLOSSARY_EXTRACTOR_SYSTEM` | `prompts.py:892-931`, especially `:896-900`, `:924-931`; storage gate `glossary/extractor.py:193-234` | Explicitly asks for standalone terms where honorific variants have independent translations and for recurrent “calling phrases”; `note` permits speaker/tone/scene. Existing code only rejects `is_speech_marker(source)`, then accepts other name+honorific/prosody forms and target if source/target appear. | Creates new targets that encode relation/speech in a global lexical mapping, opposite to PRD Q1 and glossary speech-marker SSOT. | Make aliases source-side evidence only; do not emit separate target for honorific/prosody/call/voice variants; canonical lexical target only. Permit note to explain lexical semantics/curation only, never ready-to-copy body speech. |
| P10 | Medium | Analyzer, canonicalize, vote/merge producer prompts | `prompts.py:648-655`, `:723-737`, `:811-858`, `:1108-1123`; `analyzer.py:1008-1084`; `glossary/merge.py:17-84` | Analyzer permits character `source` “including honorific”; it elevates recurring altered pronunciation patterns to terms. Canonicalizer merges aliases without requiring surface retention semantics. Term-vote and glossary-merge have no policy excluding honorific/prosody target values. | Source aliases in `test.sh` are evidence for identity plus surface performance, not fixed target text. Existing merge routes can recover polluted target semantics. | Clarify aliases preserve exact source surface; canonical identity remains separate. Exclude honorific/prosody/call patterns from lexical target selection and merge recommendation; apply target-policy text to merge prompt too. |
| P11 | Medium | `PRAGMATIC_FAITHFULNESS`, `PUNCT_RULE`, and review outputs | `prompts.py:28-60`; reviewer schema `:201-203`; reviewer validation `reviewer.py:149-182` | Existing generic rules protect special-symbol position/count and character voice. Initial review issue schema permits only five types; no explicit `pragmatics` type/marker, and it strips all metadata. | Partial safeguards cannot communicate “this is speech performance, not term consistency” into later stages. | Keep existing five types if schema expansion is out of scope, but explicitly classify these as `mistranslation` and require empty consistency downstream; include concrete R-18 speech-performance wording. |

### Code patterns

1. **Existing positive baseline, insufficient specificity.** `PUNCT_RULE` preserves wave marks, ellipses, dashes, repetitions and position (`prompts.py:28-37`). `PRAGMATIC_FAITHFULNESS` protects character voice and calls for translation-loss checking (`:39-60`). Neither identifies Japanese prosody markers or says R-18 light novels must retain/recreate vocal performance.

2. **Target authority duplicated in each stage.** Translator: “listed terms use fixed translations” (`prompts.py:140-142`). Polisher: “strictly follow fixed translations” (`:383`, `:423`, `:452`). Reviewer defines terminology against fixed mappings (`:192-193`). Fixer labels glossary “must obey” (`:353-354`). This is a repeated boundary conflict, not one isolated prompt.

3. **Source surface is currently present only as an undifferentiated alias string.** `render_glossary()` appends `[别名: ...]` (`prompts.py:1313-1314`). It does not tell a consumer that `波多江くぅんっ` is evidence for canonical identity + `くん` relation + vowel lengthening + abrupt end. Parser guide requires all four information layers stay separate (`japanese_fiction_honorific_prosody_parser_prompt.md:18-25`, `:364-402`).

4. **Consistency is amplification point.** Agent gives an LLM `term|pronoun|fixed` consistency channel (`prompts.py:253-272`). `normalize_review_issues()` creates a glossary canonical key for any resolvable `term` claim (`review_loop.py:678-705`). Conflict arbitration may rewrite losing suggestions to the selected value (`review_loop.py:755-815`; `review_workflow.py:460-463`). Task design identifies same chain (`design.md:91-97`).

5. **Existing glossary design already supports required ownership.** Automatic speech-marker sources are rejected and pragmatics owns voice (`glossary/extractor.py:207-215`; `glossary-guidelines.md:376-404`). Prompt text has drifted beyond this boundary by allowing honorific variants/calling phrases as target-bearing terms.

### Specific prompt text recommendations

Minimal shared policy suitable for `TRANSLATOR_SYSTEM`, all `POLISHER_*_SYSTEM`, `REVIEWER_SYSTEM`, `REVIEW_AGENT_SYSTEM`, `REVIEW_ARBITER_SYSTEM`, and `REVIEW_FIXER_SYSTEM`:

> 【日文小說稱呼與聲音表演】人物 identity 用 canonical/lexical target 保持一致；敬稱與稱呼關係依當句 source surface、說話人、對象和語境以目標語重建；拖音、小假名延長、句末っ、重複、〜/～、省略、急停、呻吟/痛叫/撒嬌/調侃/害羞等是 speech performance，按功能以自然目標語節奏、語氣詞與符號保留或補償。Prosody 不等於 emotion，情緒只由上下文判定；不得機械逐字翻假名，也不得因 normalization、流暢化或 glossary target 把聲音表演洗成 plain canonical text。R-18 輕小說場景須保留或重建足量的拖音、急停、重複、破折、省略與波浪等效果。

Minimal shared glossary policy for `render_glossary()` output and all glossary-consuming templates:

> 【對照表邊界】`target` 只表示 canonical identity 或固定 lexical mapping，不承載敬稱、稱呼關係、語氣、韻律、角色說明或括號註釋。`aliases` 是原文 surface evidence，不是固定中文譯文。若 target/note 疑似含註釋、人物說明、敬稱或語氣，不得照抄正文、不得據此報 terminology 硬錯、不得生成 term consistency；保留自然譯文並標示 glossary 資料問題。

Stage-specific minimum additions:

- **Reviewer / review-agent:** “speech-performance loss is `mistranslation`; its `consistency` must be `{}`. Never call it redundancy, excess, unnatural colloquialism, or terminology mismatch merely because canonical target lacks it.”
- **Arbiter:** “Only lexical mappings may be unified. Honorific/prosody/voice claims are contextual; select `unresolved`, not a global target value.”
- **Fixer:** “When fixing a speech-performance issue, revise only current segment in same register. Do not replace it with a canonical name, remove expressive repetition, or copy parenthetical/metadata target.”
- **Drill:** “`repetition` deletion rule excludes source-evidenced vocal repetition, calls, moans, pain, stammers, dragged sounds, acute stops, and sign sequences.”
- **Glossary extractor/history/refine/vote/merge:** “Do not make honorific/prosody/calling-surface variants independent lexical targets. Keep exact source form as alias evidence; target remains lexical/canonical. Reject target/body instructions or target notes that encode one-off voice performance.”

## Related Specs

- `.trellis/spec/backend/glossary-guidelines.md:376-404` — speech markers belong to pragmatics, not static glossary mapping.
- `.trellis/spec/backend/prompts-conventions.md:190-243` — seven-field target-language pragmatics contract and no source-language second SSOT.
- `.trellis/spec/backend/review-pipeline.md:40-49` — review-only shadow overlay and chapter glossary injection.
- `.trellis/tasks/09-16-honorific-prosody-glossary-prompt-sync/design.md:174-246` — agreed C-lite scope and required stage coverage.

## Caveats / Not Found

- No dedicated parser/schema currently converts aliases into structured `surface`, canonical honorific, or prosody fields. This audit does not claim such parsing exists; `test.sh` only establishes manually maintained alias evidence.
- `langprofile.honorific_rule("drop")` (`langprofile.py:30-39`) is configurable behavior. Audit cannot decide whether deployments select it; however its semantics conflict with this task’s R-18 default if enabled for these passages.
- This audit reviewed prompt contracts and consumers, not live LLM output. Existing `prd.md:20-24` supplies real state evidence for polluted-target hard-push; no new hypothetical production-failure claim is used.

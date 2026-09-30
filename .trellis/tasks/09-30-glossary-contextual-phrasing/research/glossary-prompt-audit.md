# Research: glossary prompt audit

- **Query**: Inspect translator/polisher/reviewer prompt templates, shared glossary injection, QA/tests, and glossary type contracts for verbatim-target versus contextual semantic consistency.
- **Scope**: internal
- **Date**: 2026-09-30

## Findings

### Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/prompts.py` | All translation, polishing, review templates; shared terminology rendering and name/prosody policy. |
| `trans_novel/agents/translator.py` | Translator renders glossary into `translator_user`. |
| `trans_novel/agents/polisher.py` | All polish/expand/drill modes render identical glossary rows. |
| `trans_novel/agents/reviewer.py` | Reviewer renders same glossary rows and returns terminology issues. |
| `trans_novel/glossary/store.py` | Primary terminology type SSOT. |
| `trans_novel/glossary/subtype_remap.py` | Current subtype normalization, including onomatopoeia/descriptive-expression mappings. |
| `tests/test_glossary.py` | Regression contract for shared glossary rendering. |
| `tests/test_style_vote.py` | Existing prompt checks for scene-aware target selection. |
| `.trellis/spec/backend/prompts-conventions.md` | Prompt-template rendering and prompt-test conventions. |
| `.trellis/spec/backend/glossary-guidelines.md` | Glossary SSOT/write-boundary policy and speech-marker boundary. |

### Prompt and Injection Evidence

#### Shared glossary payload

- `prompts.render_glossary()` renders every injected entry as `source → target(type; reading; gender; subtype; note; aliases)` without a type gate (`trans_novel/agents/prompts.py:1393-1420`). It does not distinguish PERSON, ACTION, TERM, or onomatopoeia in rendering logic; category arrives only as displayed metadata.
- Translator calls it for `TRANSLATOR_USER` (`trans_novel/agents/translator.py:135-156`; template slot `prompts.py:227-240`). Polisher does same for every mode (`trans_novel/agents/polisher.py:442-465`; `prompts.py:458-471`, `498-511`, `529-542`). Reviewer does same (`trans_novel/agents/reviewer.py:83-96`; `prompts.py:263-271`).
- Regression locks “all nonempty fields export, no type gate” (`tests/test_glossary.py:554-612`), including PERSON aliases and FOREIGN_LANG/IDIOM metadata. Any prompt-only change leaves this data-shape contract untouched.

#### Wording that mandates fixed/verbatim target use

- Translator system: “已列词条全书统一用其译法” (`trans_novel/agents/prompts.py:195-197`), and its user heading says terminology table “必须遵守” (`:227-228`). This is unqualified across all rendered types.
- Reviewer defines `terminology` as an actual source term with a fixed table translation whose target “未遵守” (`prompts.py:244-252`). It treats lexical mismatch as a reportable error, without type/subtype exception.
- Polisher `polish`, `expand`, and `drill` each say “严格沿用【专有名词对照表】的固定译法” (`prompts.py:449`, `:490`, `:520`). All use same generic table, including descriptive/onomatopoeia entries.
- Review fixer inherits same mandatory table heading (`prompts.py:419-420`) and says surface-PK targets “修語氣時照讀” (`:400-402`). This is outside the requested three primary stages but can enforce reviewer suggestions downstream.

#### Existing wording favoring semantic/contextual rendering

- Translator says “忠实≠逐字，须保存语义+语用+文学效果” (`prompts.py:210-213`) and says natural literary expression, not rigid translation, while preserving source register (`:206-208`).
- Reviewer explicitly excludes “自然意译、风格润色” from issues (`prompts.py:251-252`) and requires review of lost pragmatic/literary effect (`:253-257`).
- Polisher forbids changing meaning/information and requires preserving source register, voice, and pragmatic/literary effects (`prompts.py:443-454`). Drill specifically says source-evidenced repetitions, moans, pain, stammers, dragged sounds, and acute stops are not redundancy (`:514-526`).
- `HONORIFIC_PROSODY_POLICY` already supplies a narrow category distinction: canonical/lexical target preserves person identity, while honorific relations, surface form, prosody, and emotion are rebuilt from source surface and context (`prompts.py:64-90`). It explicitly prohibits flattening names to canonical target (`:81-89`).
- `GLOSSARY_TARGET_BOUNDARY_POLICY` describes target as reusable canonical/lexical mapping *or* surface-PK effect; listed consumer stages may use note prosody evidence for surface rendering but may not create/merge canonical identity (`prompts.py:98-115`). This constant is documented as injected into glossary producer prompts (`:97`), not interpolated in the three primary templates shown at `:189-271` and `:443-542`.

### Type and Category Evidence

- Primary type SSOT includes `PERSON`, lexical `TERM`, `BODY_PART`, `ACTION`, `STATE`, `TITLE`, `ITEM`, and `IDIOM` (`trans_novel/glossary/store.py:22-39`). No primary `ONOMATOPOEIA` type exists.
- Subtype migration normalizes `onomatopoeia` from `STATE` to `TERM`; it maps `manner_adverb`, `descriptive_expression`, and `texture_descriptor` to `TERM` plus subtype `gitaigo`; `sound_effect` is discarded as synonym of `onomatopoeia` (`trans_novel/glossary/subtype_remap.py:37-80`).
- Analyzer schema allows `giongo`, `gitaigo`, `gijougo`, `onomatopoeia`, `descriptive_expression`, `posture`, and other free controlled subtypes (`trans_novel/agents/prompts.py:637-649`). It has target guidance for scene/register-sensitive naming (`:663-686`) and specifically requests a target-language imitative translation for altered pronunciation (`:725-731`), but this is producer-side schema guidance rather than a translator/polisher/reviewer consumption rule.
- Glossary guidance excludes automatically storing pronouns/honorific/speech markers because their rendering varies by speaker, listener, and situation; pragmatics owns them (`.trellis/spec/backend/glossary-guidelines.md:376-413`). This is evidence for an existing variable-rendering boundary, not a rule for general ACTION/TERM entries.

### Review and QA Enforcement

- Runtime reviewer reports LLM-generated issues from `reviewer_system`; no local type-aware terminology comparison is visible in `Reviewer.review_result` (`trans_novel/agents/reviewer.py:69-99`).
- Back-translation comparator only tests semantic deviation and “忽略措辞差异” (`trans_novel/agents/reviewer.py:39-46`); it does not enforce glossary target strings.
- Review arbiter treats valid surface-PK targets as eligible consistency and prohibits terminology consistency only for “语气 issue” (`trans_novel/agents/prompts.py:349-375`). It does not define descriptive phrase/onomatopoeia treatment.
- Existing prompt-related checks found: `tests/test_style_vote.py:256-271` asserts analyzer/vote/extractor contain scene/calling-habit text; `tests/test_glossary.py:554-612` asserts shared row shape. No test found that asserts literal target reuse in translator, polisher, or reviewer output.
- Prompt convention says JSON/output contracts remain unchanged and prompt-only wording uses existing regression tests rather than a new dedicated prompt test (`.trellis/spec/backend/prompts-conventions.md:81-88`; glossary guidance reiterates this for prompt-only changes at `:613-616`).

### Task-Aligned Minimal Prompt-Only Change Scope

1. Translator (`prompts.py:195-197`), polisher (`:449`, `:490`, `:520`), and reviewer terminology definition (`:248-252`) are exact generic fixed-target sentences that conflict with an all-category contextual rendering policy. They are limited wording locations; shared row rendering, glossary DB contracts, and types need not change.
2. Existing `HONORIFIC_PROSODY_POLICY` supports strict canonical PERSON identity while allowing source-surface contextual realization. A matching consumption rule would need to state category boundary explicitly if names/setting terms remain literal but ACTION/STATE/descriptive/gitaigo/onomatopoeia entries use target as semantic anchor.
3. Reviewer wording must align with any such boundary because `terminology` currently converts any target-string deviation into a review issue; otherwise translator/polisher contextual rendering can be reverted by review suggestion.

### Related Specs

- `.trellis/spec/backend/prompts-conventions.md` — render behavior, output-shape preservation, and prompt-only test convention.
- `.trellis/spec/backend/glossary-guidelines.md` — glossary is approved mapping SSOT; variable speech/honorific rendering belongs to pragmatics, and source→target write validation remains separate.
- `.trellis/tasks/09-30-glossary-contextual-phrasing/prd.md:3-32` — goal, examples, scope exclusions, and open category-boundary question.

## Caveats / Not Found

- `09-30-prompt-subtypes-posture` exists beneath `.trellis/tasks/`; its contents were not used as evidence for this audit.
- Code does not answer product-policy boundary: should PERSON/GPE/ORG/LOCATION/TITLE and other fixed world terms remain literal canonical targets while ACTION/STATE/TERM with descriptive/gitaigo/onomatopoeia subtypes become contextually rendered, or should another category rule apply? Current templates apply fixed-target wording to every rendered glossary type; only honorific/prosody has an explicit exception.
- This audit found no deterministic QA that compares translated prose to glossary targets. Enforced literal reuse is prompt-mediated in translator/reviewer/polisher, while glossary store checks protect SSOT writes rather than prose realization.

---

## Follow-up: User-Decided Category Boundary and Downstream Paths

- **Decision supplied**: Proper-name identity/referent remains consistent. Honorifics, titles/forms of address adapt to source scene, target-language pragmatics, and genre style. Descriptive ACTION/STATE/gitaigo/onomatopoeia entries may preserve glossary meaning without verbatim target reuse.

### Existing Prompt Support for That Boundary

- `HONORIFIC_PROSODY_POLICY` already states the same separation for names: identity uses canonical/lexical target consistently, while honorific relation and form of address are rebuilt from source surface, speaker, addressee, and context (`trans_novel/agents/prompts.py:64-90`). It says surface form must retain functional distinction and must not flatten to canonical name (`:69-70`, `:81-89`).
- It further directs context-sensitive functional rather than mechanical treatment of prosody and emotion (`prompts.py:71-82`). The policy is rendered into translator, reviewer, polisher/expand/drill, review agent, arbiter, and fixer by `render()` default (`prompts.py:1370-1373`) and template placeholders (`:213`, `:256`, `:301`, `:354`, `:399`, `:453`, `:494`, `:524`).
- Existing analyzer genre instruction supports target-language, genre-sensitive naming/form choice: target must fit book register and calling habits, with campus example “同学/学长” rather than “小姐/女士” (`prompts.py:663-686`). This is glossary-production guidance, not direct downstream enforcement.
- Glossary data already exposes `type` and `type_secondary` to every consumer, but `render_glossary` makes no type-based control decision (`prompts.py:1393-1420`). Therefore a prose rule can describe the user’s semantic boundary directly; existing runtime does not require type-based literal-matching code to express it.

### Downstream Contradictions if Only Three Primary Templates Change

- **Review agent**: It validates candidate terminology issues after initial reviewer output. Its system prompt calls glossary a material to verify against source meaning, terminology note, frozen baseline, and context (`prompts.py:290-331`), but contains no literal-target terminology rule. It can create term/pronoun/fixed consistency claims (`:316-330`); host accepts all three structurally (`trans_novel/agents/review_loop.py:23-24`, `:431-448`). A primary reviewer change that stops generating a terminology issue for contextual descriptive phrasing reduces this downstream path, but no prompt-level category boundary is supplied to this agent.
- **Arbiter**: It consumes cross-block proposals, may recommend only an input proposed value, and therefore can preserve a literal glossary-derived proposal (`prompts.py:349-375`; host enforcement `review_loop.py:1017-1103`). Its present special handling says surface-PK honorific/prosody target may be a consistency value and “语气 issue” must have empty consistency (`prompts.py:354-357`). It does not cover contextual ACTION/STATE/gitaigo or semantic-but-nonliteral terminology suggestions.
- **Fixer**: It receives relevant glossary terms selected from source context (`pipeline/review_workflow.py:592-612`) and injects them into `REVIEW_FIXER_USER` (`agents/review_fixer.py:190-274`; template `prompts.py:409-440`). Its system currently says valid surface-PK target is read verbatim while fixing voice (`prompts.py:400-402`). Thus, a confirmed issue with a literal target recommendation can be reintroduced downstream even if translator/polisher/reviewer wording alone is changed.
- **Call sequence**: Initial review issues run through `ReviewAgentLoop` when enabled (`pipeline/review_workflow.py:1672-1718`); eligible post-arbitration issues are grouped and sent to `ReviewFixer` (`pipeline/review_workflow.py:540-619`). The fixer produces a provisional replacement, not a direct glossary write (`agents/review_fixer.py:206-211`).

### Existing Guard Behavior and Tests

- `classify_glossary_target_for_review` is a deterministic safeguard for whether glossary target may form a hard cross-block consistency claim (`agents/review_loop.py:662-739`). It downgrades targets with annotations/descriptions or source/aliases with honorific/prosody surface, except target text containing legitimate `小姐|老師|老师|先生` (`:678-739`).
- This guard is not a general semantic-variation rule: ordinary clean `CONCEPT`/`TERM` targets keep consistency (`tests/test_review_agent.py:2271-2293`). It does not inspect ACTION/STATE/gitaigo/onomatopoeia categories.
- Tests exercise polluted target annotations and PERSON role-description downgrades (`tests/test_review_agent.py:2204-2270`) and clean-target consistency retention (`:2271-2293`). They protect guard mechanics, not exact translator/polisher/reviewer literal-target output.
- Title translator is a separate prompt path, called from both translation and understanding pipelines (`pipeline/translation.py:824-1028`; `pipeline/understanding.py:708-959`). Its template still says names, places, and terms use fixed table translation (`prompts.py:545-575`), while separately requiring target-language title convention and preservation of title wordplay. This title/TOC path does not use the three prose-stage templates.

### Minimally Sufficient Affected Prompt Locations

Given user-decided boundary and actual downstream prompts, prompt locations carrying contrary literal wording are:

1. Primary translation: `TRANSLATOR_SYSTEM` fixed-table sentence (`prompts.py:195-197`).
2. Primary polishing: `POLISHER_SYSTEM`, `POLISHER_EXPAND_SYSTEM`, `POLISHER_DRILL_SYSTEM` fixed-target sentences (`prompts.py:449`, `:490`, `:520`).
3. Primary review: terminology definition (`prompts.py:248-252`).
4. Downstream review arbiter: surface-only consistency exception/voice-only exclusion (`prompts.py:349-357`), if cross-block semantic variation must not become a hard terminology conflict.
5. Downstream fixer: surface-PK “照讀” instruction (`prompts.py:400-402`), if confirmed contextual terminology issues are fixed through review workflow.

`TITLE_TRANSLATOR_SYSTEM` (`prompts.py:545-575`) is separate from narrative translation/polish/review. Its current literal rule remains applicable to title/TOC rendering unless scope includes adapting forms of address inside titles.

### Caveat / Remaining User-Intent Boundary

- RESOLVED in task planning: chapter/TOC translations containing honorifics or forms of address follow the same contextual/genre adaptation rule; the separate title-translator path is included. Book names remain outside that template's input contract.

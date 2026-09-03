# Design — glossary manual review loop (re-plan 2026-09-02)

> 手术式域搬移 + `nlp fix-all` 超集。基于 c275d38 实况：7-field fix_all / integrated command / canonical alias / reviewed 档**已实作**，唯一真缺陷是域错置（grep/fix 挂 glossary）+ 缺 mark-nonreviewed CLI。本设计**只搬移+扩字段**，不重写已正确代码。

## Hard constraint（用户铁律）
- **glossary = term 级**；**nlp = occurrence 级**。occurrence 命令（`grep`/`fix-all` + `<X-NER>` 渲染）必须归 `nlp` 域；term 命令（`export`/`retire`/`mark-nonreviewed`/`import`）归 `glossary` 域。
- canonical.json = AI 自动合并，garbage in garbage out，对用户**参考价值低**（A 已选写，但仅 side-effect / reference-only）。手动 alias 必须落在 glossary.db（受信源）。

## Boundaries
- In: `state/<book>/analysis/{character,term,canonical}.json` + `glossary.db` + `chapters/*.json`（pipe_p1 已产）
- Out:
  - `glossary_candidates.csv`（term worklist，全栏 + idx）
  - `glossary.db`（term 字段 override + aliases 双写 + keep/status）
  - `nlp_dict.manual.json`（ner 段）+ `ner_candidates.csv`（per-occurrence reviewed）
  - `chapters/*.json source_annotated`（`<X-NER>` 渲染）
  - `canonical.json`（alias 簇 side-effect，reference-only）
- Not in: lexical NER 候选流、LLM 翻译/润色、epub 回填、tok/pos 通道

## CLI command map（手术式搬移）
| 命令 | 域 | 动作 | 来源 |
|---|---|---|---|
| `glossary mark-nonreviewed` | term | `UPDATE keep=0` 全量 | NEW，绑 `store.mark_all_nonreviewed:936` |
| `glossary export` | term | 汇出 candidate CSV（全栏+idx） | 保留 `export.export_candidates:147`，扩栏 |
| `glossary retire` | term | `keep=0` → `status=retired` | 保留 `review_loop.retire_unreviewed:337` |
| `glossary import [--to-candidate]` | term | 读 CSV：默认同书套 db+NER；`--to-candidate` 仅 merge 进 candidate_csv | NEW |
| `nlp grep <term> [--skip-reviewed]` | occurrence | 列 occurrence 位点 | 从 `glossary grep:2664` 搬到 `nlp` 域，内部 `nlp.grep.grep_term` 不动 |
| `nlp fix-all <term> [superset] [--idx\|grep-select] [--all\|--no-grep]` | occurrence | 超集闭环 | 从 `glossary fix:2694` 搬到 `nlp` 域，改名 `fix-all` |

## `nlp fix-all` 超集签名（keyword-only）
**glossary db 字段**（→ glossary.db，经 `validate_term_claim(writer=manual)` + `upsert`）：
`term*` · `target` · `reading` · `type` · `subtype` · `gender`(+`--female/--male/--unknown`) · `aliases` · `note` · `status`/`--keep` · `provenance`(默认 human) · `extra` · `alias_to`

**NER `<X-NER>` 通道**（→ manual dict ner → `apply-nlp` 渲染）：
- 多模式（默认）：`--to <surface>`(默认=term) + `--tag/--label <label>` 扫全书 → grep + stdin 选号 `1,2 3-5 / a / r`
- 单锚点模式：`--idx <ch>/<seg>/<token>` 直接标单处（fix-nlp 风格）
- `--extra`（与 glossary extra 共用，写 `<X-NER attr=...>`）

**选择**：`--all`(全选未审) / `--no-grep`(仅写 term 不标源文) / stdin 选号

**Override 语义**：提供的字段覆盖 glossary db 该 entry；未提供的保留 DB 原值（partial override）。合并后**读回完整 GlossaryTerm**，把其**所有字段**（type/gender/note/extra/reading/alias_to…非仅 label+extra）套用到 nlp occurrence annotation。

## alias 双写（受信源优先）
`fix-all --alias_to X`：
1. `upsert_canonical_alias`（写 canonical.json 簇，both keep=1，三闸）—— side-effect / reference-only
2. **同时**把 alias surface 加进 glossary.db 中 `X` 条目的 `aliases` 列（store.py:291，受信源）—— 用户可直接检视/编辑

## CSV 格式（全栏 + idx）
栏位：`term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx`
- `idx` = 该 term 的 occurrence 锚点列表（如 `0:12:3;0:15:1`），供 import 重套 per-occurrence
- export：从 analysis prefill + db 现値；idx 取自 manual_dict / grep 结果
- import 同书：逐行 → upsert db（override+读全）+ 按 idx 重套 NER（经 nlp-fix + db update，reentrant）
- import `--to-candidate`：合并行进目标书 `glossary_candidates.csv`（seed worklist），不碰 db/annotation

## Data flow
```
pipe_p1 → analysis/*.json + glossary.db
  → glossary mark-nonreviewed        (keep=0)
  → glossary export                  (candidate CSV 全栏+idx)
  → loop row in CSV:
       nlp fix-all [superset]  →  nlp grep / --idx  →  stdin 选号 (svn resolve)
         → write manual_dict ner + ner_candidates.csv reviewed
         → apply-nlp 全量重写 source_annotated (幂等)
         → upsert glossary (override + 读全套用) + alias 双写 (glossary.db + canonical.json)
  → glossary retire                 (keep=0 → retired)
  → glossary export (reviewed CSV) / glossary import (往返)
```

## Tradeoffs
- 手术搬移 vs 全删重写：选搬移。handoff §5「全删」已证伪（export/retire/7-field 已正确），重写自伤。
- canonical 同步 vs 拆出：选同步(A)，但 canonical 降为 reference-only；alias 受信源 = glossary.db。
- 全栏 CSV vs 最小：选全栏，否则 B+C import 丢字段无法完整重套。

## Compatibility / Rollback
- DB 不迁移（`keep` 单栏已存在；`aliases` 列已存在 store.py:291）
- CSV worklist 可重生成（重 export 覆写）
- retired 可逆：重 `fix-all` keep=1 复活
- 失败回滚：CSV 不污染 SSOT；重 export 覆写

## Failure modes
- `locate_surface_occurrence` 偏移失效 → 跳该 occurrence 告警不 abort
- `validate_term_claim` type 白名单外 → 归一 TYPE_TERM，不丢
- `--idx` 锚点不存在 → 报错退出，不静默

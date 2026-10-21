# Implement — bible merge kill-loop

## 前置

- `uv run pytest tests/ -q` 当前基线先记录（分支 dirty 113 paths）。

## 步骤（顺序执行，含验证点）

### Step 1 — `trans_novel/agents/analyzer.py` 领地判定
- [x] 新增 `_field_territory(leaf_key)` 与 `_parse_first_chapter(val)`。
- [x] `_resolve_votes`：numeric 分支（first_chapter 平票 → min，零 LLM）插在受控判定前；
  controlled（type/type_secondary/type_primary）平票+抽样无值 → unresolved（走 R7 路径，
  复用现有 identity 判定调用形状）；prose → 原 `_union_clauses` 原样。
- [x] 验证：`uv run pytest tests/ -k "resolver or votes or union" -q`

### Step 2 — `analyzer.py` 包裹壳解包
- [x] `vote_merge_character`：单根校验前解包 `{"characters":[x]}` / `{"terms":[x]}` 单元素壳。
- [x] `vote_merge_term` 同处解包（同一 helper，防同类壳回传）。
- [x] 2026-10-22 vLLM 实录扩展：主键声明制 `_unwrap_single_item_shell(data, ("characters",)/("terms",))`，
  附属键空/非空不论都解包（三种实测壳形见 research 附录一/二）。
- [x] 验证：`uv run pytest tests/ -k "merge or fallback" -q`

### Step 3 — `analyzer.py` seed int 容错
- [x] `seed_glossary` 两处 `int(...)` → `_parse_first_chapter`。
- [x] 验证：`uv run pytest tests/ -k "seed" -q`

### Step 4 — `understanding.py` digest 命中零 LLM 回填
- [x] `_reduce_terms_v2` 命中分支 entry 缺失 → 回填最小 entry + log_event。
- [x] 验证：`uv run pytest tests/ -k "reduce or digest" -q`

### Step 5 — 收敛不变量（B2，fallback retry 有界）
- [x] `_reconcile_bible` / `_reduce_terms_v2`：`fail_digest == digest 且 merge_fail_streak >= 2`
  → 零 LLM 复用上轮 fallback 结果，log_event(`bible_remerge_capped`)；digest 仍不写
  （R3 重试通道语义保留）。证据变更（digest 变）不封顶。
- [x] 验证：`uv run pytest tests/ -k "reconcile" -q`

### Step 6 — 2026-10-22 主上指正修正：source 欄＝源文本字面 form
- [x] `_source_matches(llm_source, requested)`：NFKC + zhconv（zh-hant）+ 空白正規化；
  `source_mismatch` 两处改用它（字形变体 echo 不再误判 fallback）。
- [x] `_source_form_on_accept(source, base, evidence)`：accept 路径 `merged["source"]`
  回归章源文本字面（优先取与 requested 原始字形不同的变体字面；LLM 合成 master 不动）。
  canon 身份键/digest keying 不动。
- [x] rebuild 同人 source 去重（本轮 merge 产物优先），防正名后残留重复记录。
- [x] stale seed 字形收束（run7 深挖发现的平行双轨 canon）：unmapped 判定变体感知
  （不进 canonicalize/不标 retryable）+ master 对 master 收束为证据字面侧；
  `_source_form_on_accept` 候选手序修正（证据字面 SSOT 优先、base 仅空证据时抄用）。
- [x] canonicalize accept 防护（run9 深挖：LLM 自挑繁体名建平行 master row →
  digest key 漂摆 kill-loop）：提案名与既有 master 字形相符 → 并入既有 master
  （aliases ∪），不新建 row。
- [x] 验证：`uv run pytest tests/test_canonical_vote.py tests/test_evidence_merge.py -q`
  （121 passed）+ 全量 `uv run pytest -q`（1961 passed；3 失败 = 分支既有基线债
  test_docx×2、test_term_type_guide×1）+ ruff 全绿。

### Step 7 — 全量检查与二跑验收（B1：understand 跑两次）
- [x] ruff 全绿（`uv run ruff check trans_novel tests`）。
- [x] 全量回归绿（见 Step 6）。
- [x] pipe 实跑 11 轮（run1–run11，vLLM 直连 Qwen3.5-27B）：全程无 `invalid literal` 崩溃。
  - run2 残余 61/75 fallback（三键壳形）→ 主键壳解包修复；run4 39/60 字形变体 mismatch
    → `_source_matches`；run5 char_digest 28→61、fallback 61→8；run6 source 欄收敛
    （漂移 rec 39→5、fallback 0）；run7 治 stale seed 字形双轨（附录四）；run8 孤儿
    digest keys 26→0；run9 canonicalize 自挑繁体名再造双轨（附录五）→ accept 防护；
    run10 孤儿 0、merged 2；**run11：merged 0、fallback 0、capped 9（零 LLM）、
    孤儿 0、1.7 分钟——终局 steady state 达成**。
- [x] 二跑 digest 命中/封顶验证（run10/run11 窗口）：merged≤2→0；capped 9 稳定
  （受保护重试通道，重试 = 证据变更或清 merge_fail_streak）；分析层 digest 孤儿 0。

## 回滚点

- 均为行为小步（每文件 <80 行 diff）；单 git add 每步一提交草案（不由 AI 执行 commit）。
- 异常回滚：`git checkout -- <file>` 前先备份 patch（用户确认纪律照旧）。

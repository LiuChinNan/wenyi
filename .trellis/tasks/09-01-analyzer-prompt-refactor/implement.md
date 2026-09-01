# Implement：分析提示詞重構（書級+逐章）

> 前置：design.md 已定案。執行者：trellis-implement sub-agent（dispatch prompt 以
> `Active task: …` �頭）。

## 步驟清單（依序）

1. **基準捕獲**（改碼前）：
   ```bash
   python3 - <<'EOF'
   from trans_novel.agents import prompts
   names = ["analyzer_system","analyzer_user","analyzer_chapter_system","analyzer_chapter_user",
            "merge_character_system","merge_character_user","canonicalize_system","canonicalize_user",
            "vote_merge_character_system","vote_merge_character_user","vote_merge_term_system",
            "vote_merge_term_user","vote_style_system","vote_style_user","chapter_digest_system"]
   import pathlib, json
   out = pathlib.Path(".trellis/tasks/09-01-analyzer-prompt-refactor/research/baseline")
   out.mkdir(parents=True, exist_ok=True)
   for n in names:
       (out / f"{n}.txt").write_text(prompts.render(n, src="ja", tgt="zh_TW"), encoding="utf-8")
   EOF
   ```
2. **常數重構**（prompts.py）：
   - 新增 `_ANALYZER_TITLES` / `_ANALYZER_SKILLS`，組合替換 `_ANALYZER_IDENTITY`（design §1）。
   - 新增 `_RULES_CHAR_SOURCE` / `_RULES_TERM_COLLECTION` / `_RULES_FILL` /
     `_RULES_CHAR_FIELDS` / `_RULES_STYLE_KEYS`（design §2）。
   - 新增 `_CHARACTER_FIELDS_SCHEMA` / `_TERM_FIELDS_SCHEMA`（design §3）。
3. **模板重寫**：`ANALYZER_SYSTEM` / `ANALYZER_USER` / `ANALYZER_CHAPTER_SYSTEM` /
   `ANALYZER_CHAPTER_USER` 按 design §4 映射重寫（四段骨架；ACTION 凍結；
   鍵契約逐字不變；全部繁體）。
4. **順手修**：`CHAPTER_DIGEST_SYSTEM` :999 「守序中立陣營的守序中立陣營的」→ 單次。
5. **守卫測試**：新增 `tests/test_analyzer_prompt_skeleton.py`（design §6 六項斷言）。
6. **驗證**：
   ```bash
   python3 -m pytest tests/test_glossary.py tests/test_term_type_guide.py \
     tests/test_analyzer_whitelist.py tests/test_analyzer_recovery.py tests/test_bilingual.py \
     tests/test_analyzer_prompt_skeleton.py -q
   ```
7. **byte-identity diff**：重跑步驟 1 腳本輸出到 `research/after/`，diff 兩目錄——
   範圍外模板（merge/canonicalize/vote_*/digest）須僅 identity 行差異；
   digest 另允許 :999 一行。diff 報告寫入 `research/diff-report.md`。
8. **fake 實跑**（AC5）：以 fake provider 呼叫 `Analyzer.analyze_chapter`（1 章），
   斷言 `normalize_chapter_evidence` 產出鍵集合不變。
9. **spec 增補**：`prompts-conventions.md` 新增 §9「四段骨架與 persona 常數歸一」
   （骨架契約、byte-identity 驗驗證法、雙語政策收緊延後 C2 的記錄）。

## 風險與回退點

- 高風險檔：`trans_novel/agents/prompts.py`（唯一實作檔）+ 新測試檔。
- 回退：步驟 3 前打 git stash/patch 備份；任何驗證失敗 → 回退單檔重做。
- 不得觸碰：`_ANALYZER_ENTITY_FIELDS`、`_ANALYZER_BILINGUAL_POLICY`、
  `_ANALYZER_FILL_RULE`、`_TERM_TYPE_GUIDE`、merge/canonicalize/vote_* 模板本體
  （identity 行除外）、`normalize_chapter_evidence`。

## start 前檢查

- [ ] prd/design/implement 三件齊且經主上審核
- [ ] implement.jsonl / check.jsonl 有真實條目
- [ ] 基準捕獲已執行（research/baseline/ 存在）

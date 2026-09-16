# Implement Plan — prompt + deterministic guard

## Why

已觀測壞例顯示 Review/Fixer 將污染 glossary target 當全書硬固定譯法，會把括號註釋、角色說明、稱呼策略推回正文。MVP 需在 consistency 放大前切斷。

## Scope

### 改

1. 新增 review-side glossary target policy 純函式，判定 target 是否可作 terminology hard consistency。
2. 在 review issue normalization 階段對污染 target 降權/跳過 consistency。
3. 補強 Translator/Polisher/Reviewer/ReviewAgent/Arbiter/Fixer prompt：語氣要翻出來，且不能被 glossary target 洗回 plain/canonical。
4. 補強 glossary producer prompts（extractor/history/refine/vote/merge）：不得重新生產 honorific/prosody/calling-surface 污染 target。
5. 加 deterministic regression tests，不新增 prompt 專門測試檔。

### 不改

- 不新增 DB 欄位。
- 不全量清理現有 glossary.db。
- 不新增 DB schema；但要以 C-lite prompt policy 覆蓋 honorific/prosody guide 核心規則。
- 不改正式 chapter 寫入語義；Review 仍只產生 shadow overlay。

## Ordered checklist

1. 讀 specs：backend index、glossary-guidelines、review-pipeline、prompts-conventions、guides cross-layer。
2. 實作 policy helper：輸入 `GlossaryTerm`，輸出 status/reason/action。
3. 實作 `normalize_review_issues()` guard：
   - canonical term 可解析；
   - `consistency.kind == "term"`；
   - term policy 判定污染；
   - 按 Q3 決策 soft downgrade 或 hard skip；
   - 寫 debug-visible 欄位。
4. 補 prompt 政策：
   - translator：source surface 的 honorific/prosody 要功能性重建；不可只輸出 canonical target；prosody≠emotion。
   - polisher：不得把已保留的敬稱/拖音/急停/呼喚感修平。
   - target prosody style：R-18 輕小說預設必須使用更多拖音、急停、重複、波浪號等聲音符號；科普書/非輕小說才依作品/角色/場景混合。
   - reviewer/review-agent：語氣被洗平可報 pragmatics/mistranslation，但 `consistency` 必須空；不得把 R-18 輕小說必要聲音表演判成冗餘/過度/口語不順後修平。
   - arbiter/fixer：不得用 glossary target 抹平語氣或照抄污染 target；fixer 修語氣時要保留或增強必要聲音表演，不得修成平直散文。
   - polish drill：砍重複規則排除 source-evidenced vocal repetition / moans / dragged sounds / abrupt stops。
   - glossary extractor/history/refine/vote/merge：source surface 只進 alias/evidence，target 不承載 honorific/prosody/calling voice。
5. 補測試：
   - `おっぱい -> 大胸（乳首）` 不產生 hard consistency/patch 入口；
   - `波多江 -> 波多江（敘事者，第一人称「我」）` 同理；
   - 合法普通 term 不受影響；
   - aliases/honorific surface 不被誤當 target。
6. 跑驗證命令。

## Validation commands

```bash
uv run ruff check .
uv run pytest tests/test_review_agent.py tests/test_glossary.py tests/test_glossary_agents.py
uv run pytest
```

若全套 baseline 有既有紅燈，記錄失敗測試名稱與是否本 task 相關；不得宣稱全綠。

## Rollback points

- Policy helper 獨立提交/改動可單獨 revert。
- Prompt 文字改動與 deterministic guard 應分區塊，若 prompt 引發渲染問題可只回退 prompt。
- 不碰 DB schema，無資料遷移 rollback。

## Review gates

- Trellis implement agent 實作後，Trellis check agent 做 full-scope review。
- 如使用 `.opencode/skills/implement`，只在 Phase 2 已 start 後使用；如使用 `code-review`，以本 task PRD/design/implement 為 spec baseline。

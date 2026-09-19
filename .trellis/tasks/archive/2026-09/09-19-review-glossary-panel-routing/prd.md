# Review面板新增Glossary逐詞審查與路由切換

## Goal

新增與對話審查完全不同類型的第二種 review task：glossary per-term 審查面板（看→定→鋪→研四步），並以頂層分支按鈕 + 左側 toolbar 切換路由（dialog review vs glossary review）。啟動命令從 `trans-novel speech web` 升為頂層 `trans-novel web`（Workbench 語義）。

## Background

- 現有「reviewing dialog」= `frontend/src/App.tsx:10-170` 單視圖：header（book title + chapter `<select>` + 批量確認）+ `FilterBar` + `SegmentFeed | CharacterInspector` + `SaveBar`；狀態全在 `useSpeechReview.ts:108-237`。
- 前端無 router（`main.tsx:8`，deps 僅 react/react-dom），導航 = 章節 select（`App.tsx:64 handleChapterChange`，dirty 守衛）+ 段內 marker 上一/下一（`SegmentFeed.tsx:113-135`）。頂層路由 + 左 toolbar 全新。
- 後端 dialog 面板 = `trans_novel/speech_web.py:232-343`：`GET /api/v1/book`、`/api/v1/chapters/{ci}`、`POST .../speaker-batch`；`frontend/src/api.ts:35-48` 僅此 3 endpoint，無 glossary endpoint。
- glossary schema（`store.py:298-329`）：`glossary(source PK,target,reading,type,gender,aliases,first_chapter,note,status,provenance,updated_at)` + `term_conflicts`；另有 `type_secondary/keep` 欄位。type 白名單 `TERM_TYPE_PRIMARY_ORDER:store.py:26`。
- per-term 後端已全（CLI）：`cli.py:3563 glossary_review`（deterministic `review_term_verdict:store.py:201`）→ `--apply` retire noise；`glossary_keep:3616`（`set_keep:1026` SSOT）；`glossary_merge:3734`（`pre_group_terms:merge.py:43` + LLM `GlossaryMerger:glossary_reviewer.py:26`）；`glossary_refine:1973`（`refiner.py:46 research + :79 apply`）；`glossary_export:2071`（`export.py:294` candidates CSV 15 欄）；`review_loop.py:55 fix_all`（7 參數 per-term fix → `validate_term_claim(writer=manual)` → upsert + `set_keep(1)`）。
- grep→fix 迴路：`nlp grep:cli.py:2092` → `grep_term:nlp/grep.py:32`（`Occurrence:grep.py:21`）→ `print_occurrences:nlp/util.py:226`（`ch:seg:occ` 冒號契約）；選號 SSOT `parse_selection:grep.py:135`；`nlp fix:cli.py:2222` grep→選號→apply 閉環；`nlp-fix import:cli.py:2155` → `import_pack:fix_io.py:147` 同書回放（5-tuple 計數）；`CANDIDATE_FIELDNAMES 14 欄:fix_io.py:37`；`glossary import:cli.py:2807` 係 DEPRECATED shim（走 `import_pack`）。
- prompts：`prompts.py:1178 GLOSSARY_MERGE_SYSTEM/:1189 USER`、`:1267-1284` registry、`1198 DIALOG_ATTRIBUTION_SYSTEM`。本次 prompt 零改動。
- 關鍵斷層：dialog 面板 chapter-scoped；glossary 面板 book-scoped。**SSOT = live `glossary.db`；`glossary_candidates.csv` 係唯讀 export 快照**（含 `grep_count` 計算欄 + `no_db` 非庫詞，無寫回路，匯出即 stale）。
- Web 落點：`SpeechWebHandler:232`，`do_GET:288`/`do_POST:312`；glossary 分支插 `:305` 404 分支前；寫入沿 `apply_speaker_batch:146` 契約（鎖內重讀 + 全量校驗 + 單次落盤 + `log_event` + revision 409）。
- Vendor 參照（Q5，read-only）：workbench 形 = studio `App.tsx:56`（`useHashRoute:57` + 條件 panels `:230-377`）+ `Sidebar.tsx:93`（`SidebarItem:804` active/badge）；chat = `ChatPage.tsx:81`（modes `:83` + proposal cards）+ `store/chat/types.ts:161/183/209`；TUI 可複用件 = optimistic draft + streaming append（`chat-draft.ts:6/:18`）+ slash autocomplete + proposed-action confirm/cancel（`agent-input.ts:294/:325`）；review 語義 chapter-scoped，approve=commit、reject=rollback（`review.ts:107/:187`）。

## Requirements

- R1：頂層分支按鈕 + 左側 toolbar 切換 `dialog-review` / `glossary-review`；路由機制 = App 內 state 切換（不引 react-router）+ 單向同步 `#/dialog | #/glossary` hash（vendor `use-hash-route.ts` 形）；dirty 跨路由守衛（沿 `App.tsx:64`）。
- R2：glossary 面板四步——看（book-scoped list + deterministic verdict/reason + keep/status 顯示）、定（可編輯欄 source/target/type(enum)/subtype/gender(enum)/extra → `fix_all` 單詞寫回）、鋪（`--grep source` scroller 顯示 `ch:seg:occ` 命中 → grid 多選 → `import_pack` 回放）、研（單詞 refine chat：research proposal → confirm → apply；merge/conflicts 首版唯讀）。
- R3：複用既有語義（verdict/fix/grep/import/refine），不另起爐灶；讀 DB schema + prompts + python codes 已完；vendor 模式借鑑已完。
- R4：dirty 守衛跨路由一致；保存欄沿 `SaveBar` 形（計數 + undo + save-all）。
- R5：`trans-novel speech web` → 頂層 `trans-novel web`（`cli.py:2687` 遷移，`start_speech_web:350` 複用）；舊子命令刪除（breaking）；文檔/腳本引用同步改；`.trellis/spec/backend/speech-web.md` §1 scope + §2 簽名同步更新（否則新規違 spec）。

## Acceptance Criteria

- [ ] `uv run trans-novel web <epub>` 啟 workbench；`speech web` 已刪（help 無此命令）。
- [ ] 兩路由可切；任一 dirty 下切路由被攔截（守衛文案沿切章模式）。
- [ ] glossary list 為 book-scoped；每條 verdict/reason/keep 可見；GET 零 event 寫入。
- [ ] 單詞 fix 落庫三處（db + canonical + 選集 NER）且 `keep=1`；非法行整批 400 零寫入。
- [ ] grep scroller 命中 `ch:seg:occ`；多選 apply 回傳計數正確；空選 disabled。
- [ ] refine research 零寫庫；未 confirm 的 apply 被拒；confirm 才落庫。
- [ ] revision 不符 409 零寫入零事件；未知 `/api/*` 404 非 SPA。
- [ ] `uv run ruff check .`、`uv run pytest`、`pnpm --dir frontend test` 全綠；`speech-web.md` 已同步。

## Out of scope

- LLM merge adjudication 上 web（首版 conflicts 唯讀；仲裁下一切片）。
- candidates CSV 全量匯入重做（僅選中 indexes 經 `nlp-fix` 寫回在範圍內）。
- `speech_web.py` 檔名重命名（v1 保留；follow-up）。
- react-router 引入（deep-link 需求出現才加 hash 路由）。

## Decisions

- Q1：SSOT = live `glossary.db`；CSV 唯讀快照。Q1-refined：可編輯欄 + grep scroller + grid 選集 + `nlp-fix` 寫回。
- Q2-scope：agent chat 首版僅單詞 refine（a）；merge 唯讀。
- Q3：App 內 state 切換。Q4：`speech web` 直接刪，無 alias。Q5：vendor 已掃（上 Background）。

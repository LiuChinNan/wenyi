# 實作計畫：r18 註記三職能拆分

## A. registry 文案（`trans_novel/agents/editor_notes.py`）

1. `preset_R18_literary_master`：persona 改「守序中立陣營的資深$src_label文學翻譯與官能小說編輯」；
   action 改文義補充四點（原文寫法→裝置類型→譯文取哪支→被丟那支的場景效果）＋硬禁清單
   （生理機制/解剖名詞/神經傳導/器官反應）。
2. `preset_R18_coach_master`：persona 改「守序中立陣營的實戰派 PUA 教練與男凝 AV 導演」；
   action 改四點操作拆解（這一步做什麼→訊號判讀→下一步選項與風險→常見錯誤）＋硬禁清單
   （解剖學/神經傳導/不應期）。
3. `preset_R18_female_master`：persona 改「守序中立陣營的女視角官能小說家與女性身體經驗研究者」；
   action 改五感＋刺激＋開關＋回應（四段因果鏈搬回此條）；kind/kind marker 不動。
4. 頂部註解改寫成三職能表（誰負責什麼、為什麼不能共用因果鏈）。

## B. 偵測判準（`trans_novel/agents/prompts.py`）

`EDITOR_NOTE_DETECT_SYSTEM` 的 r18 三條改為「證據型」判準（見 design §3），並補規則：
同段可多 kind 但每個 kind 各自需達門檻；不得因「本段是性描寫」就全列。

## C. 測試同步

`tests/test_editor_notes_validate.py::test_preset_clauses_and_markers`：
- literary：含 `雙關`/`歧義`/`俗諺`/`嚴禁`；**不含** `性開關`
- coach：含 `下一步`/`訊號`/`節奏`/`男讀者`；**不含** `性開關`
- female：含 `五感`/`刺激`/`性開關`
- 移除原本「兩條都要刺激/性開關/性感受/性反應」的斷言。

驗證：`uv run pytest tests/test_editor_notes_validate.py tests/test_editor_notes_agent.py -q`

## D. 單章實跑驗收（成本 ~30k tok）

```
export STRATA_API_KEY=...; uv run trans-novel editor-notes <該書>.epub --chapter 12
```
檢查：
1. 三 kind 條數（literary 應 >0 且聚焦語文裝置；coach 應為指令式；female 應有五感）。
2. 禁詞掃描：literary 與 coach 的 text 不得出現 `Cooper|神經叢|交感|副交感|不應期|解剖`。
3. 同段多 kind 比例（目標 <50%，現況 62/96）。

## E. 收尾

1. 全量 `uv run pytest -q`＋`ruff check`。
2. spec `prompts-conventions §28` 加三職能表與判準互斥條；index 掛行。
3. `git_commit_msg` 草稿；等主上批准 commit。
4. 主上同意後全書重跑（~500k tok）。

## 回退點

- 單章實跑若 literary 0 條（判準過窄）→ 放寬列舉或改用「譯文丟義」通用描述後重跑；
  不得直接放寬到「性描寫即可」。
- 若 coach 仍出現解剖學 → 收緊硬禁為「不得出現任何器官學名或神經/激素名詞」。

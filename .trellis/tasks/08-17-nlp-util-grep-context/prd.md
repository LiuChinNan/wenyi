# nlp-util --grep 全文檢索 + 上下文對齊輸出

## Goal

新增 `nlp-util --grep XXX --before N --after M`：在書的 nlp sidecar（`ch*.nlp.json`）
全文檢索 token，輸出命中段的上下文（前 N / 後 M token），tok 值與 pos 值**垂直對齊**
多行顯示，含 tok index 與 segment index，讓主上（不懂 JA）能檢視標注對錯並銜接
`fix-nlp --idx` 修正閉環（A2）。

## Confirmed Facts（codebase 實證）

- `nlp-util` 現況（cli.py:2009-2049）：`--pul/--pur/--pu` 篩選 POS，逐命中印單行
  `{ch}: {tok[i]}`——無 segment index、無 pos 顯示、無上下文、無對齊。
- sidecar 結構（runner.py:913-918 + 真書實錘）：`segments[].{index, tok, pos, ner,
  sentences}`；`index` 與 chapter JSON segments 同構（T05 契約，消費端以 index 值配對）。
- **sidecar 無 source 欄位**；原文可由 `"".join(seg["sentences"])` 重建（保真守則
  runner.py:514：join == source 才寫；真書實錘 tok 串接 == sentences == 原文）。
  sentences 為**可選投影**——缺 sentences 的舊 sidecar 需 fallback（tok 串接或跳過）。
- `nlp-util` 已用 `_runstore_for`（epub 檔名契約，cli.py:2021）。
- 純唯讀命令（不寫任何檔案），沿用 nlp-util 定位。

## Requirements

- `nlp-util --grep XXX [--before N] [--after M]`：**grep 目標 = 原文子字串**
  （sentences/tok 串接重建原文，非 tok/pos 值）；匹配可**跨 tok 邊界**（如
  `羽根/田` 拆成 tok N「羽根」+ tok N+1「田」）。
- TOK/POS 是**顯示**用不是檢索用（主上 2026-08-17 定案）。
- **上下文窗口 = token 單位、限同 segment、不跨段**（主上 2026-08-17 定案 C）：
  `--before N` = 命中點前 N 個 tok、`--after M` = 後 M 個 tok，皆限命中所在
  segment 內。
- **`--chapter N` 可選參數**（主上 2026-08-17 定案 A）：缺省掃全書；指定時只掃
  該章（與 `fix-nlp --idx <章>/<段>/<token>` 章定位對齊）。
- 輸出：命中段多行對齊顯示（segment index、tok index + tok value、pos value
  垂直對齊），含命中點前後上下文。
- **命中標示 = Rich 反白/加色**（bold + yellow，主上 2026-08-17 定案 A）：跨 tok
  邊界命中時每個命中的 tok 都標；沿用 P2-9 安全慣例（`Text()` 關閉 markup
  解讀，樣式套物件不拼字串）。
- **多命中同段 = 顯示一次**（主上 2026-08-17 定案 A）：該段所有命中 tok 都標示；
  上下文窗口 = 命中範圍並集（首命中前 N + 末命中後 M）。
- **`--grep` 與 POS 篩選互斥**（主上 2026-08-17 定案 A）：同時指定 → Exit 2；
  無任何條件 → 維持報錯提示。
- **POS 篩選通用化**（主上 2026-08-17 定案 A2）：`--pos TAG` **可重複**
  （`--pos PUL --pos PUR` = OR 組合），case-insensitive（`--pos pul` 也中）、
  支援**所有 POS tag**；**移除 `--pul/--pur/--pu`** 三硬編碼 flag（既有用法/
  測試需遷移）。
- **上下文缺省 = `--before 2 --after 2`**（主上 2026-08-17 定案 A）：開箱即有
  上下文，可顯式覆蓋。
- **`--skip-reviewed`（--grep 專用，主上 2026-08-17 定案 A）**：跳過已審核
  segments。判定 = **occurrence 級**：命中段 (chapter, segment) 出現在任一
  manual dict ner 條目的 `occurrences`（fix-nlp 寫入即 reviewed，reviewed
  SSOT = manual dict occurrences，consumer 比對不寫回 nlp.json）→ 該段跳過。
  資料源：`load_manual_dicts(run_dir/nlp_dict.manual.json)` 的 ner 條目
  occurrences → (chapter, segment) 集合；無 manual dict / 無 ner 條目 → 集合空
  → 全部顯示。與 fix-nlp 閉環：grep 找錯切 → fix-nlp 修（寫 ner 條目含
  occurrences）→ 下次 grep --skip-reviewed 不再顯示已修段。
- 技術細節（orchestrator 定案，YAGNI）：無命中 → console 黃字提示；`--grep`
  空 pattern / `--pos` 空值 → Exit 2；輸出不設上限（`--chapter` 已提供縮小）；
  對齊 = East Asian Width 感知 padding（tok 日文寬字元 / pos 英文窄字元）；
  檢索空間 = `"".join(seg["sentences"])`（舊切句版兼容，== source 保真）。

## 範圍變更：移除段內切句（segment.sentence == segment.source）

- 主上定案（2026-08-17）：**移除「segment source 內再切句」行為**——
  `segments[].sentences` 不再切句，`sentence == segment.source`（每段一個
  sentence = 整段原文）。
- 實錘：sentences 無真實消費者（digest.py:37「只取 tok/pos/ner，不取
  source/sentences」；translator/digest/lexicon 皆不吃）——下游零影響。
- `token_eos`（config.py:85,229 三態 yes/no/auto）存在理由 = 切句方式選擇
  （yes=EOS 模型、no=`_SENT_SPLIT` regex、auto=ja regex / zh·en EOS）；
  切句移除 → **EOS 模型句界整棵移除**（`token_eos`/`_eos_pipe`/
  `_ensure_eos_pipe`/`_PIPE_CACHE`/`_uses_eos_model`），runner.py:905
  缺 sentences 重標邏輯重審；`_SENT_SPLIT`（ingest/segmenter.py:25）
  ingest 層另有使用，**勿動**。nlp-eos-regex-split 任務決策標 DEPRECATED。
- **既有 sidecar 更新方式 = A**（主上 2026-08-17 定案）：不加失效機制——主上
  重跑 prepare-nlp 後新 sidecar 才有 `sentence == source`；`--grep` 檢索空間 =
  `join(sentences)`（== source 保真），舊切句版 sidecar 兼容可用。維持 Rerun
  不影響硬約束（sidecar 校驗 = digest + analyzer_id 兩欄位，不動）。
- **對 --grep 的影響**：檢索空間 = segment 原文 = `sentence`（== source）；
  既有舊 sidecar（切句版）join(sentences) 仍 == source（保真守則），兼容可用。
- **實錘（2026-08-17，全裸書 ch5 seg 6）**：chapter source =
  `'「あんっ……波多江くん……おっぱいも、触って……ねっ……」'`（`……` 雙連點，
  一整段不切）；sidecar sentences = `["「あんっ…", "…", "波多江くん…", …]`
  （9 塊）——切碎來自 regex `_SENT_SPLIT`（lookbehind `[。．.!！?…\n]`）在
  **每個 `…` 後切**，`……` 被切成「…」+「…」。join == source 保真成立
  （sidecar 自足檢索仍正確），但主上定案 sentence == source 不切。
  該段 tok 亦碎（「波多江」拆 波/多/江 單字 + 空字串 tok）——模型對 R-18
  語料不熟，正是 fix-nlp 要修的錯切；--grep 偏移對應須處理空 tok（佔 0 偏移）。

## Acceptance Criteria

- [ ] `nlp-util $BOOK --grep 波多江 --chapter 5` 對真書全裸書輸出 7 個命中段
      （seg 6/12/58/63/123/408/411，2026-08-17 實錘）：段標頭
  `[chN.nlp.json:<segment index>]`、tok 行 `(i) tok`、pos 行垂直對齊（EAW 感知）、
  命中 tok 反白（含跨 tok 邊界如 `波多/江` 時每個命中 tok 都標）
- [ ] `--grep` 檢索空間 = `"".join(seg["sentences"])`；舊切句版 sidecar 兼容
      （join == source 保真）；跨 tok 邊界命中正確（子字串覆蓋 N/N+1）
- [ ] `--before/--after` token 單位、限同 segment；缺省 2/2；多命中同段顯示一次
      窗口 = 首命中前 N + 末命中後 M
- [ ] `--chapter N` 只掃指定章；缺省全書
- [ ] `--pos TAG` 可重複（OR）、case-insensitive、任意 tag；`--pul/--pur/--pu`
      已移除（CLI 不存在、測試遷移至 --pos）
- [ ] `--grep` 與 `--pos` 互斥 → Exit 2；無任何條件 → Exit 1 報錯提示；
      `--grep ""` 空 pattern → Exit 2；無命中 → 黃字提示
- [ ] `--skip-reviewed`（--grep 專用）：命中段 (chapter, segment) ∈ manual dict
      ner occurrences → 跳過；無 manual dict → 全部顯示；--pos 不適用（互斥
      檢查不受影響）
- [ ] 切句移除：`_sentence_projection` 非空段輸出 `{"sentences": [source]}`；
      `token_eos`/`_eos_pipe`/`_ensure_eos_pipe`/`_PIPE_CACHE`/`_uses_eos_model`
      移除；config `token_eos` 欄位移除；runner.py:905 缺 sentences 重標邏輯重審；
      `_SENT_SPLIT`（ingest）勿動；nlp-eos-regex-split 決策軌跡標 DEPRECATED
- [ ] 既有 sidecar 校驗不變（digest + analyzer_id 兩欄位），Rerun 不影響
- [ ] `uv run pytest tests/ -q --ignore=tests/test_nlp_real.py` 全綠（基線 932）；
      `uv run ruff check trans_novel/ tests/` 全綠

## Out of Scope

- `--ner` 篩選（未來；顯示器設計成可複用形狀即可）
- 舊 sidecar 遷移/失效機制（A 定案：不加，主上重跑 prepare-nlp）
- ingest 層 `_SENT_SPLIT`（segmenter.py 另有用途，勿動）
- 輸出不設上限（`--chapter` 已提供縮小）
- 既有 sidecar 資料遷移（重跑後自然更新）

## Notes

- 主上要求：第一性原則 + 對抗性審查 + geju/goudi/implement/code-review skills 輔助 brainstorm。
- 對齊須 East Asian Width 感知（tok 日文寬字元 / pos 英文窄字元），普通 padding 會錯位。
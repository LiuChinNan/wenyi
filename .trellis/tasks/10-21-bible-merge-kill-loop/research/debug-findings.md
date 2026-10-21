# Debug Findings — bible merge kill-loop（2026-10-21 全实证）

来源：`pipe_p1.sh onethree-那些年，属于我的校园女神（改写）.epub` 运行 30+ 分钟后
`错误：invalid literal for int() with base 10: '22。6'`，且每次重跑同样 ~30 分钟。

证据语料：`state/那些年_属于我的校园女神_改写/`（analysis.json / canonical.json /
llm_request_logs.jsonl 5938 行 / events.jsonl 7278 行 / glossary.db）。

## 症状 1 — int() 崩溃（根因：union 越域）

- `trans_novel/agents/analyzer.py:934` `_resolve_votes` 裁决链：多数 → 抽样 tie-break →
  非身份字段平票走「确定性 union」（`_union_clauses`，analyzer.py:294-320，top-3 以全角
  `。` 连接，为散文描述字段设计）。
- 但该分支对**所有非 identity 字段**生效，扫到结构性字段：
  - `first_chapter` 平票 `{"6":1,"22":1}`、抽样无值 → union 按 (票数 desc, specificity desc,
    字串 asc) 排序 → "22"(2字, specificity 2) 胜出 → 产出 `"22。6"`。
  - `type_secondary` 平票 → `"erotic_concept。cultural_ref"`。
- 产物作为【确定性裁决结果】进入 `vote_merge_term` prompt（prompts.py:958 `$resolved`），
  LLM 逐字回传（llm_request_logs 2026-10-20 12:11 与 23:50 实录）。
- 落盘 analysis.json 后 `seed_glossary(final=True)` 于 `analyzer.py:1198/1225`
  `int(tm.get("first_chapter", 0))` → ValueError → CLI 顶层 `错误：`（cli.py:218 等）。
- glossary.db 本身干净（first_chapter 均 INTEGER）；污染只在 analysis.json + LLM 日志。

## 症状 2 — 角色归并 100% fallback → 每轮重做 ~66-70 次

- `vote_merge_character`（analyzer.py:1640）要求 `_is_single_root_object(data)` 且 source 匹配。
- 此书角色 rich merge LLM **系统性**返回包裹壳 `{"characters":[{...}]}`（23:41-23:42 多条
  response 实录；155 条 char-like response）→ 单根校验不过 → fallback（analyzer.py:1674-1676）。
- fallback 语意（understanding.py:186-1943 R3）：不写 digest、下轮重试 → 每 finalize cycle
  `merged_characters: 66-70` 恒定重做（events.jsonl 17:37→00:55 八次 bible_finalized 全部如此）。
- `analysis.json` 的 `characters_digest` 恒为 **0 条**——全 fallback 全 pop。

## 症状 3 — 术语 digest 悬空 → 每轮重做 ~130-400 次 LLM merge

- `analysis.json["terms_digest"]` 547 个 canon 键，但 `analysis["terms"]` 只有 353 条。
- `_reduce_terms_v2`（understanding.py:1905-1913）digest 命中要求 `prev == digest and
  existing_terms` 且**能按 source 找到 existing entry**；找不到 → 重新 vote_merge_term（LLM）。
- 354→547 的缺口 = 每 cycle 重 merge 的池子（每 cycle ~414 次 LLM 调用）。

## 症状 4 — pipe 三连 invoke understand（）

- `orchestrator.py:107`（prepare 内）+ `cli.py:1345`（understand 命令）+ `orchestrator.py:171`
  （translate 前置 ensure_understanding）。pipe_p1.sh = prepare + understand + translate
  → 每 pipe 三次完整 finalize（events.jsonl 23:48 / 00:23 / 00:55 三连）。
- 单独无害（digest 应命中零调用），是症状 2/3 的放大器，不是独立 bug。

## 闭环

int() 崩在 seed_glossary（save_analysis 之后、最终 translate 之前）→ 每次重跑：
全量角色+术语重归并（30-100 分钟）→ 再崩 → 永不收敛。

## 章节层断点续跑正常

21:13 / 23:14 两轮 run 各仅 3 次 chapter_analyze——per-chapter fingerprint 门控正常。
30 分钟烧的是归并重做。

## 附錄（2026-10-22 vLLM 實跑驗證）

- 本地 runtime 變更：litellm proxy 已棄用，直連 vLLM `http://localhost:18001/v1`
  （Qwen3.5-27B，root `./config.yaml` provider=openai-compatible）。
- **殼形實錄（llm_request_logs 00:00–00:42）**：角色 rich merge 回傳三種：
  `{"characters":[x]}`、`{"characters":[x],"terms":[],"conflicts":[]}`（空附屬鍵）、
  `{"characters":[x],"terms":[y],"conflicts":[]}`（非空越權附屬鍵）。第一版 A2
  （要求 keys=={characters}）只接住第一種 → run2 仍 61/75 fallback；第二版
  （空附屬鍵才放行）→ 43 個三鍵殼仍 fallback；終版（主鍵聲明制，附屬鍵不論空
  非空都解包）全接住。附屬鍵內容按 schema 白名單語意忽略（防越權）。
- **B2 封頂實證**（run3, 00:42–00:47, 僅 5 分鐘）：60 canon `bible_remerge_capped`
  零 LLM；對照 run2（40 分鐘、75 char merge LLM 調用、61 fallback）——封頂生效後
  steady-state 成本 ≈ 0。
- **streak 落盤依賴 save 門**：全 fallback 且無其他變更的 cycle 會在 digest 門
  early-return 丟 streak → `terms_changed` 已加 `bool(term_fallbacks)` 修。
- **封頂 canon 的 digest 不寫** → `bible_merge_skipped` 永不出現（needs_merge 非空），
  屬 by-design：真實 LLM 成本已為零；重試通道 = 證據/aliases 變更或清 streak。
- 中途自查發現並修掉自引入 bug：封頂輪 `char_fallbacks` 為空 → capped canon 的
  digest 被 `{**stored, **needs_merge}` 誤寫 → 過濾已含 `_capped_canons`，測試守住。

## 附錄二（2026-10-22 run4「字形變體 mismatch」新形缺陷）

- run4（00:47–01:16）：60 個 canon 其中 60/60 LLM 回傳**離線覆核皆 single_ok**，
  但 39 個仍 fallback——逐一比對 user prompt 的 `【角色 canonical】` 段 vs 回傳
  `source`：**requested 繁體 vs LLM echo 簡體**（丁家的司機→丁家的司机、
  凌詩雅→凌诗雅、傅若昕的男友→男友、偷拍男生→偷拍的男生）。
- 兩類：(a) 簡繁字形變體（zhconv 轉換後相等）；(b) 同義改寫（男友 vs 傅若昕的男友、
  偷拍的男生 vs 偷拍男生——census 只收 (a)；(b) 仍判 fallback，屬真錯形，語意上
  可接受（canonical 名權威由 sampling 端供給）。
- 修：`_source_matches(llm_source, requested)`——NFKC + zhconv zh-hant + 空白
  正規化後相等；`vote_merge_character`/`vote_merge_term` 的 `source_mismatch`
  改用它。真錯形（无关角色）仍 fallback（單測守住）。

## 附錄三（2026-10-22 主上指正定案：source 欄＝源文本字面 form）

- 主上指正「term.source should keep as source form at source text」——經數據
  核實成立：章 evidence 字面＝簡體 `丁家的司机`（源文本字面），而舊 record
  source＝繁體 `丁家的司機` target=null 是**歷史 target-form 字形漂移**
  （39 條 analysis rec source 非章證據字面，由 accept 路徑
  `merged["source"]=requested` 每輪經 canon 行回加固化）。
- 修正：accept 路徑 `merged["source"] = _source_form_on_accept(...)`——
  優先取「與 requested 原始字形不同」的變體字面（證據/抽樣 form）；找不到
  變體（健康書 master==字面、LLM 合成 master 如丁市長）→ requested 原樣。
  **判「不同形」必須用原始字串比對**——正規化（NFKC+zhconv）後變體與
  requested 必相等，第一版用正規化值判差異，自相矛盾，實測立即抓出。
- 實測坑：抽樣 base 的 source 可能就是 master 本尊（同形於 requested）——
  候選順序 base→evidence 若「先中即收」會永遠回退 requested；須掃完找變體。
- rebuild 同人 source 去重（本輪 merge 產物優先覆蓋同 source 既有行）：
  正名後 canon 產物 source 與既有 raw 行同字面，不去重會殘留重複記錄
  （單測 test_accept_path_source_form_convergence_dedups_legacy_drift_row 鎖定）。
- digest keying 不動：當輪仍按 canon（繁體）記 digest，屬允許中間態，
  下輪 canon 重映射為簡體字面後自然齊平。

## 附錄四（2026-10-22 run7 深挖：stale sampling seed 的字形雙軌 canon）

- run7 實證：source 欄正名後，39 條簡體 row 無 digest、26 條**繁體**孤兒 digest
  key——根因非 rename 本身，而是舊 cycles 殘留 `sampling_characters` 繁體 key：
  1) canonicalize fallback（proposal=None）對 unmapped stale raw
     `upsert_character_master(retryable=True)` → **升級成第二 master**；
  2) stale raw 經 `setdefault(src,src)` 自成 canon → 與正名後簡體 master
     平行雙軌：每輪兩套 digest、半收斂持續燒 merge（run6–run7 僅 ~6 canon/輪）。
- 修正（understanding.py，字形收束兩層）：
  a) unmapped_chars 判定字形變體感知：raw 與既有 master 併形即視為已映射，
     不進 canonicalize、不標 retryable（防 retryable row 污染）；
  b) master 對 master 同形異寫（_source_matches）收束為一 canon：master 選
     **章證據字面側**；敗方 master rows 由 rebuild 的 all_char_sources 過濾丟棄
     （其 source 非 raw 字面），digest 以勝出 master 重算一次。
- `_source_form_on_accept` 兩版迭代坑（單測立即抓出）：
  - 第一版候選「先中即收」：抽樣 base 可能就是 master 本尊（==requested 繁體）
    → 永遠回退 requested；改「掃完找變體」。
  - 第二版用正規化值判「不同形」：正規化後變體與 requested 必相等，自相矛盾；
    改原始字串比對。
  - 第三版 base 先於 evidence：evidence 字面==requested 時被變體優先跳過，
    stale base 逆襲；唯一規則 = **章證據字面 SSOT 優先、base 僅全空證據時抄用**。
- 契約句式（主上定案）：source 欄 = 源文本字面 form；requested canonical  
  僅字形差異 → 回歸證據字面；同義改寫/合成 master → requested 原樣；
  canon 身份鍵/digest keying 中間態按當輪 canon 記，下輪重映射自然齊平。

## 附錄五（2026-10-22 run9 深挖：canonicalize 自挑 canonical 名 → digest key 漂擺）

- run9 實錄：`孫燕姿`（c4475a1266d5）、`老大爺`（21d033a9a1ae）以**繁體 canon**
  走 merge，digest 寫繁體 key；row 卻是簡體（`孙燕姿` aliases=['孙燕姿'] self-alias）
  → 下輪 canon 集＝簡體 master → stored digest 孤兒 key、簡體鍵缺失 → 重 merge
  → 永不收斂。run8 剛寫掉的簡體 digest（`孙燕姿` c13f0a2f）被下輪覆滅。
- 根因非 rename/master collapse 本身：run8 收束正確（27 條全簡體、孤兒 0）。
  破壞來自 **canonicalize accept 路徑**：
  1) 觸發：capped canon（fallback retryable=True）每輪重進 canonicalize；
  2) LLM 提案自挑 canonical 名——實錄提案 `{"孫燕姿": {"aliases": ["孙燕姿"]}}`
     「`孫燕姿`」「`老大爺`」（繁體）、「`周校长`: aliases [周校]」——
     canonical 归一提案 prompt 只約束「canonical 取最完整写法」，字形 form 無約束；
  3) accept 路徑 `upsert_character_master(analysis, c)`：c∉index 就**新建 master row**
     （manual=False）——孫燕姿 row 與既有孙燕姿 row 平行雙軌，map 構建後
     孫燕姿 自成 canon（同形 master collapse 選側規則此時已無章證據字面可依——
     兩側皆 row master、證據字面僅簡體側）……此輪實測 collapse 未擋住，
     canon 以繁體落 digest。
- 對策（accept 路徑防護，understanding.py）：提案 canonical 名與既有 master
  `_source_matches` 相符 → **併入既有 master**（aliases ∪ = 提案 aliases + 提案名
  本身），不新建 row；master 集合單調不增、aliases 單調不滅 → digest 漂擺斷源。
  提案名是真新角色才新建。
- 周校/周校长（簡稱 vs 全稱）為**同義改寫而非字形變體**（_source_matches=False），
  保持兩 canon 各自收斂（run9 兩鍵 digest 均已寫）——符合「canonical 名權威
  不讓渡」契約；alias 連結由 LLM 提案併集完成。

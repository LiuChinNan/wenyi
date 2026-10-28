# PRD：QA 一致性掃描軟條目豁免（量測先行）

Parent：`.trellis/tasks/10-28-glossary-batch2`

## Why（含假設被自身證據否證的部分）

**原始假設**：跨章一致性掃描把 glossary 全量丟給 LLM 判「術語譯法是否前後統一」，描述性條目（ACTION／TERM／擬聲擬態，主庫佔 67.5%）本該隨語境變 → 產生假陽性 issue 灌爆 QA。程式面確實無過濾（`consistency.py:151` `glossary.all_terms()` → `:166` `terms_in` subset；legacy `:239` `terms_active()`）。

**2026-10-28 實測反證**（唯一一份真實 QA 結果：`state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/qa/qa-20261025-210956-344718/result.json`，39 章、8 issues）：

| issue | 對應 DB 條目 | type | 若豁免 anchor 是否被 suppress |
|---|---|---|---|
| 「ヒワイセッツ」兩種譯法 | 在庫 | GPE（rigid） | 否 |
| 「豊葦」未照對照表譯「豐葦」 | 在庫 | PERSON（rigid） | 否 |
| 「ココナッツジュース」椰子汁／椰汁 | **不在庫** | — | 否（來自章摘要比對，非 term 池） |
| 「Nice boat.」未譯 | **在庫**（`source="Nice boat."`，`target=好船。`，`provenance=auto`） | IDIOM（anchor，`status=conflict`） | **是**（唯一可觀測代價） |
| 「前／後」分話標記不一致 | **不在庫** | — | 否（結構問題） |
| 「第六章」vs「第X話」 | **不在庫** | — | 否（結構問題） |
| punctuation ×2 | — | — | 否（與 glossary 無關） |

該書 DB 池：399 條，rigid 80（20.1%）／anchor 319（79.9%）。**6 條 terminology issue 中，錨定於 anchor 條目的為 1 條**（`Nice boat.`）。

→ 「軟條目造成假陽性」在此樣本上**仍不成立**（那 1 條 anchor 命中是真實 issue，不是假陽性）。本 child 的問題因此重新定義為：**注入池 token 成本**與**規則可追溯性**，而非假陽性抑制。

> **更正記錄（2026-10-28，量測 lane 抓錯，主 orchestrator 複核確認）**：本節初版把 `Nice boat.` 標為「不在庫、anchor 命中 0/6」。錯誤來源是主 orchestrator 用 `source='Nice boat'`（無句點）精確查詢，回 0 就下結論；實際 `source` 含句點。已改正為 1/6。教訓：**「查無」不等於「不在庫」，字串查詢必須用前綴／LIKE 再確認一次。**

另註：QA issues 目前只落 `qa/qa-*/result.json` 與報告的 `consistency_issues`（`orchestrator.py:445`），**不自動改稿**，故假陽性的代價是報告噪音與 token，而非譯文污染。

## What

### D1 — 量測（零 LLM，必交付）

對每個存在 `qa/qa-*/result.json` 的 run：

1. 以存檔的 `chapter_digests` 重算 `ConsistencyChecker` 的實際注入池（`GlossaryStore.terms_in(all_terms, digests_text)`），分別統計 rigid／anchor 條數。
2. 用 `estimate_prompt_tokens`（既有工具）估算整池渲染後的 token，與「只留 rigid」版本的差額與百分比。
3. 把既有 qa issues 逐條分類：命中 rigid 條目／命中 anchor 條目／非 glossary 來源（沿用上表方法，擴大到全部可用樣本）。

產出：`research/qa-pool-measurement.md`（含每本書數據表與計算命令）。

### D2 — 決策（主上裁決，附建議）

預先登記的判準：

- 若 anchor 佔注入池 **< 50%**，或估算節省 **< 10%** → **建議 kill**（收益不抵程式碼與快取語義的複雜度）。
- 若估算節省 ≥ 20% 且既有 issue 分類顯示 anchor 命中率低 → 建議 go。
- 其餘區間：列數據請主上裁決。

**依現有唯一樣本，本 child 的預設結論為 kill**；D1 只負責提供「是否值得翻案」的數據。

### D3 — 若 go 才實作

1. `ConsistencyChecker.check` 的三處 term 池按 `binding_of(t.type) == "rigid"` 收斂（`consistency.py:151`、`:166`、`:239`）。
2. **快取指紋**：`_review_glossary_fingerprint`（`review_workflow.py:287`）只雜湊 `(source, target, type)`，屬純 DB 內容 → 程式碼層的規則變更不會使舊 QA 結果失效，可能重用過期 issue。若 go，必須把規則標識（如 `consistency-term-pool:rigid-v1`）併入 `checker.system_digest()`，讓規則變更觸發重跑。
3. 不改 `consistency_system` prompt 文字（豁免靠輸入集合，不靠自然語言——與 `prompts-conventions` §26 一致）。

## Acceptance

- **A1**：`research/qa-pool-measurement.md` 存在，含至少 1 本書的 rigid/anchor 池數據、token 估算、既有 issue 分類表，以及可重跑的命令。
- **A2**：決策（go／kill）寫入本 PRD 的「決策記錄」小節與 `task.json` meta。
- **A3**：若 kill —— `git status --porcelain -- trans_novel tests` 必須為空（不得留死碼）。
- **A4**：若 go —— 單測驗證 subset 只含 rigid；快取失效測試（規則標識變更 → 不重用）；`uv run pytest -q` 全綠、`uv run ruff check trans_novel tests` 淨。

## 決策記錄

**2026-10-28｜裁決：KILL（不做程式碼變更）｜裁決人：主 orchestrator，依預先登記判準**

量測報告：`research/qa-pool-measurement.md`（腳本 `research/measure_pool.py`，主 orchestrator 已獨立重跑複核）。

| 指標（實際注入池＝生產真實口徑） | qa-20261025 | qa-20261028 | 門檻 |
|---|---|---|---|
| 注入池總數 | 5（rigid 4／anchor 1） | 4（rigid 4／anchor 0） | — |
| anchor 佔注入池 | 20.0% | 0.0% | < 50% → kill |
| token 節省 | 3.3% | 0.0% | < 10% → kill |

**兩個 kill 條件同時成立且不擦邊。** 關鍵事實：`terms_in` 的匹配面是 39 章 × 平均 96.9 字的章摘要（合計 3779 字），399 條池只注入 4～5 條——「整池 399 條丟給 LLM」在分塊路徑下不存在，所以省不到 token。

**反面證據（為何不翻案）**：唯一被觀測到的 anchor 命中（`Nice boat.`／IDIOM／`status=conflict`）是**真實 issue**，不是假陽性。豁免 anchor 會讓這類「對照表已標衝突卻沒照譯」的漏譯失去偵測。省 3.3% token 換掉一個真實檢查能力，不划算。

**保留的翻案口徑（未實作，寫在這裡以免日後重複量測）**：

1. **legacy 路徑**（`llm.max_tokens=None`，`consistency.py:239` 的 `terms_active()` 整池注入）：整池 399 條、anchor 79.9%、估算節省 69.5%，兩個門檻都會過。但 repo 根 `config.yaml:28` 已設 100000，兩份觀測 run 都走分塊；`trans_novel/config.yaml` 模板無 `max_tokens`（默認 None）。**若日後預設改成無 ledger，此 child 值得重開。**
2. **窄規則**：只豁免 `binding=anchor` 且 `status != "conflict"` 的條目——可保住 `Nice boat.` 這類真實偵測。但依據只有 n=1，樣本不足以支撐規則設計。
3. **樣本不足**：n=2、同一本書、只取每章首 3 段＋尾 2 段。其他書無 qa 記錄，量了是空想。

## 不做

- 不改 consistency prompt 文字。
- 不動 review arbiter 的 term consistency 判定路徑（`REVIEW_ARBITER_SYSTEM`，已於 `669765c` 前的 `prompts.py:451` 有軟條目條款）。
- 不改 QA re-entry 閘的其他輸入（ledger／digests／system digest 語義）。

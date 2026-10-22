# PRD：批級 grep 過濾翻譯 prefix（術語+角色）＋ 重試拆半 ＋ 對齊失敗可觀測

## Goal（第一性原理）

翻譯請求的 user prompt prefix 應只含「本批用得到的資料」。現狀把章級術語快照（本書近似全表 2,903 條）整包塞進每一個請求；逐段兜底時甚至為 60 字段落重付 10 萬字 prefix。後果：

1. token 巨量浪費（本 run：39.2M prompt tokens，前綴快取命中 0%）；
2. prompt 越長，模型段數計數 / JSON 完成越不穩 → 對齊失敗 → 逐段兜底 → 惡性循環（尾端 83 筆一段一請求）。

問題一句話：prefix 選擇粒度錯一層（章級 → 應為批級），不是 batch 策略錯。

## Confirmed facts（細節見 research/batch-prefix-log-evidence.md）

- batch 分佈正常（n=12–52），尾端 83 筆 n=1 是 `translate_batch` 兜底路徑產物（`agents/translator.py:202-295`）。
- 失敗兩形態：段數 ±1 漂移、JSON 截斷（content 停在 1,002–1,873 字、切在字串中間）。
- `chapter_term_snapshot`（`pipeline/translation.py:641-648`）章級匹配；`_call_batch` 收整包直塞（`agents/translator.py:141`）。
- 角色側已批級（speaker 口徑），但「被提及未說話」的角色不注入；`char_index.char_keys` 已有 source/alias/target NFKC 鍵集可重用。
- AlignmentError 重試 3 次全程無事件落地。

## Requirements

- **R1（P0，主上指令）批級術語 grep**：注入條件 = `term.source` 或任一 `term.aliases` 命中當批 source 文本（`"\n".join(sources)`）。複用 `GlossaryStore.terms_in`（NFKC、alias 匹配、provisional 過濾內建，SSOT；禁止另寫 matcher）。章級 `chapter_term_snapshot` 保留為候選池，批級再濾。
- **R2（P0，主上指令 2026-10-22 定案）角色＝章級 grep**：角色（rich 檔 + lock 鎖）的「提及」判定在**章級**——以章文本 grep `char.source`/`char.aliases`（**不含 target**，OQ1 已決）；命中角色即為本章注入集合，章內各批一致（前綴跨批 byte 穩定，護前綴快取）。批級說話人邏輯既有原樣保留：lock 逐段 speaker 邊界、unresolved/mixed 段豁免強規則都不動。上游在 `pipeline/translation.py` 章首一次過濾後傳入，`_call_batch` 不再做批級 speaker 專屬的 rich 篩除。
- **R3（P0）逐段兜底 prefix 縮水**：`_translate_one` 只注入該段命中的術語/角色（同一把過濾函數的 n=1 退化）。
- **R4（P1）重試拆半**：對齊失敗不得原樣重打 3 次。attempt 1 整批；attempt 2 起拆兩半各試 1 次（成功半按原下標回填 targets）；半批再失敗進既有逐段兜底。半批各自重濾術語/角色（R1/R2）。
- **R5（P1）對齊失敗可觀測**：整批用盡重試進兜底前，經呼叫端注入回調落**一筆** `batch_align_fallback` 事件（chapter / 段 start / 段數 / attempts / 末次錯誤類別）；不逐段刷 log。

## Acceptance Criteria（可觀測）

1. 單元測試（批級過濾，用真實書形 fixture：人名 + 姿態描述混合 2,900 條量級）：未命中條不出現在渲染後 prompt；source 命中條出現；alias 命中條出現；量測紀錄過濾前後術語塊字數，正常章情境下過濾後 ≤ 章級快照 5%。
2. 純函數確定性：同批兩次過濾輸出 byte 相同；批變集 -> 集變（grep-driven）。
3. R2 單元測試：章級提及的角色入 rich（source 命中 / alias 命中 / 未命中三態，**不含 target 鍵**）；本章零提及 → rich/lock 空串 byte 與現狀一致；同章不同批 → rich 區塊 byte 相同（章內前綴穩定）。
4. R4 單元測試：fake LLM 情境（連續失敗 → attempt 2 起拆半；拆半成功回填正確下標；其一在另一半未出現於其 prompt 術語集——grep 隨半批重算）。
5. R5 單元測試：回調恰被呼叫 1 筆，欄位齊；未注入回調不 crash（向後相容）。
6. 既有回歸全綠：`uv run pytest tests/test_translator.py tests/test_translate_pragmatic.py tests/test_glossary.py tests/test_orchestrator.py`；`uv run ruff check trans_novel tests` clean。若既有 prompt 逐字斷言因術語縮小失守，修正途徑逐條列執行報告（不刪斷言息事）。
7. 實測回放（人工）：`./pipe_p1.sh` 接跑本書 1 章，抽查新 `llm_request_logs`：n≈30 批的 user prompt ≤ 本 run 同等批中位數的 50%，n=1 兜底筆數顯著下降；數據貼回任務報告。

## Out of Scope

- Polisher / Reviewer / Consistency 線的術語 prefix 過濾（另案；本次僅 Translator 全鏈路：整批＋拆半＋兜底）。
- finish_reason=length 攔截缺口查因（`_openai_compatible.py:292` 旁路）——獨立 root-cause 任務。
- cache_hit_rate 0% 的 provider cache 欄位查因。
- 術語塊硬長度上限（批級 grep 已是自然上限；避免與 LLM 輸出保護原則重疊的第二道閘）。

## Key Decisions（已定）


- prompt byte 契約回歸：歷史逐字斷言若因術語縮小失守，需逐條列修正途徑。
- 短 alias 誤配（如二字人名 alias 直差異不涉；待實測）：驗收 1 的量測一併觀察命中召回，外溢回報主上。

## Key Decisions（已定）

- OQ1 已決（主上）：R2 提及匹配鍵 = `char.source` + `char.aliases`，**不含** `char.target`；speaker 過濾既有三鍵口径不動。
- 批級過濾（術語）在 `_call_batch` 內做；角色過濾在章級上游做（`pipeline/translation.py` 章首）：MVP、拆半/兜底天然繼承。
- 比對複用 `GlossaryStore.terms_in` 與 `char_index.char_keys`（皆 SSOT）。
- 事件名 `batch_align_fallback`，與既有 `polish_deferred` / `translate_echo_rejected` 命名同級。
- 按調度硬約束：本任務不為 prompt 模板新增專門單元測試檔；確定性邏輯（過濾、拆半、回調）照常測；prompt 行為靠既有回歸測試守衛。

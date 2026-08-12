# PRD — 用 HanLP 句/段分割替代字數分段

> 父任務：`08-11-prepare-nlp-loop`（meta）。本 task 是把翻譯粒度下探到「句子」層級
> 的能力任務（**可延後**，不綁 meta 命令層首版）。依賴：T02（`token_eos` 開關 +
> EOS 模型選擇）、T01（sidecar 契約 [定]，句界是 sidecar 分析的第二投影）。
> 複雜任務：start 前需 `design.md` + `implement.md`。
>
> **v9 對照（2026-08-12，meta 方向糾正後）**：本任務方向**不變**（EOS 句界能力
> 仍可延後，不阻塞 v9 命令層）。v9 的 `review-nlp --sentence S` 用**現有
> segment_ref**（`ch{N}-text{M}`，review_loop.py:751），**不綁 EOS**；若本任務
> 完成 EOS 句界，`--sentence` 可選用語言學句界細分，但非首版必要。方向糾正
> 完整軌跡見 `08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md` §0.3。

## Goal

將翻譯粒度（翻譯網格）下探到「句子（stance）」層級，以 HanLP 句子分割（EOS 模型）做源文切分，取代/補強現有的「字數閾值 + 標點 regex」分段。目的：翻譯/對齊的原子單位從「字數塊」變為「語言學句子」——batch 對齊、review 對齊、glossary 抽取都因更精準的邊界而受益。

## Background（證據）

- 現有切分三層（explorer 報告）：
  1. reader 按標題/空行分章分段（`text_reader.py:40-84`）
  2. 超長段按句末標點 regex `_SENT_SPLIT = re.compile(r"(?<=[。．.!！？?…\n])")` 拆（`segmenter.py:25,47-66`）
  3. 批內按 `max_chars_per_batch` 字數貪心打包（`segmenter.py:147-166`）
- 切分依據是**字數 + 標點啟發式**，非語言學句邊界。
- HanLP runner（`runner.py:19-22`）只載 MTL 模型、只出 tok/pos/ner，**無 SENT/EOS 組件**，故目前無法直接拿句界切分。
- HanLP EOS 模型（`eos.html`）：zh 有 `UD_CTB_EOS_MUL`（UD2.3+CTB9）；ja EOS 模型待確認（eos 頁截斷未見，設計階段需補抓）。
- **T01 落地後的契約關係（2026-08-11，Oracle review 釐清因果）**：sidecar 已定型 `[定]`（schema_version/source_digest/analyzer_id + segments + lexical_evidence）。**`source_digest` 只 hash 章節 index/segment source（runstore.py:37-52），不涵蓋 EOS 模型、EOS 開關或句界演算法**——所以：
  - **源文變動** → `source_digest` 變 → 觸發 analysis 重建（既有機制）。
  - **EOS 設定/模型變動** → `source_digest` **不變** → 需由 **composite `analyzer_id`**（模型身分含 EOS 組件）或本 task 的 **analysis/rebuild fingerprint** 失效舊句界。
  - **sentence-boundary 欄位首次加入 sidecar 時** → 遞增 `NLP_SCHEMA_VERSION`（runstore.py:34），舊檔視為過期重跑。
  - 此因果必須寫死在設計中，避免「換 EOS 模型後舊句界被當有效」的靜默誤用（與 T01 契約同源的精神：校驗不符即重跑）。
  - **v9 注意（2026-08-12）**：v9 的 `NLP_SCHEMA_VERSION` 維持 V1 **不遷移**（confidence/provenance 留 correction ledger，sidecar 是衍生投影——見 meta design.md §3、§7）。本任務若新增 sentence-boundary 欄位，需與 T03（ledger/overlay owner）協商版本遞增與 overlay 重建順序，避免與 v9「sidecar 寫入者限 HanLP runner（baseline）+ overlay（覆寫）」契約衝突。

## Requirements（待設計確認）

1. 提供 config 開關啟用 HanLP 句子分割（見 `nlp-config-params` 任務的 `token_eos`）。
2. 加載 EOS 模型（zh: `UD_CTB_EOS_MUL`；ja: TBD），從 HanLP 輸出取得句子邊界。
3. 源文切分優先使用語言學句界；模型不可用/失敗時 fallback 到現有 regex。
4. 翻譯網格以句子為最小單位（「stance」），而非字數塊。

## Open Questions（設計階段回答）

- ja 用哪個 EOS 模型？是否可從 NPCMJ MTL / 其他取得句界？（eos.html 截斷，需補抓/實測）
- 句分割與現有 `max_chars_per_segment` 如何共存（硬上限仍保留？——設計傾向：EOS 句界為下限切分、字數上限仍為硬保護）
- 是否影響 glossary 抽取 / review 對齊（句級 vs 段級）？（源文句界變 → `source_digest` 變 → 重標註；EOS 設定變 → `analyzer_id`/fingerprint 失效——見 Background 因果）

## Acceptance Criteria（草案）

- [ ] config 啟用後，源文按 HanLP 句子邊界切分（非字數）。
- [ ] 模型不可用時自動 fallback 現有 regex，行為不退化。
- [ ] 翻譯輸出網格粒度為句子級；對齊保證（等長/批內）不破壞。
- [ ] 新增離線/單元測試覆蓋句分割路徑 + fallback。
- [ ] **v9 相容**：sentence-boundary 欄位加入不破壞 V1 sidecar 契約與 overlay 重建（與 T03 協商版本遞增）

## 依賴

- 父任務：`08-11-prepare-nlp-loop`（meta；可延後，不阻塞命令層首版）。
- **必等**：`nlp-config-params`（T02）先提供 `token_eos` 開關 + EOS 模型名選擇與白名單校驗
  （**已落地 2026-08-12**；T02 只做選擇/校驗，**EOS 模型載入、句界切分、fallback 屬本 task**——
  所有權邊界見 T02 prd.md 高熵上下文 §EOS 所有權重疊裁決）。
- 契約上游：`r18-resume-nlp`（T01）sidecar 契約 [定]——句界作為第二投影寫入/擴展 sidecar，digest 驅動重建。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）

- **D6 — sentence boundary 作為 source analysis 的第二投影**：句界是同一源文分析的第二個投影，不是新狀態。本 task 擴展 sidecar record 的 sentence-boundary capability（**加入時遞增 `NLP_SCHEMA_VERSION`**）；消費與失效遵循 T01 digest 契約（源文變 → digest 變 → 重建；EOS 設定變 → `analyzer_id`/fingerprint 失效）；保持 `Document→Chapter→Segment` 對齊。
- 依賴：`r18-resume-nlp`（sidecar 契約 owner）先定型 record + digest——**已落地 [定]（2026-08-11）**，本 task 在契約之上擴展 sentence boundary 欄位（契約版本遞增 `NLP_SCHEMA_VERSION`，runstore.py:34）。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

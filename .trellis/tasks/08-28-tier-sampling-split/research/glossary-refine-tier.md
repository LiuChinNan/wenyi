# Glossary-refine tier 查證（R2b，2026-08-28）

## 結論

glossary-refine 本來已固定使用 `fast`，PRD 的「`refine_tier=strong` 需改 fast」
前提不成立，無需改 production code。

## 證據

- `trans_novel/glossary/refiner.py:60`：`Refiner.research()` 呼叫
  `_ask_json(..., tier="fast", default=None)`。CLI glossary-refine 使用此 `Refiner`。
- `trans_novel/config.py:347` 的 `NlpConfig.refine_tier` 是 NLP 標註修正設定；唯一消費者為
  `trans_novel/nlp/refine.py:276`。它不屬 glossary-refine，依 PRD 不修改。
- `tests/test_tier_sampling_split.py::TestStageTierMapping::test_glossary_refine_is_fast`
  以 FakeClient 釘住 glossary-refine=fast。

## 影響

R2b 以既有行為滿足；`nlp.refine_tier` 維持 `strong`，避免跨子系統誤改。

# 人工 gender 方向值寫入閘

## Goal

人工（Web UI／CLI）可寫入 ACTION 四方向值；LLM 路徑維持男／女／未知；零 DDL。

## Blocked by

None（可立即開工）。

## Requirements

- 新增 `MANUAL_GENDERS` 常量：`男/女/未知/male_to_male/male_to_female/female_to_male/female_to_female`。
- `store.set_term_field:968` 與 `review_loop.fix_all:101` 改吃此常量，消雙字面量漂移。
- `validate_term_claim／validate_term_input` 不動（本就不擋 gender）。
- LLM 三模板不出現方向字樣（本 task 不碰 prompts.py）。
- DDL 零變更。

## Acceptance Criteria

- [ ] 人工寫入四方向值成功且讀回一致
- [ ] 既有 `男/女/未知` 寫入行為不變
- [ ] 非法值仍拋 `invalid_gender`
- [ ] `pytest tests/test_cli.py -q -k gender` 全綠

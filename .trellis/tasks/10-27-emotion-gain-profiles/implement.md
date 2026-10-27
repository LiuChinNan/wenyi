# 執行計畫：emotion_gain 檔位

> 執行前必讀：`.trellis/spec/backend/prompts-conventions.md`（render 占位注入/
> 前綴快取/JSON 花括號陷阱）、`.trellis/spec/backend/review-pipeline.md`、
> `.trellis/spec/backend/polish-pipeline.md`。一次只派一個 agent；prompt 模板
> 不寫單元測試（ORCHESTRATION 約束）。

## Step 0 前置
- [ ] grep 校準 `honorific_strategy` 全鏈（config.py:364/468、metrics.py:147、
      translators/fixer 的 render 呼叫端）作為接線樣板。
- [ ] grep 六模板所有 render 呼叫點（含 polisher drill/expand、review_agent、
      arbiter）並記錄於本檔。

## Step 1 config 層
- [ ] `config.py`：`Config.emotion_gain`（預設 faithful）+ `from_dict` 讀
      `language.emotion_gain` + 非法值 fail-loud。
- [ ] `_DEFAULT_CONFIG_YAML` 註解補三值說明。
- [ ] `pipeline/metrics.py:147` 附近事件加 `emotion_gain`。
- [ ] 驗證：`uv run python -c "from trans_novel.config import Config;
      Config.from_dict({'language':{'emotion_gain':'amplified'}})`;
      非法值拋 ValueError。

## Step 2 prompts.py 常數與模板
- [ ] 三常數 EMOTION_GAIN_FAITHFUL / AMPLIFIED / LOUD（文案照 design.md §2）。
- [ ] `render()` kwarg 預設：emotion_gain_clause = faithful。
- [ ] 六 system 模板插 `$emotion_gain_clause`（固定位：pragmatic/ja/honorific 後）。
- [ ] translator `:201` 補檔位指向句；reviewer `:260` added 定義補檔位參照；
      `:127-128` 過時註解改正。
- [ ] 驗證：render smoke（faithful/amplified 兩次、首末六模板）。

## Step 3 呼叫端接線
- [ ] 六類呼叫端 render 傳入 config 值映射的 clause
      （ample: `agents/translator.py:112` 樣板）。
- [ ] 驗證：`uv run ruff check trans_novel`。

## Step 4 構造集雙檔驗證
- [ ] scratch 建構造集 ≥15 對（三組：顯化許可正例／命題型增譯負例／missing 正例）。
- [ ] faithful / amplified 各 ≥3 次跑 reviewer（真實 provider 或 replay 選定後
      記錄命令於本步）。
- [ ] 盲判結果記入 scratch 報告；未達 PRD A3 條件 → 回 design.md 縮判準，
      不得擴權。
- [ ] loud 檔僅驗證文案渲染（行為驗證延後至主上實用場景）。

## Step 5 ch5 seg40 回歸
- [ ] amplified 檔對 ch5 seg40 跑 review：期待不再產生 added 建議。
- [ ] 舊譯「啊……完了……」若被確定灰復，採 review-apply 流程（spec: Review
      Pipeline §Scenario review-apply），由主上確認選號。

## Step 6 收尾
- [ ] full pytest + ruff。
- [ ] `.trellis/spec/backend/prompts-conventions.md` 增補 §emotion_gain 檔位契約
      （常數名、注入位、中文文案 SSOT、非法值 fail-loud）。
- [ ] git_commit_msg 草稿寫入 ./git_commit_msg（不擅自 commit）。

## Rollback points
- Step 1：Config 欄位 aió revert 即還原（無使用者）。
- Step 2/3：單 commit 邊界；faithful 預設 = 現狀行為，僅文案回退。
- 全task 無 state/schema 遷移；YAML 撥 faithful 即等效 rollback。

## Review gates
- Gate A：Step 2 後 render smoke + 主上抽查三段文案。
- Gate B：Step 4 後構造集報告交主上裁決（判準是否縮窄／loud 是否放行）。

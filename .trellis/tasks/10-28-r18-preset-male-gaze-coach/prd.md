# r18 preset 改造：男凝文學 preset＋實戰攻略 preset

## Goal

把 R-18 註記從「學術教授解說明」改為兩個男凝創作 preset，內容強制因果鏈：**刺激（身體／心靈）→ 性開關 → 性感受 → 性反應**，越詳細越好。

## 需求（用戶已定案，2026-10-29）

| 決策點 | 定案 |
|---|---|
| preset 數量 | **兩個新 preset**（用戶選 1+2 拆兩條：一文學、一實戰教學） |
| `preset_R18_literary_master` | persona＝**男凝 AV 導演×資深官能小說家**；口吻＝**男凝描述體**（第三人稱描述她，鏡頭/感官詞彙，非第一人稱攻略）；kind=`r18_literary` |
| `preset_R18_coach_master` | persona＝**PUA 大師×資深男凝 AV 編劇**；口吻＝**實戰教學**（可对男讀者說「這裡／下一句」，但仍屬註記層，嚴禁主張改寫正文）；kind=`r18_coach` |
| 內容結構 | 兩 preset 的 action_clause 皆內嵌四段因果鏈術語：**刺激來源（身體／心理：視覺、觸覺、聽覺、羞恥、權力差、被看見…）→ 觸發的性開關（部位／機制）→ 性感受（主觀質地）→ 性反應（身體表現）**；逐鏈展開、越詳細越好 |
| 學術 preset 去留 | 舊 `preset_R18_female_master`（教授人設）**保留為可選 legacy preset**：key、kind（`r18_supplement`）、marker（編補）**全部不動**，只換 persona/action 文案為學術解說是本業的寫法；既有 ch6 舊註記在 legacy 開啟時仍可渲染（已付費產物不廢）。新 kinds 用新 marker：literary=「編描」、coach=「攻略」（避免與編補撞號） |
| `preset_translator_master` | 不動（lang_teaching 維持編輯客觀腔） |
| 檔位語義 | 總閘＋分閘契約不變；新 preset 未列出預設 off |

## 不做

- 不動三閘、冪等、渲染契約（只加 kind/標籤/文案）。
- 不動 lang_teaching 的偵測判準文案。
- 不重跑 ch6 舊註記（留 state 不渲染；新風格註記由用戶重跑產生）。
- 不引入 yaml 內聯 persona（registry 仍在 code）。

## 驗收標準（可觀測）

1. registry 四 preset：`preset_translator_master`(lang_teaching/編注)、`preset_R18_literary_master`(r18_literary/編描)、`preset_R18_coach_master`(r18_coach/攻略)、`preset_R18_female_master`(r18_supplement/編補，legacy 學術)；preset:kind 1:1 import 校驗不破。
2. 偵測 prompt 候選判準含三個 r18 型別（literary/coach/supplement），判準場景同為「明確性描寫場景」，生成側按啟用 kinds 過濾契約不破。
3. 舊 state `kind=r18_supplement` 註記：legacy 開 → 渲染；legacy 關 → 不渲染、不報錯、重跑保留不清空。
4. `_DEFAULT_CONFIG_YAML` 註解區塊與 `config.yaml` 試跑區塊列出三個 r18 preset key。
5. 測試：registry kind 白名單、驗證測試、agent/run 測試的 fake kind 同步更新；`uv run pytest tests/test_editor_notes_*.py` 全綠；全量回歸（排除 worktree 已知髒三檔）不新增失敗。
6. spec `prompts-conventions` §28 文案更新（四 preset、兩新 kind、口吻契約、legacy 降級記錄）。

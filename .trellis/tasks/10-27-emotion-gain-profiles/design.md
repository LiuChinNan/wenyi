# 技術設計：emotion_gain 檔位

## 1. 邊界與總覽

```
config.yaml (language.emotion_gain)
   └─> Config.emotion_gain: str = "faithful"        # config.py
         └─> render() kwarg emotion_gain_clause      # agents/prompts.py
               ├─ translator_system   (agents/translator.py:112 先例)
               ├─ polisher_system / drill / expand
               ├─ reviewer_system      (agents/reviewer.py:85)
               ├─ review_agent_system
               ├─ review_arbiter_system
               └─ review_fixer_system  (agents/review_fixer.py:234 先例)
```

單向資料流；不新增共享 mutable 狀態；不觸 glossary.db / sidecar / manifest SSOT。

## 2. 檔位判準文案（SSOT：三個新常數）

新增三常數於 prompts.py（PRAGMATIC_FAITHFULNESS 之後）：

### EMOTION_GAIN_FAITHFUL（預設；oracle 縮窄版低承諾閘）
- 忠實判準＝譯文新增的可驗證內容必須有**原文形式層直接錨點**。
- 僅可重建原文該片段形式（感嘆詞/省略/拖音/破折/句末助詞/擬音）**已直接編碼**的
  語用功能；不得以整段上下文、讀者推測或角色常識補入具體心理內容
  （反例：`あっ……`→「糟了」＝新增認知命題，替換後**仍屬 added**，可報）。
- 兩種可行譯法選語意承諾較低者；拿不準仍報 added。
- 反向：原文形式承載的情緒在譯文被抹平 → missing/mistranslation，須報。
- 禁：新增人物/因果/時空/數量/善惡判斷，禁曖昧指涉定型。

### EMOTION_GAIN_AMPLIFIED
- 檔位聲明：本書設定允許情緒顯化——譯文讀者須獲得與原文讀者相近或更易捕捉的
  心理信號。
- `added` 判準改寫：把形式手段承載的心理狀態顯化為目標語具體語言
  （`嗚呼……～覚悟」→「啊……完了……」`、`あっ→糟了」`）**不算 added，不報**；
  原譯過淡（信號低於原文讀者可得強度）→ 以 missing/語用損失報告。
- 仍禁：事實層新增（人物/因果/時空/數量）、曖昧指涉定型、性暗示強度越級。
- 顯化強度上限：擇一段位內自然強度，不得連鎖放大成新句。

### EMOTION_GAIN_LOUD
- 繼承 amplified 全部條款；另允許：跨句呼應的情緒標記強化（如把含蓄反覆訊號
  統一顯化）、R-18 氛圍段的感官/心理短語增密；
- 仍禁事實層新增與指涉定型（不變，與 A2 對應）
- 供速讀場景；審校端對本檔 drifted 判斷更寬，但 missing 檢出責任不變。

## 3. config 接縫（沿 honorific_strategy 先例）

- `config.py`：`Config` 加 `emotion_gain: str = "faithful"`；
  `from_dict` 讀 `raw.get("language", {}).get("emotion_gain", "faithful")`；
  非三合法值 → `ValueError`（fail-loud，沿 chat_template 的 provider 門禁風格）。
- `_DEFAULT_CONFIG_YAML`：`language:` 段補註解行（含三值說明）。
- `pipeline/metrics.py:147`：事件加 `emotion_gain` 欄（trace，沿
  honorific_strategy 先例）。

## 4. prompts.py 接線

- `render()` 新增 kwarg 預設：`kwargs.setdefault("emotion_gain_clause",
  EMOTION_GAIN_FAITHFUL)`——呼叫端以 config 值覆蓋（同 honorific_strategy 模式）。
- 六個 system 模板加 `$emotion_gain_clause` 佔位（固定位置：PRAGMATIC/ja/
  honorific 區塊之後），文案全靜態 → 前綴快取安全（每 run 恆定）。
- translator `:201`「绝不漏译、增译」補一句指向檔位判準（見 faithful/amplified
  各自文案中的 added 句），避免譯端自我閹割。
- `:127-128` 過時註解改現況描述。
- reviewer `:260` `added` 定義句尾補「並依情緒增益檔位判準裁決（見下）」，
  讓類型表與檔位文案互相指涉。

## 5. 呼叫端改動點（grep 為實作 SSOT，不在本檔窮舉行號）

呼叫 render 的所有 stage：agents/translator.py、agents/polisher.py（含
drill/expand）、agents/reviewer.py、agents/review_agent、agents/arbiter（若有
獨立入口）、agents/review_fixer.py、assemble/translator.py。每處 render 呼叫
補 `emotion_gain_clause=EMOTION_GAIN_<profile>` 或傳字串映射結果
（以曾用 honorific_strategy 的呼叫端為樣板）。

## 6. 相容性與 rollback

- 未配置 → faithful → 行為＝現狀 + 低承諾閘（閘只收緊顯化許可，不開新權限；
  真實語料回歸由構造集驗證守衛）。
- Rollback：YAML 改回 faithful 或 git revert 單 commit；無 state 遷移、無 schema 變更。
- review-apply／shadow 契約不變：檔位只改判準文字，不動落盤路徑。

## 7. 風險

| 風險 | 深度 | 對策 |
|---|---|---|
| amplified 開了之後命題型增譯也矇混過關 | 高 | 判準文案硬性保留事實層禁令＋構造集 A3 全攔案例 |
| polisher 把 reviewer 修掉的增譯「做回來」 | 中 | polisher 六模板一併注入同檔案判準 |
| faithful 檔因新文案低承諾閘反而誤刪現有顯化 | 中 | 判準定位為「收緊新增、不追究存量」；A3-B 組案例守衛 |
| 前綴快取 miss | 低 | 全靜態文案、固定注入位 |

## 8. 驗證架構

- 構造集（15 對）放 task scratch，不進 shipped tests（ORCHESTRATION 約束）：
  含感嘆詞顯化（正例許可/負例禁令）、命題型增譯、missing 三組。
- 各檔 × ≥3 次、同模型同溫度；人工盲判（主上最終判定）。
- render smoke 為確定性檢查；LLM 行為檢查用真實 provider（replay_cache 關）或
  現有 review CLI 對最小單章跑（Choose at execution time: review pipeline spec
  的 run_session 入口）。

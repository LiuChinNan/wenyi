# r18 註記三 preset 職能拆分（文義／實戰／女角五感）

## Goal

三個 R-18 編輯註記 preset 各扛**單一職能**，並讓偵測判準互相排斥，消除「同段兩條同樣的生理機制」重複。

## 證據（2026-10-29 實測 `state/全裸が合法のセックス大国…/chapters/*.json`）

- 註記 172 條：r18_literary 81、r18_coach 91、lang_teaching 9。
- **62/96 段同時掛 literary＋coach**，兩者平均 331／439 字，內容皆為生理機制（Cooper 韌帶、布氏神經叢、骨盆神經叢、交感/副交感、不應期、每秒 1.2 次）。
- 反例：最能代表「譯文必丟的日文裝置」的 `射精〘で〙る`（漢字＋強制假名讀）被 **lang_teaching** 寫走，literary 跑去寫乳腺充血。

## 根因

1. literary 與 coach **共用同一條四段因果鏈**（`agents/editor_notes.py` 兩條 action_clause）→ 骨架是生理教學模板，persona 只改開場白。
2. 偵測判準三 kind 共用「明確性描寫場景」閘（`agents/prompts.py` `EDITOR_NOTE_DETECT_SYSTEM`）→ 觸發不可區分。
3. `r18_female` 不存在（`preset_R18_female_master` 仍為學術 legacy）。

## 需求

| preset | kind／標籤 | 觸發判準（互斥） | 內容契約 |
|---|---|---|---|
| `preset_R18_literary_master` | `r18_literary`／編描 | 原文含**譯文必然丟失的語文裝置**（雙關・掛詞・歧義・俗諺・慣用・擬音雙義・審查替字・語域落差：敬語/方言/人稱・省略倒裝） | 原文怎麼玩／譯文只能取哪一支／被丟的那支在本場景的意思。**禁生理機制、禁解剖名詞** |
| `preset_R18_coach_master` | `r18_coach`／攻略 | 段內有**可操作點**（節奏・角度・體位・語言引導・她的訊號→下一步） | 第二人稱對男讀者：這一步在做什麼、怎麼讀訊號、下一步選項與風險、常見錯誤。**禁解剖學／神經傳導／不應期** |
| `preset_R18_female_master` | `r18_supplement`／編補（**key/kind/marker 不動**） | 段內有**女角主觀感受可補**（五感・刺激・開關），且譯文未承載 | 五感（觸/溫/濕/嗅/聽/體內感）→ 什麼刺激 → 哪個性開關 → 身體與心理回應。四段因果鏈**只保留在這條** |

## 約束（不做）

- 不動 `lang_teaching`（現有 11 條品質過關）。
- 不改三閘、冪等、併發、渲染、step 契約。
- 不刪既有 state 註記（重跑時同 kind 成功才替換）。
- `r18_supplement` 的 key/kind/marker 保持不變 → All.epub 5 條已付費舊註記照樣渲染。

## 驗收標準（可觀測）

1. registry 三條 persona/action 符合上表：literary 含「雙關/歧義/俗諺」且**不含** `性開關`；coach 含「下一步/訊號/節奏」且**不含** `性開關`；female 含「五感/刺激/性開關」。
2. 偵測判準三條各自描述自己的觸發（不再共用「明確性描寫場景」單一閘），且保留「寧缺毋濫」。
3. `uv run pytest tests/test_editor_notes_*.py` 全綠（validate 斷言同步新契約）；全量回歸 0 新失敗。
4. 單章實跑（ch12）：literary 註記不再出現解剖學詞彙（Cooper/神經叢/交感/不應期），coach 出現可操作指令語氣，female 出現五感描述。
5. spec `prompts-conventions §28` 同步三職能表。

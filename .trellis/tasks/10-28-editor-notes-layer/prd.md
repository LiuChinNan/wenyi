# 行內編者註記層 editor notes（preset 驅動，平行註記層）

## Goal

於譯文之外建立平行編者註記層：以**可擴展的 editor preset 列表**驅動產生，每個 preset 綁定一個 master persona 與一種輸出 kind。註記存 Segment 獨立欄位，assemble 依輸出格式渲染（epub 腳注 / txt 行內〔編注〕）。譯文契約不動，R18 補充永不進正文。

## Why

- `emotion_gain: loud` 只能改寫譯文句內寫法；語文教學點與 R18 女性性反應補充**無法自然融入正文**——硬塞即破「事實層禁放寬」「等長契約」「review 增譯判準」。
- 教科書場景需要「譯注/編者注」式平行說明；R18 閱讀場景需要原文沒有的感官/生理補充作為額外通道。
- preset 模型讓新增註記類型 = 加一個 preset 物件 + config 一行，不改 pipeline。

## 需求（用戶已定案，2026-10-28 二輪）

| 決策點 | 定案 |
|---|---|
| 物理形態 | **平行註記層**：note 存 `Segment.meta`，assemble 依格式渲染；譯文 `target` 永不夾帶註記 |
| 配置形態 | `language.editor_notes: yes/no`（總閘）+ `language.editor_presets`（分閘，preset key → yes/no） |
| preset SSOT | **code registry**：preset 全集（persona+kind+渲染行為）定義在 code；config 只選 on/off；未知 key fail-loud |
| 產生方式 | **候選點觸發**：先偵測候選段，命中才產生 note（控 LLM 成本） |
| persona | **教授×雙專家組合**（見 design §3）；沿用既有 prompt 句式「守序中立陣營的資深…教授…，使用第一性原則、對抗性審查、思維鍊推理…」 |
| 指令整合 | **兩者都要**：新增 `editor-notes` 獨立指令（prepare-nlp 模式，可單獨重跑）+ 主流程 hook（config 開啟時 review 後自動跑） |
| 註記口吻 | **編輯聲音客觀第三人稱**；persona 只影響生成判準，不進註記正文 |
| R18 邊界 | **只進註記層，永不進正文**；不新增 emotion_gain 檔位 |

## 首發 preset（兩個）

1. **`preset_translator_master`** → kind `lang_teaching`：語文教學註記（日文語法/慣用/文字遊戲/語用構式，含原文引例與解說，讀者為日語初學者，繁中）。
2. **`preset_R18_female_master`** → kind `r18_supplement`：R-18 場景女性生理/心理反應補充描述；只在註記層呈現。

擴展方式：code 加 `EditorNotePreset` + config 加一行（示例：「preset_xxx: yes」）。

## 約束（不做的事）

- **不動**：`target` 內容、translation/polish 等長契約、review 判準、postprocess 標點規範化、glossary、既有 annotation 子系統（A2 源文註釋，命名空間區分）。
- **不新增** emotion_gain 檔位；~~off/lean/full 檔位~~（被 preset 模型取代，作廢）。
- **不允許** yaml 內聯撰寫 persona 文案（SSOT 收在 code；對抗性審查：注入面 + 定義散落）。
- **不設** 註記文字長度上限（LLM 輸出保護原則，glossary SSOT 鍵除外）。
- 首版輸出格式：**epub + txt**；html/markdown/pdf/docx 後續任務。
- preset 允許 yaml 內聯自創 persona：**本版不做**（未來另立任務）。

## 驗收標準（可觀測）

1. `editor_notes: no`：譯文輸出與現狀 byte-identical；pipeline 無新增 LLM 呼叫；hook 與指令皆 no-op。
2. `editor_notes: yes` + 兩 preset 開：測試書章節 state JSON 中命中段 `meta.editor_notes` 非空；同章 `target` 與關閉時 byte-identical。
3. `editor_notes: yes` + 只開 `preset_translator_master`：state 不產生 `r18_supplement`；已存在但 preset 關閉的註記不出現在任何輸出格式（渲染端過濾）。
4. config 出現未註冊 preset key 或非法值 → 啟動即 ValueError fail-loud。
5. epub 輸出含腳注標記與章末註記列表；txt 輸出含行內〔編注：…〕〔編補：…〕（kind 對應標籤由 preset registry 提供）。
6. 重跑指令：已啟用 preset 的註記按 kind 幂等替換，不重複累積；未啟用 kind 的既有註記保留於 state。
7. `uv run pytest` 全綠；既有迴歸（byte-identical/子串斷言）不破。

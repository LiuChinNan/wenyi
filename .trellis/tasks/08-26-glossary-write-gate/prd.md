# SSOT 寫入閘門：store 正規化隔離 + extractor prompt 約束 + spec

## Goal

在 glossary 寫入邊界加確定性閘門，使污染條目無法進入 SSOT 生效狀態；同層規則資料與 audit-skill 子任務共用（單一事實來源）。

## Requirements

- `trans_novel/glossary/store.py` normalize 路徑新增閘門：
  - 依據 audit-skill 產出的 `rules.json` 同源規則檢查 source/target
  - 違例行為＝**隔離待審**：status 標為 `conflict`（或新增隔離標記），保留原始 LLM 輸出欄位供人工複審；不靜默丟棄、不截斷描述性欄位
  - 僅約束 SSOT 鍵位（source/target），符合 LLM 輸出保護原則的 glossary 例外（`store.py:296-307` 先例）
- extractor/analyzer prompt 加約束（輔助層，明確認知其對弱本地模型可靠性有限）：
  - 術語必須是詞/短語級，禁整句
  - target 必須為目標語純淨字形
- **語域一致性約束（2026-08-26 主上裁定：現有術語太文藝腔）**：
  - 根因：`style_brief()`（`analyzer.py:894`）只描述（genre/tone），不下指令；
    extractor 規則「依據本批譯文實際寫法填 target」（prompts.py:773、804「首次
    譯文實際寫法優先」）把首譯的書面腔鎖進 SSOT
  - 改法：
    1. translator system prompt 增加語域指令：術語與用詞須符合【風格簡報】的
       語域；喜劇/口語語境優先台灣日常俗語，禁書面/文言腔
    2. extractor target 選取規則補一句：本批譯文存在多種語域寫法時，取與全書
       語域一致者；風格簡報明示口語腔時勿選書面譯法
    3. `style_brief()` 增加 derived register 行：由 tone/genre 推導一句可執行
       指令（例：「語域=口語俗諺，術語譯名優先俗語」），供下游 prompt 直接消費
- `.trellis/spec/backend/` 新增或更新術語表品質契約文件（寫入閘門行為、規則資料位置、審計流程入口）

## 不做什麼

- 不改審校/fixer 的 tier 路由（已另案處理）
- 不做讀取時補救（攔截只在寫入邊界）
- 不引入新依賴（zhconv 已在環境中）

## Acceptance Criteria

- [ ] 單元測試：向 store 寫入含簡體 target / 々 / 括號註釋 / 句長 source 的條目 → 進入隔離狀態且原輸出可查回
- [ ] 合法條目寫入行為與現狀完全一致（迴歸）
- [ ] rules.json 為 audit-skill 與 store 閘門共用同一份（單一來源）
- [ ] spec 文件落地，含「為何隔離而非丟棄」決策軌跡
- [ ] 全量 pytest 通過 + ruff 乾淨

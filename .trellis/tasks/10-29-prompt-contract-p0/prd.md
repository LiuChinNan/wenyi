# PRD: prompt 契約 P0——解 5 組互斥＋備援預算＋輸出截斷例外

## Why（雙軸審查證據，24 條去重 12）

prompt 層六輪增補後條款達 3677 字，出現**同一 clause 內互相否決**與**閘要求的正是生成端禁止的**：

1. **director 自撞**：`editor_notes.py:259` 要求「下一拍的指令」，`:269` 又寫「不預測之後的行為」；
   detect 判準 5（`prompts.py:1503`）把「下一拍怎麼打」列為候選證據。
2. **GENERATE 規則 7 例外不足**：只放行「內在補寫與擬台詞」，director 下一拍／coach 下一步
   皆非 → 規則 7「不得寫還沒發生的行為」與兩個啟用 preset 直接衝突。
3. **female 反差弧 vs 三態**：`:199-204`「四、痴女化的落點（主動索求、露骨言語）」vs
   `:206`「未插入只準寫很想要」、`:209`「中途態不加索求台詞」。
4. **意淫④ 錯置**：`:221-228` 兩段力度曲線講**現實**，卻長在「想象豁免」段內 → 與三態①互斥。
5. **兩個絕對值對撞**：`:227`「想象不受場面事實與三態上限約束」vs `:232`「場面事實以原文為
   最高優先」；`:230`「一見男主還沒認識就不準堆心理活動」vs `:216`「光念頭就濕」。

另有真缺陷：

6. **備援 `max_tokens=800`**（`synopsis.py:48`）：state 是「每角色 400、不設總量」→ 2 角色即
   不足，JSON 截斷後 `_ask_json` 回 `{}` → **digest 與 state 同時靜默全失**。
7. **OUTPUT 側截斷**：`analyzer._norm_state` 每值 `[:400]`、`synopsis` 同 → 違
   `llm-output-preservation`（state 是描述性欄位、無例外條目）。
8. **主/備援不同源**：`_norm_state` 有 list 分支、synopsis 無 → 模型回 list 時備援靜默丟 state。
9. **死常量**：`NOTE_CONTEXT_WINDOW` 零引用（`editor_notes_run.py:282` 仍 12000）；
   `DIGEST_SOURCE_WINDOW` 未覆蓋 `analyzer`/`understanding` 的 8000 硬寫。
10. **字形/口徑**：`synopsis.py` 新 docstring 全簡體；`分辦`→`分辨`；female 硬編碼「繁體中文」
    違 §6（應用 `$tgt_label`）；state **鍵**未純化（值有）。
11. **未述/無 二義**：同段「沒寫寫未述」＋「兩者皆無寫無」→ 模型無法判定。
12. **state 缺時間錨點**：PRD 原要求「本章結束時＋關鍵轉折點」，spec 漏寫。

## What（P0 範圍）

R1 解 5 組互斥：director「下一拍＝操作建議，不是事件預測」；GENERATE 規則 7 加**指令類例外**；
   female 反差弧限定「心理與語氣」、現實動作台詞受三態；意淫④ 移出想象豁免段成獨立條；
   加**優先序句**（想像 vs 現實場面事實、進度貼合 vs 想像）。
R2 備援 `max_tokens = DIGEST_MAX_CHARS + DIGEST_STATE_MAX_CHARS * 4`（≥2000），不再以單角色
   預算封頂。
R3 **移除 OUTPUT 截斷**：state 值不再 `[:400]`；超長以事件 `digest_state_over_cap` 觀測（不丟）。
R4 主/備援共用 `normalize_state`（dict/list/str 三形狀同結果）。
R5 未述/無 消歧（關係進度無→「無」；衣著原文沒寫→「未述」）＋補「章末＋關鍵轉折點」錨點
   ＋角色名用譯文 canonical 名（別名/原文形/描述型不得當鍵）。
R6 常數接線：`NOTE_CONTEXT_WINDOW`、`DIGEST_SOURCE_WINDOW` 覆蓋所有 8000/12000 硬寫。
R7 字形與口徑：synopsis docstring 繁體化；`分辦`→`分辨`；硬編碼「繁體中文」→`$tgt_label`；
   state 鍵也過字形純化。

## 不做（P1，另立）

- coach×director 合併（需先量測同段雙發重疊率）
- detect 判準由 registry 派生（per-preset evidence_clause）
- female 2352 字條目化（≤12 條 × ≤60 字）
- 長度上限改生成端分批

## Acceptance（可觀測）

1. 全量 `uv run pytest -q` 綠＋`ruff` 綠。
2. 確定性測試：
   - `normalize_state` 三形狀（dict/list/str）同結果、超長**不截斷**且回報 over_cap；
   - 備援 `max_tokens` ≥ 2000 且隨常數變動；
   - `NOTE_CONTEXT_WINDOW`/`DIGEST_SOURCE_WINDOW` 接線（改常數→行為跟著變，可用 monkeypatch 驗）；
   - prompt 文案不含「分辦」、female 不含硬編碼「繁體中文」（用 `$tgt_label`）；
   - 規則 7 例外含指令類字樣、director 含「操作建議」、female 含優先序句。
3. 實書（低成本）：ch12 備援 digest 一跑，JSON 完整、state 多角色不被截斷。
4. spec 同步：§28 補「P0 互斥消解與優先序、OUTPUT 不截斷、max_tokens 預算、常數接線」。

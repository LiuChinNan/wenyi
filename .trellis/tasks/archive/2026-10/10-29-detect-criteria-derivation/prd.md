# PRD: detect 判準由 registry 派生＋coach×director 重疊量測

## Why（實測證據）

1. **雙 SSOT 已漂移**：`EDITOR_NOTE_DETECT_SYSTEM` 的判準 1–5 手寫在 `prompts.py`，
   registry `action_clause` 另寫一份同一職能的描述。4-gram 交集僅 1–21%（literary 21%、
   director 6%、coach 7%、female 1%）——不是抄同一份，是各自演化。
   已實現的漂移：判準 4 長期用「具體刺激源、被觸發的性開關」（舊四段因果鏈）當門檻，
   而 female clause 早已改意識流（P1 才補救）；判準 3 與 director 判準 5 證據近重疊。
2. **改一漏一**：新增 kind（director）時必須同時改 registry 與 prompts.py 兩處；
   spec 自承「判準文字逐 kind 寫死＝prompt 面 SSOT 掛點，漏改即新 kind 永無候選」。
3. **coach×director 是否該合併未量測**：兩者輸出五元素重疊（節奏/角度/體位/手的位置/
   語言引導＋下一步），只差人稱；但無同段雙發率與內容重疊數據，不能憑感覺合併。

## What

R1 **判準由 registry 派生**：`EditorNotePreset` 新增 `evidence_clause`（該 kind 的證據門檻，
   含既有 high-entropy 錨點）；`EDITOR_NOTE_DETECT_SYSTEM` 的判準 1–5 改為單一
   `$editor_note_evidence_criteria` 注入；`detect()` 依**本次啟用 kinds** 組出
   「序號. kind（…）：<evidence_clause>」文字。未啟用的 kind 不進 prompt（省 token）。
R2 **錨點保全**：判準 4 的「淑女→痴女」「意識流素材」、規則 2 的「拿不準就不列」、
   規則 3 的「正交」全部保留（`TestPromptAnchorLock` 續鎖，掛點改為 registry）。
R3 **coach×director 重疊量測**（零 LLM）：對既有 state 的全部註記，量
   ①同段雙發率（coach 與 director 同時出現在同一 segment 的比例）
   ②內容重疊（4-gram Jaccard 中位數）
   ③輸出成報告檔，給「merge / keep / prove」三選一的建議。
R4 **不做自動合併**：合併屬產品決策，量測報告出來由主上裁。

## 不做

- 不改任何 preset 的職責內容（只把判準文字搬家）。
- 不改 detect 的 tier／規則 1–4 的通用語義（規則 2「不要硬加」、規則 3 正交保持）。
- 不重跑全書、不改既有 state。

## Acceptance（可觀測）

1. 全量 `uv run pytest -q` 綠＋ruff 綠。
2. 確定性測試：
   - `render` 後 detect prompt 含**每個啟用 kind** 的 evidence_clause 原文；
   - 未啟用 kind 的 evidence_clause 不進 prompt；
   - `TestPromptAnchorLock` 的 detect 錨點改由 registry 檢查後仍綠。
3. 量測報告 `.trellis/tasks/10-29-detect-criteria-derivation/overlap-report.md`：
   同段雙發率、Jaccard 中位數、樣本數、建議。
4. spec 同步：§28 記錄「判準由 registry 派生（單一 SSOT）」。

## 邊界與風險

- 判準文字搬家若漏字，detect 召回會變——以「渲染後含原文」測試 + 既有 detect 測試兜底。
- 判準順序改由 registry 決定（目前 1=lang、2=literary、3=coach、4=female、5=director）；
  順序本身無語義，但**編號穩定**可避免模型混淆，實作固定為 registry 插入序。

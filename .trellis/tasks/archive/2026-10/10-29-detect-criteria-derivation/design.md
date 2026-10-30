# Design: detect 判準派生

## 邊界

`agents/editor_notes.py`（`EditorNotePreset.evidence_clause`＋`detect()` 組字）、
`agents/prompts.py`（detect 模板改單一佔位）、`tests/test_editor_notes_validate.py`
（錨點鎖掛點改 registry）、量測腳本（一次性，寫報告檔）。

## 契約

```python
@dataclass(frozen=True)
class EditorNotePreset:
    key: str
    kind: str
    persona_clause: str
    action_clause: str
    evidence_clause: str   # 新增：detect 端「什麼算候選」的唯一來源
    criterion_label: str   # 新增：判準行的人類可讀標籤（如「語文教學註記」）
    marker_label: str
```

- `_evidence_text(presets)`：按 registry 插入序輸出
  `"1. lang_teaching（語文教學註記）：<evidence_clause>\n2. r18_literary…"`
- `EDITOR_NOTE_DETECT_SYSTEM`：`候選判準…：\n$editor_note_evidence_criteria\n\n規則：…`
  （規則 1–4 留在模板，通用語義不搬）。
- `detect()`：`allowed` 決定要注入哪些 preset 的 evidence_clause（未啟用不進 prompt）。

## 錨點搬遷清單（逐字搬，不改寫）

| 現位置 | 錨點 | 新位置 |
|---|---|---|
| 判準 4 | 「淑女→痴女」「意識流素材」 | `preset_R18_female_master.evidence_clause` |
| 判準 3 | 「第二人稱攻略服務」「第 5 類…正交」 | `preset_R18_coach_master.evidence_clause` |
| 判準 5 | 「下一拍怎麼打（操作建議）」 | `preset_R18_director_master.evidence_clause` |
| 判準 1/2 | 語法結構／語文裝置清單 | 對應 preset |

## 取捨

| 取捨 | 選擇 | 理由 |
|---|---|---|
| 判準放 registry 還是獨立檔 | registry | 一個 kind 的「職責＋證據」同處，改一處即可 |
| 未啟用 kind 是否注入 | 不注入 | 省 token；語義上模型不需知道未啟用的類型 |
| 規則 1–4 是否也搬 | 不搬 | 它們跨 kind 通用（index/別湊數/正交/代號），屬模板 |

## 回滾

純搬字＋一個新欄位；回滾＝revert。無持久化變更。

## 風險

- 搬家漏字 → 以「渲染後逐字含 evidence_clause」測試鎖。
- 判準編號改變 → 固定 registry 插入序，測試斷言序號與 kind 對應。

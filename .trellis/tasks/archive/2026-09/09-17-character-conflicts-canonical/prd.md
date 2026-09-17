# character conflicts 回 canonical.json

## Goal

終結 `character_conflicts`（`analysis.json`）與 `conflicts`（`canonical.json`）177/177 雙寫分叉：角色 vote 衝突只活一處（`canonical.json["conflicts"]`），`analysis.json` 刪鍵。

## Background（已實證）

- `analysis["character_conflicts"]` 唯一寫入：`understanding._finalize_bible`（`trans_novel/pipeline/understanding.py:1515-1554`）；唯一讀取：同一函數自維護（R10 remap + F1 剪枝）。CLI/翻譯/glossary/report 零讀取——純自寫自讀審計 log。
- `canonical["conflicts"]` 讀取：`canonical list` 展示（`trans_novel/cli.py:3781-3788`）；現無活躍寫入（角色路徑 R3 繞過 canonical，`trans_novel/glossary/review_loop.py:680-688`）。`state/..._All/canonical.json` 內 177 條為 R3 前遺留角色行（遷移碼 `understanding.py:1517-1521` 曾一次性導入 analysis）。
- 陳舊註解 `understanding.py:1184` 仍寫「角色 → canonical.json["conflicts"]」，與 R3 註解（`:1515`）矛盾——遷移一半的證據。
- 張力：09-16 task 把角色身份 SSOT 搬進 `analysis.json`（`migrate_canonical_characters` 已殺，見 `.trellis/spec/backend/index.md:27`）。本 task 把角色衝突搬回 `canonical.json`，等於單次 merge 交易跨兩文件（bible 進 analysis、conflicts 進 canonical），`save_analysis` + `save_canonical` 非原子。

## Requirements

- [ ] R1：merge 產出的角色 conflict 寫入 `canonical.json["conflicts"]`，不再寫 `analysis.json["character_conflicts"]`
- [ ] R2：既有書 `analysis.json` 的 `character_conflicts` 鍵刪除；與 `canonical.json` 遺留 177 條去重合併（兩邊 `==` 為 False，已分叉，不可直接覆蓋）
- [ ] R3：`canonical list` 衝突展示改讀活數據（行為不變，數據由遺留變現行）
- [ ] R4：修陳舊註解（`understanding.py:1184`）與相關 spec（`canonical-dealias.md` R3 段落）
- [ ] R5：回歸測試：digest 穩定（證據不變 → 零 LLM、兩文件逐位元不變）、conflict 去重、空衝突書兼容

## Acceptance Criteria

- [ ] 範例書重跑 merge：`analysis.json` 無 `character_conflicts` 鍵；`canonical.json["conflicts"]` 含本輪角色衝突且無重複行
- [ ] 證據不變重跑 → 零 LLM、`analysis.json` + `canonical.json` 逐位元不變
- [ ] `pytest` 全綠；`canonical list` 對有/無衝突書皆正常顯示
- [ ] spec 同步（`canonical-dealias.md` 落點描述）

## Out of Scope

- 其餘 20 個 `analysis.json` 頂鍵（凍結，見前輪審計結論）
- `style_conflicts` / `style_notes` / digest 三鍵
- 術語衝突落點（`glossary.db` open_conflicts 不動）

## Open Questions

- Q1（resolved 09-17）：範圍 (A) 全量搬 + 寫入序「先 canonical 後 analysis + 失敗重放」。詳見 `design.md` 寫入序論證。

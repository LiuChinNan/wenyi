# Byte-Identity Diff 報告（check 後更新版）

> 基準：`research/baseline/`（改碼前）vs `research/after/`（改碼後，check agent 修復後重渲染）
> 語言對：src=ja, tgt=zh_TW

## 範圍內模板（4 個分析模板）——四段骨架重寫

| 模板 | 基線字數 | 新字數 | 變更類型 |
|------|-----------|---------|----------|
| analyzer_system | 4289 | 3845 | 四段骨架重寫（ACTION 凍結逐字還原；RULES 塊含通道/性癖列舉＋6 子鍵定義＋terms source 禁展開） |
| analyzer_user | 489 | 229 | 四段骨架重寫（_RULES_FILL＋雙語短提醒；舊 bilingual 全文改 system 端） |
| analyzer_chapter_system | 4901 | 3499 | 四段骨架重寫（AC3 ≤3500 ✓；_RULES_FILL 移回 user 端＝design §4） |
| analyzer_chapter_user | 566 | 306 | sections 繁體化＋_RULES_FILL＋短提醒 |

## 範圍外模板（11 個）——僅 identity 行變更

| 模板 | 狀態 | 差異 |
|------|------|------|
| merge_character_system | CHANGED | 僅第 1 行（identity 行，Q1=A） |
| merge_character_user | IDENTICAL | 無差異 |
| canonicalize_system | CHANGED | 僅第 1 行（identity 行，Q1=A） |
| canonicalize_user | IDENTICAL | 無差異 |
| vote_merge_character_system | CHANGED | 僅第 1 行（identity 行，Q1=A） |
| vote_merge_character_user | IDENTICAL | 無差異 |
| vote_merge_term_system | CHANGED | 僅第 1 行（identity 行，Q1=A） |
| vote_merge_term_user | IDENTICAL | 無差異 |
| vote_style_system | CHANGED | 僅第 1 行（identity 行，Q1=A） |
| vote_style_user | IDENTICAL | 無差異 |
| chapter_digest_system | CHANGED | 第 1 行「守序中立陣營的守序中立陣營的」→ 單次（R1b 修復） |

## 結論

- 範圍外 5 個 system 模板：僅 identity 行變更（新 `_ANALYZER_IDENTITY` 常數替換），其餘 byte-identical ✓（AC4 ✓）
- 範圍外 5 個 user 模板：完全 byte-identical ✓
- `chapter_digest_system`：僅 :999 重複修復（一行）✓
- AC3：`analyzer_chapter_system` = 3499 ≤ 3500 ✓（守衛測試 `test_chapter_system_length_budget`）
- 同一禁令全文（【雙語填寫政策】）在單一 prompt 內 ≤1 次 ✓（system=1、user=短提醒）

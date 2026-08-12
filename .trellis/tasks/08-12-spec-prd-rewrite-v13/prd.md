# spec-prd-high-entropy-rewrite-v13（PRD）

## Goal

重寫本專案所有 task 的 SPEC / DESIGN / PRD（含 meta task 與全部 child tasks），
並檢查 `.trellis/spec/backend/` 各檔是否有版本漂移殘留——把過去幾輪被
**低熵化壓縮**的決策脈絡，以主上原始意圖為準，**擴展重寫為 high-entropy
context**，讓未來任何 AI session 讀到文件時能完整理解「為什麼這樣設計」，
而不是只看到結論式摘要而被誤導。

**主上原話（2026-08-12，本任務觸發）**：

> 「You'r previous update are useless and let other AI session always
> misleaded. you bad always.」「And make sure update diff 通過語言認知學的
> 團隊成員 review, 沒有把我在 context 對話中的意圖，太過精減，變成 low
> entropy text」「你應該改寫並擴展我的 context，變成 high entropy context.
> You always summary my context into low entropy text. you bad always.」

## Background（盤點結論，2026-08-12 實測）

| 檔案 | 現況 | 處置 |
|---|---|---|
| `08-11-prepare-nlp-loop/prd.md` | **停在 v9**（pos.json/ner.json 雙檔 + overlay 覆寫 sidecar）| **重寫升 v12**（誤導源頭，最優先）|
| `08-11-prepare-nlp-loop/design.md` | 停在 v9（機制 = v10 被否決方向）| **重寫升 v12** |
| `08-11-prepare-nlp-loop/implement.md` | 停在 v9 | **重寫升 v12** |
| `08-11-T05-nlp-lexicon/prd.md` | v9 RE-SCOPE（pos.json/ner.json 讀寫）| **重寫升 v12**（corrections.json 單檔）|
| `08-11-T06-prepare-nlp-cmd/prd.md` | v9 RE-SCOPE（overlay 重建 sidecar）| **重寫升 v12**（+BMESO dict_tags）|
| `08-11-T08-prepare-nlp-review/prd.md` | v9 RE-SCOPE（overlay 重建）| **重寫升 v12**（review-nlp 只寫 corrections）|
| `08-12-translator-nlp-consume/prd.md` | 半 v12（仍寫 pos.json/ner.json）| **同步 corrections.json 命名** |
| `08-12-translator-nlp-consume/design.md` | 半 v12（apply_pos_ner_overlay 舊簽名）| **同步 v12 簽名** |
| `08-10-T04-nlp-sentence-split/prd.md` | 正交，但 L32 引舊 meta 契約 | 小改引用 |
| `08-10-T03-glossary-llm-loop/` 四檔 | 已 v12（CURRENT）| 不需改（基準）|
| `research/pos-llm-fix-design.md` | 已 v12 + BMESO（意圖原典）| 不需改（基準）|
| `flow-diagrams.md` / `glossary-guidelines.md` / `index.md` | 已 v12 | 不需改（基準）|
| `directory-structure.md` 等其餘 spec | 待檢查 v9/v10 殘留 | 檢查 + 補 |
| T07 / honorific 系列 / r18-seed / bootstrap | 正交或已正確 | 不動 |

## Requirements

1. **重寫範圍**：meta 三檔（prd/design/implement）升 v12 + T05/T06/T08 prd
   升 v12 + T09 prd/design 同步 + T04 小改 + 其餘 spec 檢查。
2. **high-entropy 標準**（每份重寫文件必須包含，見 design.md §2）：
   主上原話引用、決策軌跡（選了什麼/否決什麼/為什麼）、對抗性論證
   （Oracle finding + 裁定）、代價與風險、v12 三硬改 + BMESO 契約、
   舊版標 DEPRECATED 附 appendix 不刪。
3. **語言認知學 review**（design.md §3 準則）：重寫後 diff 必須通過
   意圖保留度檢查——禁止把主上意圖壓成 low-entropy 骨架。
4. **不違背**：v12 三硬改（sidecar 只讀 raw / corrections.json 單檔 /
   overlay 消費端純函數）、BMESO + N-gram dict_tags、C1-C6 約束、
   AGENTS.md 硬門檻（禁止自行 commit）。

## Acceptance Criteria

- [ ] meta 三檔 + T05/T06/T08/T09/T04 全部 v12 對齊（無 pos.json/ner.json
      雙檔、無 overlay 覆寫 sidecar 殘留）
- [ ] 每份重寫文件含主上原話引用 + 決策軌跡 + Oracle 對抗性論證
      （非僅結論表）
- [ ] 舊版本全文保留於 Appendix（DEPRECATED 標記 + Deprecated by v12）
- [ ] 語言認知學 review 通過：隨機抽 3 份重寫檔，意圖保留度 ≥ 閾值
      （design.md §3 評分表）
- [ ] directory-structure.md 等其餘 spec 無 v9/v10 殘留契約
- [ ] 不 commit（等主上確認，AGENTS.md 硬門檻）

## Notes

- 本任務是**文件重寫**，非 code 實作——驗證方式是 grep 殘留關鍵詞 +
  語言認知學 review，非 pytest。
- 已 v12 的基準檔（T03 四檔、意圖原典、flow-diagrams、glossary-guidelines）
  是重寫的契約來源，**不得改動**。
- 主上已授權本任務（2026-08-12 指令），無需再問 task-creation consent。

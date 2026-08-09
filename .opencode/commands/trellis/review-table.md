# Review Database Table Structure

深度審查資料庫表結構，包括欄位語義、型別、命名一致性、重複欄位檢測。

## 適用範圍

- 新表設計審查
- 現有表結構重整
- V1.91 → V2.1 遷移對齊
- 多來源資料整合（Twitter/Facebook/BBS 等）

## 使用方式

```
/trellis:review-table <table_name>
```

**範例**：
```
/trellis:review-table media
/trellis:review-table users
/trellis:review-table bookmark
```

---

## 審查流程

### 第 1 階段：資料來源探索

**目標**：理解實際資料結構

**執行步驟**：

1. **探索實際資料來源**
   ```bash
   # 找到相關參考檔案
   find db/reference -name "*.sql" -o -name "*.json" | head -20
   ```

2. **啟動 Explorer 子任務**
   - 讀取實際資料來源（JSON sample、MySQL schema、PostgreSQL schema）
   - 識別欄位映射關係
   - 發現潛在問題（型別溢位、命名混淆、缺失欄位）

3. **記錄發現至 ADR**
   - 新增 "Discovery Log" 章節
   - 列出所有欄位語義混淆點
   - 標記關鍵風險（如 bigint 溢位）

---

### 第 2 階段：逐組欄位審查

**核心原則**：**一次只問一個關鍵問題**，逐組審查

**審查順序**：

#### 組 1：核心 ID 欄位
- 識別所有 ID 相關欄位
- 檢查型別（bigint vs numeric vs varchar）
- 檢查語義（來源 ID vs 內部 ID vs 備援 ID）
- 檢查重複（是否有多個 ID 欄位語義不明）

**關鍵問題範例**：
```
❓ 關鍵問題 #1: 核心 ID 策略
- 選項 A: 單一 ID（簡單）
- 選項 B: 雙 ID（來源 + 內部）
- 選項 C: 混合 ID（數值 + 字串）
```

#### 組 2：內容欄位
- 檢查內容儲存（主要內容、原始 payload、翻譯）
- 檢查語言標記（raw vs detected vs normalized）
- 檢查 URL 設計（完整 URL vs 分離 domain/path）
- 檢查是否需保留原始資料（compliance 需求）

#### 組 3：AI 處理欄位
- 檢查 AI 狀態標記（translate/summary/commentary status）
- 檢查 AI 結果儲存（translated_text、summary_text 等）
- 檢查分類欄位（category_major/minor、hashtags）
- 檢查排程機制（run_after/attempts/last_error 是否需保留）

#### 組 4：狀態標記欄位
- 檢查狀態標記（read/deled/muted/kept/published）
- 檢查刪除機制（軟刪除、deleted_at、deleted_reason）
- 檢查策展機制（is_curated vs is_kept）
- 檢查狀態型別（boolean vs smallint）

#### 組 5：時間戳欄位
- 檢查建立/更新時間（created_at/updated_at）
- 檢查業務時間（published_at、deleted_at）
- 檢查時區處理（timestamptz vs timestamp）

---

### 第 3 階段：腦力激盪設計決策

**核心原則**：每次只問一個關鍵問題，等待主上回答

**關鍵問題範本**：

#### 問題 A: ID 型別策略
```
背景：
- 來源 ID 型別（Twitter 19 位數字、Facebook 20 位數字、YouTube 字串）
- 當前型別（bigint、numeric、varchar）
- 溢位風險評估

選項：
A. bigint（效能最佳，但有溢位風險）
B. numeric(20,0)（平衡方案）
C. varchar(32)（最安全，效能較差）
D. 混合策略（id_numeric + id_string + id_type）
```

#### 問題 B: 欄位保留策略
```
背景：
- V1.91 特有欄位（V2.1 未定義）
- 欄位用途與價值
- 未來遷移成本

選項：
A. 全部保留（功能完整，遷移成本高）
B. 全部移除（乾淨簡單，可能失去功能）
C. 選擇性保留（平衡方案）
```

#### 問題 C: 命名一致性
```
背景：
- 當前命名（major_category、is_read）
- V2.1 命名（category_major、read）
- CEFR B2+ 通用性

選項：
A. 對齊 V2.1 命名
B. 維持現行命名
C. 自訂命名規則
```

---

### 第 4 階段：記錄決策至 ADR

**每項決策必須包含**：

```markdown
## Decision N: <決策標題>

### Context
[背景說明]

### Choice
[選擇的方案]

### Rationale
[選擇理由]

### Consequences
**Positive:**
- [優點]

**Negative:**
- [缺點]

**Risks:**
- [風險]

### Field Mapping (如適用)
| 舊欄位 | 新欄位 | 型別 | 說明 |
|--------|--------|------|------|

### Migration
[遷移策略]

---

**Updated**: YYYY-MM-DD  
**Author**: LiuChinNan  
**Status**: Accepted
```

---

### 第 5 階段：更新所有文件

**更新清單**：

1. **ADR 文件**
   - 新增 Discovery Log
   - 新增所有決策（Decision N）
   - 更新 Final Table Structure
   - 標記 "FINAL - DO NOT MODIFY"

2. **V2.1-plan.md**
   - 更新表結構定義
   - 更新欄位映射表
   - 更新 Impact Assessment

3. **PRD 文件**
   - 更新表結構規格
   - 列出 REMOVED Fields
   - 更新驗收標準

4. **SQL 檔案**
   - `db/upgrades/schema_v1.91/init/<table>_ABS.sql`
   - 所有相關表的 ID 型別更新
   - 約束與索引更新

---

## 輸出格式

### 階段性輸出

**每完成一組欄位審查**：
```markdown
## 📋 <表名> 欄位審查 - 第 N 組：<組別名稱>

### ✅ 已確認的欄位
| 欄位 | 型別 | 用途 | 狀態 |

### 🔴 需確認的欄位
| 欄位 | 型別 | 用途 | 建議 |

### ❓ 關鍵問題 #N: <問題標題>
[問題描述與選項]

請主上指示...
```

### 最終輸出

**完成所有審查後**：
```markdown
## 🎯 <表名> 最終欄位清單

### 核心 ID 欄位
[清單]

### 內容欄位
[清單]

### AI 處理欄位
[清單]

### 狀態標記欄位
[清單]

### 時間戳欄位
[清單]

### ❌ 已移除欄位（N 個）
[清單]

---

## 文件更新狀態

| 文件 | 狀態 |
|------|------|
| ADR | ✅ |
| V2.1-plan | ✅ |
| PRD | ✅ |
| SQL | ✅ |

請主上確認是否開始更新 SQL...
```

---

## 檢查清單

### 審查前
- [ ] 已識別實際資料來源
- [ ] 已讀取現有 schema 定義
- [ ] 已了解 V2.1 規格要求
- [ ] 已準備 ADR 文件位置

### 審查中
- [ ] 逐組審查欄位（ID、內容、AI、狀態、時間）
- [ ] 每次只問一個關鍵問題
- [ ] 記錄所有發現至 ADR
- [ ] 記錄所有決策至 ADR

### 審查後
- [ ] 更新 ADR（Discovery + Decisions）
- [ ] 更新 V2.1-plan.md
- [ ] 更新 PRD
- [ ] 更新 SQL（如需）
- [ ] 標記 "FINAL - DO NOT MODIFY"

---

## 注意事項

### ⚠️ 重要原則

1. **不急著寫 SQL**：先完成所有欄位確認
2. **一次只問一個問題**：避免資訊過載
3. **記錄所有發現**：即使最終不採用
4. **標記 FINAL 決策**：避免重複討論
5. **跨表一致性**：ID 型別、命名規則需一致

### 🚫 禁止行為

- ❌ 未經審查直接修改 SQL
- ❌ 一次提出多個問題
- ❌ 跳過 ADR 記錄
- ❌ 忽略實際資料來源
- ❌ 重複詢問已決策事項

---

## 參考案例

**Post 表審查案例**：
- 發現 3 個 ID 欄位語義混淆
- 發現 4 個使用者 ID 語義不明
- 識別 bigint 溢位風險（21.7% 使用率）
- 決策：混合 ID 策略（id_numeric + id_string + id_type）
- 決策：移除 11 個 V1.91 特有欄位
- 決策：AI auto-delete 機制（deleted_at 為未來時間）

**結果**：
- 9 項 ADR 決策
- 1365 行文件更新
- 最終結構確認（2026-03-26）

# Design：glossary 約束分級第一刀

## Boundary 與資料流

```
寫入期: type 白名單歸一化（store.py normalize，既有不動）
讀取/注入期: binding_of(term_type)  ← 新增，store.py（與 TERM_TYPE_PRIMARY_ORDER 同址，SSOT）
              └─> prompts.render_glossary() 兩段渲染 ← 唯一渲染改動
                    └─> 7 消費端呼叫點簽名不變（translator/polisher/reviewer/
                        consistency×2/review_fixer/extractor/assemble）
規則面:  TARGET_ZH_TW_RULE（常量改寫，注入 9 模板的機制不動）
         GLOSSARY_EXTRACTOR_SYSTEM note 規格（Template 內文字改寫）
```

## 契約 1：type→binding 映射（SSOT 在 store.py）

```python
TERM_TYPE_RIGID_SET = frozenset({
    "PERSON", "GPE", "ORG", "LOCATION", "FAC", "LOC",
    "WORK_OF_ART", "EVENT", "NORP", "SETTING",
})
def binding_of(term_type: str) -> str:  # "rigid" | "anchor"
    return "rigid" if term_type in TERM_TYPE_RIGID_SET else "anchor"
```

判據與證據（為何這樣劃）：
- `SETTING` 入 rigid：設定名（全裸生活）所指即世界觀本體，漂移=世界觀漂移。
- `PRODUCT`/`ITEM` 入 anchor：主庫 PRODUCT 48 條多為通名混入（實例 `短裙|PRODUCT|…全書須一致`）；真專名產品由別名鏈/PERSON 條兜底。
- `TITLE`（稱謂/頭銜）入 anchor：`prompts.py:448` arbiter 已准許敬稱/稱謂表面措辭隨場景。
- legacy 四型（称谓/敬称/口癖/固定表達）與歸一化後的 `TERM`、`FOREIGN_LANG`、`IDIOM`、`CONCEPT`、`ACTION`、`STATE`、`BODY_PART` → anchor。
- safe default：白名單外值已在寫入期歸 `TERM`；`from_row` 容忍路徑即使漏網也落 anchor（宽松方向不會把描述詞誤鎖成硬約束）。
- **禁止**在 prompts.py 或其他模組出現第二份 type 清單（glossary-guidelines 1.8.4.1 契約延伸）。

## 契約 2：render_glossary 兩段渲染

- 函數簽名不變（`terms, *, note_max_len=None) -> str`）。
- 逐 source 去重邏輯保留；行格式逐字不變（`- source → target(type；…)`）。
- 分段：先 rigid 後 anchor；段標（常量置於 prompts.py）：
  - `【專名・譯法與所指必須一致】`
  - `【描述性・target 為語義錨點，可依場景語境化，勿逐字照搬】`
- 只有單類時不輸出另一段標題；空集仍回 `（暂无）`；`note_max_len` 截斷僅作用於 note 欄（INPUT 側截斷屬 llm-output-preservation 許可例外，不得擴大語義）。
- Token 成本：兩段共存時 +2 行標題（≈60 字元），可接受。

## 契約 3：TARGET_ZH_TW_RULE 第 2 句改寫

- 原：`專名與 glossary target 是語義/所指錨點；同一人物、術語全書一致，不得漂移。`
- 新：`專名（人名/地名/組織/設施/設定名）及其 glossary target 是指所錨點，全書一致、不得漂移；描述性詞條（姿態、動作、狀態、擬聲擬態等）依各任務clause的語義錨點規則處理，可隨場景語境化。`
- 遵守 prompts-conventions §2：常量內不得含 `$` 佔位（本常量本就無佔位；改寫繼續避免）。
- 僅動第 2 句；第 1、3 句逐字不動（最小修改）。

## 契約 4：extractor note 規格（GLOSSARY_EXTRACTOR_SYSTEM 內 note 欄說明）

- 刪「，或統一理由」（`:1190` 末段「可附歸屬、說話人、语气、使用场景或统一理由」→「可附歸屬、說話人、语气、使用场景」）。
- 追加硬規則一句：`note 內禁止填寫「全書/必須/統一/一致」式譯法約束句——約束等級由系統按詞條類型注入，note 只寫該詞條本身的語義資訊。`
- foreign-lang 的 `原語:` note 硬閘（`store.py:769`）不動。

## 兼容與回滾

- 渲染輸出 bytes 改變 = 本任務預期行為變更；受影响既有断言（test_glossary/test_glossary_agents/test_newfeatures/test_consistency_budget）同批改寫，屬「行為變更」而非順手改測試。
- consistency QA（`consistency.py:239` 全表注入）與 extractor 回注入（`note_max_len=24`）自然獲得段標信號，無需額外接線；QA 豁免邏輯留第二批。
- 回滾點：單 commit revert（store.py + prompts.py + tests 一組）；無 DB 遷移故無資料回滾問題。

## 取捨記録

- 不加 `binding` DB 欄：派生即可，避免遷移與雙源（type 與 binding 可能漂移）。若日後需人工覆寫單條 binding，再評估加欄（第二批議題）。
- 不在 prompt 散文裡繼續加第六份分類複製：分級語義集中到段標 + 契約 3/4 三處，收斂 P1 漂移面。

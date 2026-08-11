# glossary data-cleaning loop：人工 refine → dump 全域資產 → 傳 HanLP dict

> 主上 2026-08-10 指示：NLP 不可信 → 人工 refine glossary terms → dump 成全域資產、
> 可傳進 HanLP dict。本任務 = 「資料清理循環」：人清一次資料，成果回饋工具，
> 工具下次產出更乾淨的資料，人再清，直到收斂。
> 父任務：`08-11-prepare-nlp-loop`（meta；2026-08-11 由 honorific-keepstyle-fix 改掛，
> 因 dump 資產是 prepare-nlp 命令家族 dict 組裝的 global 層輸入——見 meta design.md §5）。
> **ownership 邊界（Oracle review 2026-08-11 釐清）**：本 task 只 owner **dump 資產**
> （`assets/glossary/{lang}.json`）與 **C 通道 spike 證據**（實測可行，見下）；
> runner `dictionary` 參數注入、`_PIPE_CACHE` cache identity、命令層 dict 組裝、
> 端到端重建驗收全部屬 **T06（prepare-nlp-cmd）**。雙方不重複改 runner。

## Goal

建立 glossary 的資料清理閉環：

```
prepare --nlp（無字典，雜訊多）
  → NLP 聚合候選（名詞/實體）
  → 人工 refine（既有 glossary refine，逐詞確認 source/target/aliases）
  → glossary.db
  → dump 全域資產（跨書共用，assets/glossary/{lang}.json）
  → 重跑 prepare --nlp（hanlp.load(dictionary=資產)）
  → 斷詞更準、候選更乾淨 → 再 refine → 收斂
```

核心：**人工是審核者**（data cleaning 的人），glossary.db 是清理成果（SSOT），
dump 資產是成果的機器可讀出口，HanLP dict 注入讓成果反哺斷詞。

## Background（證據）

- **斷詞不穩定（實測）**：`tests/test_nlp_real.py` 證實 HanLP 真實模型對 R-18 詞拆散
  （肉棒→肉+棒、クリトリス→ク/リト/リ/ス），單字 token 被聚合過濾 → 漏詞。
- **C 通道可行（spike 實測 2026-08-10）**：
  - `hanlp.load('CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH', dictionary={'肉棒': None})`
    → `'她摸着他的肉棒'` tok 直接出 `['她','摸','着','他','的','肉棒']` ✓
  - ja 模型同法 `dictionary={'クリトリス':'N'}` → 直接命中 ✓
  - **value 可為 None**（不需 POS 標籤）→ dump 資產格式極簡：`{source: null}`。
- **人工 refine 機制已有**：`glossary refine --book <書> --source <詞>`（cli.py:794 `glossary_refine`），
  Refiner 深度研究（refiner.py:46 `research`）+ upsert conflict 保護（store.py:380-437 `upsert_term`；入庫前收斂入口 `validate_term_claim` store.py:321-378）；`glossary resolve` 裁定衝突（resolver.py:12）。
  本任務**不新建 LLM 審核 agent**——審核者是人工，refine 是既有工具。
- **NLP 聚合已有**：`RunStore.load_nlp_chapter` / nlp JSON 結構（runstore），
  跨章聚合出候選清單供人工挑詞 refine。
- **runner 現況**：`hanlp.load(_MODELS[lang])` 無 dictionary 參數（runner.py:89，`_PIPE_CACHE` lazy 單例 :66-79；模型表 runner.py:20-22）——注入點需新增 dictionary 參數 + cache key 含 dictionary 身份（防污染，meta design.md §6.3）。

## Requirements

1. **dump 全域資產**：新命令 `glossary dump`（或 `export`）把 glossary.db 的
   source+aliases 匯出為跨書共用的全域資產檔（`assets/glossary/{lang}.json`，
   `{"source": null, ...}` 格式，spike 驗證可直接傳 HanLP dictionary）。
2. **C 通道 spike 證據（本 task）＋ 注入落地（T06）**：本 task 提供實測證明
   `hanlp.load(_MODELS[lang], dictionary=資產)` 直接命中（見 Background spike）；
   **runner `dictionary` 參數實作、`_PIPE_CACHE` key 含 dict 身份、命令層 dict
   組裝與端到端重建均屬 T06（prepare-nlp-cmd）**，不在本 task 實作。
3. **閉環可重跑**：資產更新後重跑 `prepare-nlp` 即生效（斷詞更準；T06 命令層）；
   人工 refine → dump → 重跑，形成 data cleaning loop。收斂 = 新候選增量低於閾值（人工判斷）。
4. **候選產出**：NLP 聚合結果即可作為「候選清單」供人工 refine（不新增命令；
   若需友善輸出，dump 可附帶聚合 top-N 清單）。
5. **不違背既有契約**：glossary.db 仍是 SSOT（dump 是唯讀匯出，不寫回）；
   aliases 只服務比對（dump 時 aliases 併入資產，不進 PK）；seed+regex 固定值不受影響。

## 技術決策

- **D1（通道）**：C 通道為核心——HanLP `dictionary` 參數直接注入（spike 證實有效）。
  不再需要 A 合併層（post-merge）作為主機制；僅當某模型不支援 dictionary 時才考慮
  post-merge fallback（本任務不做，留 follow-up）。
- **D2（資產格式）**：`assets/glossary/{lang}.json` = `{"source": null, "alias": null, ...}`
  （value 恆 null，POS 由模型自判；spike 驗證 null 可行）。
- **D3（觸發點）**：`glossary dump --book <書> [--lang zh|ja]`（預設匯出該書語言）；
  可選 `--include-aliases`（預設開）。資產檔按語言合併（多書同語言 → 併入同一資產檔）。
- **D4（人工 refine 流程）**：沿用既有 `glossary refine` / `glossary resolve`；
  本任務只補 dump + 注入，不碰 refine 既有行為。

## Acceptance Criteria

- [ ] `glossary dump` 對真實書（那些年 zh / 美人課長 ja）匯出 `assets/glossary/zh.json` / `ja.json`，
      格式 `{"肉棒": null, ...}`，含 source+aliases。
- [ ] **C 通道 spike 證據（本 task）**：dump 資產格式可直接傳 `hanlp.load(dictionary=...)`（單元層面驗證格式契約；端到端注入生效的實作與驗收屬 T06）
- [ ] 無資產檔時退化：不傳 dictionary，現有 6 測試不破。
- [ ] 多書同語言合併：兩本 zh 書 dump → 同一 zh.json，詞併集無重複。
- [ ] dump 不寫回 glossary.db（唯讀匯出）；conflict 條目不進資產（僅 status 正常者）。
- [ ] 全測試套件無回歸（479+ 現有測試全綠）。

## Out of Scope

- LLM 批量審核 agent（主上否決：審核者是人工）。
- A 合併層（post-merge）主機制（C 已證實有效；僅留 follow-up 註記）。
- HanLP 模型訓練/微調、NER 增強。
- glossary refine 深度研究改造（既有 Refiner 不動）。
- seed+regex 固定詞表擴充（r18-seed-glossary 任務）。

## Notes

- 依賴既有：glossary.db 結構（store.py）、nlp JSON（runstore）、refine CLI（cli.py:794）、C 通道注入實作（T06）。
- 無新增 DB schema、無 migrate。

## 高熵上下文（chat history 提取，2026-08-10）

> 來源：本任務規劃期對話（主上 NLP 決策討論 + spike 實測）。這些是任務存在的「為什麼」與
> 決策軌跡證據，防止 chat 壓縮後丟失。與 seed-glossary prd 的高熵段同慣例。

- **起點（主上）**：「I don't trust NLP is perfect, so do local LLM to detect glossary」——
  最初方向是 LLM 偵測 glossary。
- **第一次設計偏航（我的錯）**：我設計了「LLM 批量審核 agent（reviewer.py）+ 自動閉環」，
  主上否決：「No, it's loop steps: 1. manually refine glossary terms 2. dump glossary terms
  as global asset and can pass into HanLP dict」。
- **定調（主上）**：「FUCK YOU! it is like data science data cleaning loop!」——這是**資料清理
  循環**：**人工是審核者**，glossary.db 是清理成果（SSOT），dump 資產是機器可讀出口，
  HanLP dict 注入讓成果反哺斷詞。不是 LLM 自動閉環。
- **「Use A into C」決策**：A（glossary 字典資產）以 C 通道（HanLP `dictionary` 參數）注入；
  不用 A 合併層（post-merge）作主機制。
- **C 通道 spike 實測（本任務規劃期）**：
  - `hanlp.load('CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_SMALL_ZH', dictionary={'肉棒': None})`
    → `'她摸着他的肉棒'` tok 直接出 `['她','摸','着','他','的','肉棒']` ✓
  - ja：`dictionary={'クリトリス':'N'}` → 直接命中 ✓
  - **value 可為 None**（不需 POS 標籤）→ 資產格式極簡。
  - 對照：無字典時該模型把 肉棒 拆成 肉+棒（tests/test_nlp_real.py 已鎖定）。
- **砍掉 reviewer.py 的理由**：審核者是人工；既有 `glossary refine`（cli.py:794）已提供
  逐詞深度研究 + upsert conflict 保護（store.py:380-437）。LLM 批量審核是多餘抽象（YAGNI），且與「人工審核」
  定調衝突。
- **收斂判定**：人工判斷「新候選增量低於閾值」即停，**不自動化**（主上未要求自動收斂）。
- **follow-up 註記**：若未來某 HanLP 模型不支援 dictionary 參數 → post-merge（A 合併層）
  作 fallback；本任務不做。
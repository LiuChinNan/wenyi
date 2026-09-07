# design：term-target picker/validator（09-07-term-target-picker）

## 邊界（動什麼、不動什麼）

動：

- 新查詢腳本 `trans_novel/glossary/lookup_names_ja.py`、`lookup_names_en.py`——web 搜命名站/字典並抽取候選（讀音→漢字+珍稀度/正字標籤），結果寫書級 cache（`state/<slug>/name_lookup_cache.json`，JSON 原子寫，沿持久化契約）；cache 命中後離線可重跑。
- `trans_novel/agents/prompts.py` —— analyzer/extractor/translator 模板加選名規則段（意義永遠優先於讀音；zh-TW 命名慣例），+ 查詢結果注入位（沿 `nlp_annotations` 注入模式：有結果注入、無結果 prompt 行為不變）。
- `trans_novel/glossary/` —— picker/validator 純函數（`picker.py`，零 LLM；查詢走腳本，不在函數內聯網）+ analyzer prompt 專有名詞必報（R0）。
- translator 注入側 —— PERSON 類 target 調 validator，只記 FLAG 事件，不擋寫入（B 式照寫）。

不動（`.opencode` skill 已死，主上否決——要的是 repo 命令 prompt，不是 skill）：

- `prompts.py` 永不聯網：禁 fetch、禁 import lookup 腳本、禁任何 I/O；只做純渲染。聯網只活在 Python 調用處（兩階段第 1 階段）。

- `validate_term_input` 現有契約（長度/控制字符/pair 規則，`store.py:655-671`）不放寬；picker 输出仍須過此閘。
- `recurring_terms(min_occurrences=2)`（`store.py:501-520`）留在**注入側**；R0 只動抽取側。
- `canonical.json` manual 永遠贏、`vote_merge` 時序（`canonical-dealias.md`）不動；人工覆寫走現有通道。
- `_is_structural_reject`（整句/超長丟棄，`extractor.py:174`）、`is_speech_marker` stoplist（`extractor.py:178`）不動——R0 豁免的是「次數/虛構」維度，不是形狀維度。

## 資料流（查詢在 prompt 前/內，cache 保可重跑）

```
R0 抽取全留 → 未定稿專有名詞清單
  ▼ Python 兩階段（REJECT 口徑，寫死）：第 1 階段 Python 跑 lookup_names_{ja,en}.py 查 web
     （命名站/字典）→ 三態 hit|miss|unavailable；第 2 階段純渲染 prompt，模板內永不聯網、永不調查詢。
     hit/miss 寫書級 cache（state/<slug>/name_lookup_cache.json，持 RunStore.lock 的 owner 寫，write_json_atomic）→ 渲染時注入；
     unavailable 不進 cache，只記 metadata-only 事件（host+狀態+reason code，禁 term/reading/URL/頁面內容）→ 走組合生成
     虛構名（機構/招式/外來武器，查無）→ 組合生成：語素拆分＋字根語義拼裝＋音譯規則
  ▼ 管線運行（B 式自動定稿，平時不叫人）：
     pick（查詢結果 > 組合規則 > LLM 候選，意義永遠優先讀音，遵 zh-TW 慣例）
     → 掛點：extractor 字面證據 gate 之後、validate_term_claim 之前（extractor.py:180-185, 341-351，source anchor 照守，picker 可取代舊譯 target）
     → validate_term_claim（不動）→ 入庫
  ▼ validator.check(decision, target)（純函數，不上網）：decision 帶 per-book cache 證據（候選+語義標籤+讀音+出處+裁決理由）；無證據只 FLAG unverifiable_meaning，不判語義錯配；FLAG 只記事件
  ▼ translator 注入前 PERSON 再 check 一次
逃生艙：canonical manual / 一行 replacements → 冪等 repair（沿 glossary-audit 迴路，不手寫 SQL）
```

## 關鍵契約

- picker 是純函數：`(source, reading, type, lookup_hits, lang) → (target, reason_code)`，零 LLM、自身零聯網（聯網只在 lookup 腳本）、可單測。選名鐵則寫進 prompt：**意義永遠優先於讀音**，遵 zh-TW 命名慣例。
- validator 是純函數：`check(decision, target)`，`decision` 帶 per-book cache 證據（候選+語義標籤+讀音+出處 URL+裁決理由），不上網；FLAG 封閉集合：`reading_mismatch`（文惠↔あやめ）、`rare_invented`（綾目）、`script_mixed`（简繁/假名殘留）、`honorific_mismatch`（さん→老師）、`unverifiable_meaning`（無語義證據時唯一可判的意義類 FLAG，不可裸判語義錯配）。
- lookup cache 是資料不是程式：per-book（`state/<slug>/name_lookup_cache.json`，含出處 URL）；寫入者必須是持 `RunStore.lock()` 的 owner（`nlp/ledger.py:30-33` caller-owns-lock），落盤經 `write_json_atomic`（`pipeline/runstore.py:822`），lookup script 永不自行讀改寫；組合生成規則（語素拆分/字根拼裝/音譯）是程式，跨書共用。
- 靜態全域表已死（2026-09-07 主上否決）：虛構名無字典可查，表永遠補不完；`.opencode` skill 封裝已死（同日否決）：要 repo 命令 prompt。
- B 式定稿 + 簡易覆寫：picker 定稿自動生效；人工一行 replacements（`{source, old_target, new_target}`）即覆寫，下次 picker 對該 source 直接讓路（manual 贏）。

## 取捨

- R0 vs tokens（`09-06-reduce-glossary-tokens`）：分層解——抽取全留、注入照裁。但機制糾正：`recurring_terms(min=2)` 只裁 extractor 的既有表 prompt（`extractor.py:313-321`），translator 側是 `terms_in` 章內命中裁剪（`translation.py:615`）；兩處都不動，降本不斷言，由驗收量測（每章注入條數/token）證明。
- B 權威 vs 錯鎖：接受「一致地錯」風險（非出版社，自用 fine-tune），用兩道安全網兜底——validator FLAG 事件可審 + 一行覆寫即修。不做「自動定稿還要人工逐條確認」的半吊子（那等於 A）。
- 查詢+cache vs LLM 選字：lookup 腳本結果確定、可審（帶出處 URL）、cache 後零成本；LLM 只當候選生產者。reverse 順序（LLM 定稿+規則校驗）會把不可復現的選擇寫進 SSOT，拒絕。

## 相容與回滾

- `glossary pick-names` 命令邊界：`pick-names <epub> [--apply]`（唯一 option；book 走 `_runstore_for` 源檔路徑契約）。dry-run 輸出每條 `{source, old_target, picked_target, reason, action: keep|conflict|manual-wins}`；`--apply` 逐條經 `validate_term_claim(writer="manual"抑或既有 provenance 保留)` 收斂——**ok 條目 target 分歧記 conflict 不覆寫**，manual 條目跳過；沿冪等 repair 語義（重跑零寫入），禁直接 sqlite UPDATE。

- 舊書：已入庫的漂移 target（綾目/文惠/綾芽/亚夜…）不自動重寫；validator 先 FLAG，人工一批 replacements 修一批。`09-06-speaker-null-fix` Q2 的 version-invalidation 議題不順手解。
- 樣本先行：ch2:176 + ch12:404（羽根田あやめ唯二源文段）+ 好壞對照（`good_v13` 文惠 vs current 綾目）。
- 回滾：replacements 反向一筆即還原；picker 表刪條目即退回 LLM 候選行為。`ruff + pytest -k glossary` 綠線。

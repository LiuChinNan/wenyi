# implement：term-target picker/validator

## 有序清單

1. 聯網查詢腳本 `trans_novel/glossary/lookup_names_ja.py` + `lookup_names_en.py`（web 搜命名站/字典並抽取候選，三態 hit|miss|unavailable；hit/miss 寫書級 cache `state/<slug>/name_lookup_cache.json`，unavailable 不進 cache；失敗回傳可判別值不阻斷主流程，`except Exception` 須 `# noqa: BLE001` 加理由）。抓取規格：`quote(reading)` 編碼、timeout、每書每 reading 每 host 至多一次 miss 請求、User-Agent、parser 版本號+fallback、negative-cache TTL。硬編碼 URL 模板（已實測）：
   - `https://pon-navi.net/nazuke/name/reading/f/{reading}` 女（あやめ 113 件 ✓ 實測） / `.../reading/m/{reading}` 男（あやめ 8 件 ✓ 實測；男女件數比可作性別信號）
   - 以下 search-evidence，implement 時驗：`https://baby-calendar.jp/nazuke/result?gender={1|2}&kana={reading}&mode=kana`（gender 映射未驗）、`https://namegen.jp/yomi2kanji?yomi={reading}`（珍稀度）、`https://name.jitenon.jp/yomi/{reading}/match/`、`https://namehintbox.com/yomitokanji.php?yomi={reading}`
   羽根田あやめ首跑：cache 已定 菖蒲（pon-navi/baby-calendar/namegen 實證）。
2. `trans_novel/glossary/picker.py` 純函數：`pick(source, reading, type, lookup_hits, lang)`（查詢結果 > 組合規則 > LLM 候選）、`check(source, target, lang)`（FLAG 封閉集合 + 意義錯配）。零 LLM、自身零聯網。
3. 抽取側 R0：analyzer prompt（PERSON/ORG/招式名必報，刪次數門檻文案）+ extractor prompt 同步；`_is_structural_reject`/`is_speech_marker` 不動。先 `grep` 確認 prompt 內次數門檻字樣位置再改。
4. 寫入側掛點：extractor 字面證據 gate 之後、`validate_term_claim` 之前（`extractor.py:180-185, 341-351`）調 `pick` 定稿 → 照常走 `validate_term_claim`；`check` FLAG 經 `RunStore.log_event` 記事件（禁 `log_llm_io`，禁寫 term/reading/URL/頁面內容，只寫 host+狀態+reason code）。cache 寫入由持 `RunStore.lock()` 的 owner 執行（`nlp/ledger.py:30-33`），經 `write_json_atomic`（`pipeline/runstore.py:822`）。模組命名 snake_case + `__future__`/`__all__` + 中文 docstring。
5. translator 注入前：PERSON target 跑 `check`（只 FLAG 不擋）。
6. prompt 接線（兩階段，寫死）：Python 調用處先跑 lookup（第 1 階段）再渲染 `trans_novel/agents/prompts.py`（第 2 階段純渲染）；模板加選名規則段（意義>讀音、zh-TW 慣例）+ 查詢結果注入位（沿 `nlp_annotations` 模式：有命中注入、無命中行為不變）；`prompts.py` 禁 fetch/禁 import lookup/禁 I/O。escape hatch 仍走 canonical manual / replacements 冪等 repair（禁直接 sqlite UPDATE）。
7. 樣本驗收：`羽根田あやめ→羽根田菖蒲`、`あやめさん→菖蒲小姐`；舊值（綾目/文惠/綾芽/亚夜/亞乃美/綾目老師）全 FLAG。
8. 單測：`tests/test_term_picker.py`（pick 確定性 + check 五類 FLAG + 查詢無命中回退組合生成/LLM 候選）；prompt 模板本身不寫專門單測。
9. `glossary pick-names` 命令（默認 dry-run，唯一 option `--apply`；book 走 `_runstore_for`）：dry-run 報告 + `--apply` 收斂（ok 分歧記 conflict、manual 跳過、冪等）；CliRunner 冒煙測試（dry-run 零寫入、`--apply` 樣本收斂）。

## 驗證命令

```bash
uv run ruff check trans_novel/glossary/picker.py
uv run pytest tests/test_term_picker.py -q
uv run pytest -k glossary -q
```

## 風險文件與回滾點

- `trans_novel/glossary/extractor.py:148-159` prompt 渲染區（R0 文案改，行為變更點）。
- `trans_novel/agents/analyzer.py:49` `_TERM_FIELDS` 附近（claim 規則文案）。
- `trans_novel/glossary/store.py` 只讀引用（`recurring_terms`/`validate_term_claim`），**不改**。
- 回滾：replacements 反向一筆；picker 表刪條目即退回現行行為。

## 複查門

- `task.py start` 前：主上 review prd/design/implement 三件。
- implement 完：`trellis-check`（規格符合 + ruff + pytest + 跨層：glossary.db 寫入路徑與 translator 注入一致）。

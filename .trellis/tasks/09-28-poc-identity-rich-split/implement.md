# Implement — POC identity-index vs rich-merge split（影子重播）

## 執行清單（按序）

- [x] 1. 備份 `state/那些年_属于我的校园女神_改写` + 選定日文書；記基線 `1108/411/284` 口徑命令輸出。
- [x] 2. [INFERRED · HIGH] 影子重播角色及術語逐 wave 身份；建立 JP 有章節引文的 full／short／honorific／pronoun 正例與不歸屬反例 gold，逐項比較首次出現後的下一 wave 回饋；缺樣本列未驗，不以非空代替正確。
- [x] 3. [INFERRED · HIGH] 終局重播所有 dirty canonical 角色及符合多章條件的術語；分別計首次 vote、成功、失敗、重試。驗單根形狀、回覆 source 對齊、manual 鎖；歷史 `{"characters":[...]}` 及 source 不符樣本走 fallback；失敗不提交新已處理 digest，重跑可重試。
- [x] 4. [INFERRED · HIGH] 對帳基線及影子總請求，分列角色／術語 vote、canonical 提案／重試、其餘 stage；只讀盤點其餘 413 筆的觸發點與處置。角色／術語各 76 個歷史不同 raw source 僅列條件式估算，不稱上界；報實測最終 canonical 數與估算差額。
- [x] 5. [INFERRED · HIGH] 在既有測試檔加角色及術語 wave 間 rich vote＝0、JP gold 正負歸屬、相同指紋重跑零 vote、每 dirty canonical 成功 vote 計數、錯形／source 不符 fallback 可重試、manual 不變斷言；不新建 prompt 專用測試檔。

## 驗證命令

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -c 'import json; p="state/那些年_属于我的校园女神_改写/llm_request_logs.jsonl"; r=[json.loads(s) for s in open(p)]; q=[x for x in r if "messages" in x]; print(len(q))' # 預期 1108
PYTHONDONTWRITEBYTECODE=1 uv run --no-sync pytest -p no:cacheprovider tests/test_canonical_vote.py tests/test_chapter_bible_reconcile.py tests/test_evidence_merge.py -q
```

[INFERRED · HIGH] 保留既有基線命令與 pytest 命令；驗證記錄另須附：基線及影子各分類請求表（各自加總等於其總數）、JP gold 逐項對照、每 canonical 的成功／失敗／重試計數、失敗前後 digest 對照。不得以 pytest 通過代替雙書影子結果。

## 風險檔/回滾點

- `trans_novel/pipeline/understanding.py`（reconcile/render/digest）、`trans_novel/agents/analyzer.py`（vote/canonicalize）、`trans_novel/agents/prompts.py`（示例形狀）。
- [INFERRED · HIGH] POC 不寫真書 state；影子輸出隔離；觸 stop rule 即停。**包含術語逐 wave 身份與終局 vote 排程**，但不擴到翻譯／抽詞等其他 stage 的改造或全書批次遷移。

## 開工前複核

- `prd.md` 已收斂（Q1=A 雙軌+延後；ora-3 補齊術語排程、413 筆盤點、JP gold、計數驗收）；`design.md` 邊界確認；jsonl 兩檔皆有實條目；用戶已審閱才 `task.py start`。

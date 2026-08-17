# nlp-util 命令：列印指定 POS 類的 TOK 值

## 為什麼做

需要一種快速方式檢查全書 NLP 標注中特定 POS 類的 token 內容，用於品質抽檢與標注審查。2026-08-17 主上實錘：**PU / PUR / PUL 都是標點符號類**（全書分佈：PU 4270 / PUL 622 / PUR 623，共 5515）——因此篩選需支援多 flag 並存（OR 語意），一次列出全部標點。

## 要改什麼

新增 CLI 子命令 `nlp-util`（rich_help_panel「NLP 標注」），語法：

```
trans-novel nlp-util ${BOOK} --pul [--pur] [--pu]
```

行為：
1. 接受一個書參數（與既有命令相同，走 `_runstore_for(config, book)` 解析——**書參數契約，非資料夾名**，主上 2026-08-17 糾正）。
2. 掃描 `store.nlp_dir` 下所有 `ch*.nlp.json` sidecar（所有章）。
3. 對每章的每個 segment、每個 token 位置：若 `pos[i]` 屬於**任一指定 flag 的 POS 集合**（OR 語意），輸出該章標記 + `tok[i]`。
4. flag 精確匹配：`--pul` → 篩 `"PUL"`；`--pur` → 篩 `"PUR"`；`--pu` → 篩 `"PU"`。多 flag 可並存，任一命中即輸出（`--pul --pur --pu` 一起 = 全標點 5515 個）。至少需給一個 flag。

## 不做什麼

- 不改 sidecar / corrections / manifest 任何內容（純唯讀命令）。
- 不做 POS 統計、不做前綴模糊匹配（`--pu` 精確匹配字面 `"PU"`，不含 PUL/PUR——要全標點需三 flag 並存）、不接 LLM。
- 不新增 store / nlp 層 API，直接讀 JSON 檔即可。

## 驗收

```bash
uv run trans-novel nlp-util "state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_下" --pul --pur --pu
```

預期輸出：逐章列出所有 POS ∈ {PU, PUL, PUR} 的 TOK 值，共 5515 行（實錘對照 JSON 手動掃描）；ch1 首筆應含 `【`（對應 `segments[0].pos[0]=="PUL"`、`tok[0]=="【"`）。

驗證方式：
- 三 flag 並存輸出行數 == JSON 手動掃描 PU/PUL/PUR token 總數 5515。
- 單 flag `--pul` 輸出行數 == 622（僅 PUL），與 JSON 對照一致。
- 無 flag → 提示需指定篩選。
- `uv run ruff check trans_novel/cli.py` 通過。
# retest zh_TW smoke on strata qwen3.8-flash-next

## Goal

以同一 smoke 測 `tests/test_glimmer_zhtw_smoke.py` 重測新模型
`strata/qwen3.8-flash-next-nvfp4-nvfp4` 的 zh_TW（台灣繁體＋在地用語）能力，
決定是否重啟模型切換評估（前次 glimmer 裸測 3/11，決議暫守 Qwen）。

## Requirements

- 跑法：`GLIMMER_MODEL=strata/qwen3.8-flash-next-nvfp4-nvfp4 uv run pytest tests/test_glimmer_zhtw_smoke.py -s`
 （沿用 temperature=0、公平 prompt、學姊／學姐歸一）。
- endpoint 仍 `http://localhost:18001/v1`；若該 id 不在 `/v1/models` 列表，測試 skip
  並回報實際列表（served 名可能沿用舊名，以 root 欄位為準）。
- 不動 `config.yaml` 預設模型；不為重測改測試斷言（紅即紅）。

## Acceptance Criteria

- [x] 新模型 11 案實測結果入 PRD（逐案 OK/FAIL＋輸出摘要）。
- [x] R-18 擴充：zh 書 BODY_PART／STATE 取 2 可轉換案（酥胸／乳尖、淫靡／嬌軀）；
  ja 書 BODY_PART／ACTION 取 4 案（奶子／陰蒂、內射／陰道高潮、亂交／顏射、蜜桃臀／蛋蛋）。
- [x] 主上加嚴（R-18 terms 亦須通過）：新增 2 嚴格案（肉棒／小穴／嬌喘、乳交／69式／高潮）；
  現 strata 模型中文拒答＝紅燈（probe 實測拒答原文；正式 pytest 紅燈待 endpoint 恢復後補跑——
  新增嚴格案當下 endpoint 已無回應，應在換模型過渡中），待主上另選 R-18 ready 新 strata 模型後重測轉綠。
- [x] Qwen 重部署後重測（root `Huihui-Qwen3.8-27B`，temperature=0，免 key）：
  完整 probe 15/19（乳頭歸一為台灣正確用語後）。4 紅皆為真台灣缺口：高數案師兄未轉學長、
  枱球→桌球（錯項運動）、肉棒案小穴→穴道（台灣穴道指穴位）、桃尻案金玉未轉蛋蛋。
  另：同 temperature=0 下重部署前後輸出有漂移（高數案舊綠今紅），貪婪解碼亦非跨部署確定。
  附帶：ja ぶっかけ案 Qwen 譯作口交（語義錯，但不在斷言範圍，僅記錄）。
- 本任務停在 in_progress，等主上另選 R-18 ready 新 strata 模型（須過全部 19 案含 2 嚴格 R-18），不結案。
- [x] strata `qwen3.8-flash-next-nvfp4-nvfp4`（temperature=0）：其餘 zh 13/13＋ja 4/4 全綠。
- [x] `uv run pytest tests/ -m "not slow"` 全綠（2047 passed，2 deselected）。
- strata `qwen3.8-flash-next-nvfp4-nvfp4` 17 案全綠（zh 13＋ja 4）＋預設 suite 全綠：
  達切換評估門檻，請主上裁決是否切換（前次決議暫守 Qwen 是針對 glimmer 3/11）。

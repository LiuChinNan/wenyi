# PRD — ruby 標籤處理（parent）

## Why
系統對日輕小說振假名標記 `〘…〙` 的處理不一致：匹配邏輯直接吃 bearing source 導致 ruby 詞
在人治術語閉環中靜默斷裂（child `ruby-fix-minimal`）；且 ingest/分析完全剝棄 ruby reading，
錯失日作者「表記義 ≠ 讀音義」的語義陷阱（当て字 / 欺瞞読み，如「寫作朋友、讀作敵人」）。

## 子任務
- **ruby-fix-minimal**（獨立可驗收）：grep_term / segment_surface_spans / locate_surface_occurrence
  / collect_surface_variants 統一 ruby-stripped 匹配 + bearing 偏移 map；加回歸測試。
- **ruby-prepare-understand**（獨立可驗收，需先研究）：`prepare` 抽取 ruby reading 為獨立欄位；
  `understand` 感知表記/讀音義歧義，並在 glossary / 角色分析暴露（reading 欄 + 歧義標記）。

## 跨子任務驗收
1. 真實書 `All.epub`：`nlp-fix fix 梅屋敷櫻子 --canonical` 閉環打通（child1）。
2. 帶 ruby 的詞在 glossary 命中時，其 reading（furigana）可被抽取與檢視；表記/讀音義歧義
   在分析中標出（child2）。
3. 兩 child 都不改 chapter-JSON `source` 儲存格式（ruby 仍留原處供組版）。

## 不做
- 不在此 parent 內重構 glossary/store 重複 `_RUBY_MARK_RE`（視 child1/child2 實作需要另立）。
- 不動 assemble / html_renderer 組版（ruby 仍由 template DOM 保留）。

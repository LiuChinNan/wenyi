# Design — nlp-util grep 顯示對應譯文

## Boundaries
- In: `trans_novel/cli.py` `_nlp_print_hit_segment` + `nlp_util` 主循環
- Out: sidecar 生成、翻譯管線、glossary、manifest；不改 `--grep`/`--pos` 檢索語意

## Contracts
- 讀 `store.nlp_dir/ch*.nlp.json` (sidecar) + `store.chapters_dir/ch{ci}.json` (Chapter SSOT)
- `Segment(index, source, target, polished)` — `trans_novel/ingest/models.py:22`
- 對齊鍵：`sidecar.seg.index == Chapter.segments[].index` (章內 0 起)
- 譯文取 `Chapter.segments[seg_index].target`；空/空白/缺失 → 視為未翻譯跳過

## Data Flow
```
nlp_util loop: for sidecar in nlp_dir/ch*.nlp.json → for seg in segments
  → _nlp_ranges_to_tok_indices / POS filter → hit_toks
  → resolve translation (cache)
  → _nlp_print_hit_segment(ch, seg, hit_toks, before, after, translation)
       ├─ 印 [ch.nlp.json:idx] 標頭
       ├─ 印 tok 行 + pos 行（既有 EAW 對齊）
       └─ if translation: 印 "  → 譯文：{translation}"
```

## 設計決策 / 權衡 (geju × goudi)
- **為何不改 `_nlp_print_hit_segment` 簽名大改？** 最小侵入：加 `translation: str|None=None` 參數，舊呼叫相容，測試無需全改。
- **為何快取章而非每次 load？** 命中常同章聚集 (grep 掃全書)；O(chapters) 次 I/O vs O(hits) 次。`dict[int, dict[int,str]]` 快取已讀章的 `index→target` 映射，缺檔記 `None` 避免重試。
- **為何不加 --show-translation 開關？** 主上定案「只針對 --grep/--pos 命中段加，無開關」— YAGNI。每段都印譯文即是預設行為，無需配置。
- **為何全文段而非窗口？** 主上要求 `just full segment output`；窗口截斷會丟上下文，核對術語需全段。
- **對抗性審查**：空想風險「章檔在 nlp 掃描期間被重寫」→ 實證：nlp-util 純讀且單進程 cli，無併發寫；不參與決策。
- **Geju 視角**：可考慮把譯文與原文雙欄並排更直觀，但增加寬度/換行複雜度與既有 EAW 對齊耦合；收斂為單行 `→ 譯文：` 最穩。

## Compatibility
- 舊書無 `chapters/` → 靜默跳過譯文行，行為與現行輸出一致
- 舊章 `target` 為 `None` → 跳過
- 不改 sidecar / manifest / glossary SSOT

## Rollout / Rollback
- Rollout: 單檔改 `cli.py`，零遷移
- Rollback: 刪譯文分支即回退

# design — punct-boundary-classifier（direct change）

## 邊界

- 改動域：`trans_novel/agents/voice_classifier.py` 內 `span_hits` / `ordered_pairs` / `rules_to_regex_dump` 三函數 + `_ORDERED_CANDIDATES` 不變。`normalize_text`、`is_direct_quote`、`build_voice_rules`、`suggest_speakers` 簽名不變。
- 不碰：`normalize_text`（共用 SSOT，NFKC 唯一職責）、`analysis.json`/HanLP/sidecar、dump→matcher 回讀（維持 view-only）、LLM 重排/統計模型。
- 新增零 class、零 wrapper；只收緊既有純函數語義（符合「不新增 fallback、one spec」）。

## 資料流與契約變更

1. **同 span 不變量**（修 oracle P1-1）：`ordered_pairs(hits)` 僅當 `span 序` 相同才配對。簽名不變（仍 `list[(display,span,off)] → list[(a,b)]`），輸出變少。`build_ordered_pair_rules` 逐 span 建 anchor 語義不變，只是跨 span 偽 anchor 自然消失（`voice_classifier.py:408-433` 迴圈本就逐段取 hits，收緊後 `per_pair` 跨 span key 不再出現）。
2. **強終止符分句**（R1/R2）：`span_hits` 內對 `「」` span 文本按 `STRONG_TERM=[。．！？!?♪♡☆]` 切句，命中附句序；`ordered_pairs` 要求同 span **且** 同句。`WEAK_TERM=[…‥〜～～ー―─]+`、`INLINE_CONT=[、，,﹑·]` 不分句（權重不引入，YAGNI；首版只禁不加權）。
3. **`『』` 零授權**（R5）：`span_hits` 跳過 `quote_spans` 中 `『』` 類 span（`voice_classifier.py:345-356` 兩路抽取保留，命中只取 `「」`）。`is_direct_quote`（`:179-191`）本就拒純 `『』`，本次不改其正則；`ch2:22/24/27/65` 放送段繼續非授權。
4. **句內匹配收斂**（R3 後半）：`rules_to_regex_dump` pair 渲染 `A[\s\S]*?B` → `A[^」』。！？]*?B`。僅檢視字串變更，matcher 不讀回（`speech_web.py:193-200`），無執行語義變化。pair 語義 `[speaker-cue + stance-cue]` 首版只作驗證報表（統計各 rule 首/次元家族分佈），不作過濾條件——避免 recall 斷崖，待對帳數字再議。

## 相容與遷移

- 輸入輸出形狀全不變：`Suggestion`、`pair_rules`、`voice_rules.json` 鍵集只減不增（部分 pair 規則因跨 span/跨句證據消失而掉出，需 `≥2 distinct anchors` 重計）。
- 既有測試：`tests/test_voice_classifier.py`、`tests/test_speech_web.py` 預期全綠；跨 span 構造樣本 `ordered_pairs(span_hits("「はあ」「そうだろ」")) == []` 新增斷言；`ch11:393/ch12:9/ch4:79` 三真實段零 pair 斷言。
- 回滾：單 commit revert 即回基線；對帳報表（四態 + 逐角色增益）保留於任務 research，供 stop-rule 判定。

## 取捨

- 直接改 vs flag：主上選直接改。代價是基線不可同快照並存；補救為提交前先跑同一語料四態對帳並存檔，數字進 `research/`，stop-rule 判定以該報表為準。
- 權重（0.5）不做：首版只禁不斷言權重；若對帳顯示 `weak→suggested` 全滅且有真實漏報，再議 L1 權重——本次不引入連續分。

## PUCT SSOT（B 定案 09-26，主上拍板）

- 唯一裸字面 `_PUCT_TERM_CORE = "。．！？!?"`；餘全組合（f-string，大括號雙寫）：
  `_STRONG_TERM = f"[{core}♪♡☆]"`、`_SPAN_TAIL = f"(?:(?:[{core}]|\\.{{3}}|[~〜～])*)」"`、dump 收斂類 `f"[^{core}」』]"`（與舊 `[^」』。！？]` 統一為 core，view-only 無執行影響）。
- 佔位三 token：`$SPAN_TAIL`、`$PUCT_TERM`（展成 bare core 字元，可進類）、`$STRONG_TERM`；`_expand_punct()` 按長度降序 replace，單一 choke point，進 `__all__`。
- Choke points：`Cue.__post_init__`、模組 `_CUE_PATTERNS` 構建、`rules_to_regex_dump`（輸出 `$` 形不展開）；final 家族模板改 `"だぞ$SPAN_TAIL"` 形；span 切句/dump 類用組合常數。
- Dump 形狀：`{"speakers": {speaker: sorted[regex…]}, "__punct__": {"PUCT_TERM": core, "SPAN_TAIL": tail, "STRONG_TERM": strong}}`；byte 確定（鍵＋pattern 排序）；`TestVoiceRulesDump` 同步＋roundtrip（expand 後與舊展開式語義等價）斷言。

## 逐章驗證 harness（R8，09-26）

- 形狀：`research/probe_per_chapter_roster.py`（隻讀）：一次 load chapters；per `ch.index` 取 `_roster_for_chapter(store, ch.index)`（章級 miner/X-NER 口徑，與產品同一函數，不另造）→`build_voice_rules(chapters, roster)`→全書 pairs→`suggest_speakers(..., pair_rules=None/實際)` 只收該章；彙總四態轉移＋逐角色增益→`research/recheck-per-chapter.md`。
- 邊界：STATE_UNTOUCHED（前後 state bytes 斷言）；roster 不手寫、不固定 ch0。
- 判定：逐章口徑增益仍≈0 → pair 家族執行 stop（prd 記結論）；數字獨立成表，不與固定 roster 數混比。

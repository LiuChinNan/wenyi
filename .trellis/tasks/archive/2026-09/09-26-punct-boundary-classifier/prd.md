# Punct boundary for voice classifier

## Goal

日語標點邊界提升 voice classifier 精準度，消除跨句/跨 span 誤配對，不損失既有 `suggested`。

## Background（已確認事實）

- 現行句末守衛 `_SPAN_TAIL = (?:(?:[。！？!?]|\.{3}|[~〜～])*)」`（`trans_novel/agents/voice_classifier.py:55`），只認 `」` 閉合，不認 `『』`。
- `ordered_pairs` 排序後只保留 cue 名，未要求同 span（oracle P1-1，`4f279e8`）。構造樣本 `「はあ」「そうだろ」` 可重現跨 span 誤配；書中授權段未量到實例。
- 真實多引號段全書僅 7 段：`ch11:393` 喘ぎ並列、`ch12:9` 敘述者轉述兩人、`ch4:79` 兩人問句（本 session 實測）。
- `ch2:22/24/27/65` 純 `『』` 為放送原稿敘述，非對話證據。
- 基線→overlay 四態 `354/382/25/1282 → 369/376/24/1274`，15 晉升全屬波多江秀一；`design.md:44-54` stop rule：增益全集中單人則停該家族。
- `voice_rules.json` 為 view-only 全域近似，matcher 不讀回（`speech_web.py:193-200`）。

## Requirements

- R1：定義標點三級集合：`INLINE_CONT=[、，,﹑·]`、`WEAK_TERM=[…‥〜～～ー―─]+`、`STRONG_TERM=[。．！？!?♪♡☆]`、`QUOTE_OPEN=[「『（]`、`QUOTE_CLOSE=[」』）]`，正規化先行（`〜～～/ーー/っっ` 摺疊、`…` 變體統一，NFKC 後 `...` 形式）。
- R2：配對規則：同 span 同句允許（L0）；同 span 跨 `STRONG_TERM` 禁止；跨 span 一律禁止。首版只禁不斷言權重。
- R3：pair 語義收斂為 `[speaker-cue + stance-cue]` 有序：首元僅一人稱/呼稱/笑喘，次元僅終助詞；`[\s\S]` 改為 `[^」』。！？]*` 句內匹配。（已知例外：現行有效規則含 `('はあ','俺')`（opening→inner），屬已知取捨未過濾——逐章口徑零晉升（`research/recheck-per-chapter.md`），Web 未受其害；延期到 pair 家族重啟時再議。）
- R4：直接改正式 `ordered_pairs`/`span_hits` 行為（主上 09-26 定案：direct change，不加 flag）；同一記憶體快照重算四態轉移 + 逐角色增益對帳。
- R5：`『』` 契約先拍板：維持僅 `「」` 授權，`『』` 段不授權、不抽 pair（本次推薦）。
- R6（09-26 B 定案）：PUCT 標點字面單一來源——`_PUCT_TERM_CORE` 唯一裸字面，`_STRONG_TERM`/`_SPAN_TAIL`/dump 收斂類全由它組合，禁手寫重複；pattern 模板內嵌 `$SPAN_TAIL`/`$PUCT_TERM`/`$STRONG_TERM` 佔位，進 `re` 前經 `_expand_punct()` 單一 choke point 展開，編譯語義與現行等價。
- R7（09-26 B 定案）：dump 改巢狀 `{"speakers": {…}, "__punct__": {…}}`；speaker 串用 `$` 佔位形＋定義段同檔；附 expander roundtrip 測試；`TestVoiceRulesDump` 同步。
- R8（09-26）：逐章 roster＋X-NER 驗證 harness——隻讀 research 腳本，逐章 `_roster_for_chapter`（與產品同一函數）→建規則→只收該章→彙總四態＋逐角色增益；STATE_UNTOUCHED；產出 `research/recheck-per-chapter.md`；數字不與固定 roster 口徑混比。
- R9（09-26）：文件收斂——09-26 prd R3 標 opening→inner 已知例外（`('はあ','俺')`＋實測理由）；`speech-web.md` 扁平舊述標 `DEPRECATED by 09-26 R7`；`$` 模板先展開註記。09-25 他任務檔、sibling `speech_web.py` 不碰。

## Acceptance Criteria

- [ ] 上述 3 個真實多引號段不再產生跨 span pair（`ordered_pairs` 回歸斷言）。
- [ ] 既有 `suggested` 零丟失；四態轉移 + 逐角色增益報表可重現。
- [ ] 若修後增益仍全屬單人，執行 stop rule（停家族），不宣稱覆蓋達成。
- [ ] `uv run ruff check .` 全綠；`uv run pytest tests/test_voice_classifier.py tests/test_speech_web.py -q` 全綠。
- [ ] 標點字面單一來源：`。．！？!?` 只出現在 `_PUCT_TERM_CORE`（grep 斷言）；expand roundtrip 綠；matcher 行為零變（四態對帳與改前一致）。
- [ ] harness 產出逐章彙總報表（口徑＝產品）；R3 例外＋DEPRECATED 標＋`$` 註記落地；他任務檔零觸及。

## Out of Scope

- matcher 讀回 dump、統計分類/LLM rerank/HanLP/跨書模型、自動寫入。
- 薄 wrapper / 小 class / 通用 workflow 引擎新增。
- 全域機械改名（如 `colliding` 語義問題另議）。

## Open Questions

- 無（Q1 direct change 09-26；Q2 PUCT 形狀選 B 09-26，主上定案：code 佔位＋dump 同檔定義）。

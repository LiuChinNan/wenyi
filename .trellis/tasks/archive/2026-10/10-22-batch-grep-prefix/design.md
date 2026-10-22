# Design：批級 grep 過濾 + 重試拆半 + 對齊失敗事件

## 邊界

只動 Translator 鏈路（`agents/translator.py`）＋ `pipeline/translation.py` 呼叫端接事件回調。Polisher / Reviewer / assemble/translator 不動（Out of Scope）。不改 LLMClient / provider / glossary store。

## 現狀資料流（基準）

```
chapter_term_snapshot（章級 terms_in 過濾）
  └> translate_batch(sources, glossary_terms, characters, …)
        └> _call_batch：render_glossary(glossary_terms) 整包入 user prompt
        └> 失敗原樣重試 ×3 → _translate_one 逐段（同 context 全額重打）
```

## 目標資料流

```
candidates（章級快照不變，作為候選池）
  └> translate_batch(sources, …, on_align_fallback)
        └> _call_batch:
             terms  ← GlossaryStore.terms_in(glossary_terms, "\n".join(sources))   # R1（批級）
             chars  ← 上游章級 grep 後的 chapter_characters（R2；_call_batch 不再批級篩除）
        └> attempt1 整批 → attempt2 整批 → attempt3 拆兩半各一呼            # R4
             半批內部的 _call_batch 自動再濾（術語/角色隨半批文本重算）
        └> 仍失敗：逐段兜底（n=1，同濾 → prefix 縮水）                       # R3
        └> 進兜底前 on_align_fallback(payload)（一筆）                       # R5
```

## 契約

- `GlossaryStore.terms_in` `char_index.char_keys` `normalize_text` 為匹配 SSOT，不另寫 matcher；重入 `terms_in` 天然跳過 `provisional`（既有行為）。
- `_call_batch` 對 `glossary_terms` 的過濾是**性質選擇**（grep），非長度截斷——不違反 LLM 輸出保護原則（其 audit 結論明列「截斷餵給 LLM 的 INPUT」不在此限）。
- prompt 調優：`render_glossary` 不改（不新增長度閘）； translator_system 現有規則「只有當某词条原文确实出现在本批待译段落里，才参照其译法」與 R1 語義一致，prompt 文本零改動。
- 相容（T09）：批內零注釋 → annotation 區塊空串契約不動；術語塊過濾僅在非空情況下縮行。零命中 → `（暂无）`（`render_glossary([])` 既有行為）。

## R2 詳設（主上 2026-10-22 定案：角色章級 grep）

- 上游 `pipeline/translation.py`（章首組裝處，緊鄰 `chapter_term_snapshot`）計算 `chapter_characters`：`char_keys(c, include_target=False)`（source+alias，NFKC）任一鍵命中章文本即入選；本章零提及 → 空表。
- `Translator._call_batch` 收到的 `characters` 語義＝章級提及集合；既有「非當批說話人只留身份短行、不進 rich」的批級篩除**移除**——rich 以章級集合渲染（`render_character_rich_brief include_note=False` 不變）；`render_pragmatics_lock` 的逐段 speaker/status 邏輯（unresolved/mixed 豁免）**不動**，選集換大。
- speaker 匹配維持 `char_keys(include_target=True)` 三鍵既有口徑（鎖「誰在說」，非「誰被提及」）。
- 效果：角色區塊章內跨批 byte 穩定 → 護前綴快取；代價＝多角色章 rich 略增（角色量級 ≪ 2,903 條術語，可忽略）。
- 相容：09-06-translator-rich-dedup 的批級去重決策由此**正式被本章級取代**（用戶定案），spec 更新時在 rich-dedup 條目標註 SUPERSEDED。

## R4 詳設（attempt 行為表）

`attempts = align_retry_limit + 1`（現 config=3）：

| attempt | 行為 |
|---|---|
| 1 | 整批（現狀） |
| 2 | 整批重試（現狀；R1 已使單價大降） |
| 3（若 align_retry_limit ≥ 2） | 按下標中點拆兩半，各呼一次 `_call_batch`；成功半按 zip 回填 targets |
| 全失敗 | 逐段兜底（現狀邏輯不變） |

- 拆點 = 段下標中點（保序連續、確定性；不按字元預算——避免三種策略並存的複雜度）。
- 半批失敗不重試半批；有餘力（R1 後第七次整批重試成本極低）→ **不做**遞歸深拆（YAGNI；貧批退化場景由逐段兜底承接）。
- `align_retry_limit ≤ 1` 時完全維持現狀（無拆半步），CS 行為向後相容。

## R5 詳設（事件管道）

- `translate_batch(..., on_align_fallback: Callable[[dict], None] | None = None)`：顯式參數，不用可變屬性（Agent 現無事件狀態，保持）。
- payload：`{"chapter", "start_index", "count", "attempts", "reason"}`（chapter 由呼叫端閉包補；translate_batch 自知 start_index/count/attempts/末次 AlignmentError 訊息）。
- `pipeline/translation.py` 兩處呼叫（:1135、:1180）注入閉包直呼 `store.log_event("batch_align_fallback", **payload)`；未注入時靜默（現狀行為，向後相容）。
- 恰一筆/兜底入口，不逐段、不逐半批。

## 對抗性審查（自攻點與回應）

| 攻擊 | 回應 |
|---|---|
| 批級過濾雖窩化全車一致性錯路 | 現有 system 规則已明文「僅本批出現才參照」，未命中條本來就要求模型不要用——在 prompt 帶走它未在預設含義內送盡的決策結構只是把規則物理化 |
| 報態個人提及擴充讓 proxy 改線路説明設備（heavy）書章重發中 | 提及命中的人物祇加 rich 短行（8 欄短集），角色總量 ≪ 術語條量；且章級口徑使區塊包定 → 前綴快取命中取代過濾收益 |
| 拆半破壞批內鏡輪流論的等長封包證 | polisher D8 已有實證「小批次對等長 JSON 輸出更穩」；拆半僅在最後一搏，破壞面被限制為前沿 |
| terms_in 對批文本 O(N×L)的成本 | 與章級現狀同等成本類，批文線錄 5-10k 字 ×2,903條，毫秒級；不構成存在原因 |
| event 只是打 log 不驅動後續 | 首先作戰可觀測性缺口（考古 262MB 尾聊的實際痛）；若 2 個 run 后資料顯示半批失敗率仍高，另案推「半批遞歸深拆」 |

## Trade-offs

- 放棄「attempt2/3 全量原樣」的簡單性 → 換回 10-30 倍的兜底成本下降（104k→k 級）與對齊成功率期望放升。
- 放棄章級一致性錨定（未命中條不見了）→ 換回現有 prompt 規則所要求的精確輸入，定義上無語義損失。

## Rollback

單 commit 交付；回滾 = revert 該 commit。無 state/key migration、無 config 新增（R4 閾值復用 `align_retry_limit`）。重跑書冊：state 承接批次不失效（translate_batch 契約輸出不變）。

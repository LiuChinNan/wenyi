# Research: 日語精確小假名／句末可見性與同引句 pair 更正實證

- **Query**: 更正前輪 broad 小假名與 pair probe，分離 A 的抽取可見性、B 的同引句消歧；保留使用者原話：`A + B; use your Japanese langulage knowledges + Japanese novel knowledges ; Find like small katana or small characters to enhance rules`。
- **Scope**: mixed；只以 confirmed direct quote 的 raw `source` 探測與綁定。`analysis.json` 只供現有 API chapter roster，未取 profile/target/gender/LLM/HanLP cue。
- **Date**: 2026-09-25
- **Status**: RESEARCH ONLY；無 production/tests/spec/state/event 修改。

## Findings

### 更正：前輪結論的有效範圍

- [KNOWN·HIGH] 前 probe `paired_statuses()` 先剔除 anchor 少於 2 的 speaker，才判剩餘 speaker 唯一；A=2 anchors、B=1 anchor 會被誤報 A 唯一。故舊 pair `ambiguous→suggested=75 / none→suggested=36` **LEGACY / INVALID for uniqueness claim**，不能支持 CUT 或 implementation 結論。
- [KNOWN·HIGH] 前 probe 把 `っ+ッ`、全小母音合併；它只測得「broad family 不能作 identity」，不測精確字形/位置/組合。ordinary `きゃ/キャ` 是 deliberate control，原先 603 none→ambiguous 不是全部候選的否決證據。
- [COMPUTED·HIGH] 新 `exact_pair_eligibility()` 先要求所有 observed authorized labels 僅一 speaker，再對該 speaker 套 experimental `min=2`；內建 A2/B1 fixture 已執行並 PASS。pair 保留 book-global speaker 集；chapter roster 只在 overlay 時過濾，沒有靜默刪 global collision。

### Snapshot / state integrity

- [COMPUTED·HIGH] whole confirmed 791，其中 771 confirmed direct、20 non-direct/mixed 排除；output `authorization_boundary.non_direct_examples` 保存實際 excluded anchors。baseline 2,244 candidates：`suggested=402 / ambiguous=384 / weak=29 / none=1429`。API 與 local baseline 相同。
- [COMPUTED·HIGH] hash 前後相同：`manifest.json`、`analysis.json`（API roster input）、`events.jsonl`、`ch0.json`…`ch20.json`。完整 bytes/SHA256 在 `japanese-orthographic-cues-output.json:fingerprint`；`STATE_UNTOUCHED=True`。
- [KNOWN·HIGH] snapshot 可因人工審校前進；此數字不覆蓋父任務舊 smoke。

### Assertions / negative controls

探針實際執行：

1. A2/B1 pair collision → reject；
2. `「今日は天気がいいね」` 的現行空 hit 集 → AND 仍空；old-cue conjunction 不創造 A；
3. `「ちょっと待って」` 不命中 `final_っ`，`「待って……っ！」` 命中 `final_っ`；
4. `「きゃく」` 僅命中 `control_hira_yoon`，`「キャベツ」` 僅命中 `control_kata_yoon`。

全部 PASS。控制項不進 expanded matcher。

### 精確字形與句末 inventory（distinct confirmed quote anchors）

NFKC matching space 將 `……` 變為 `...`；報告的 `raw_span` 仍取 raw 原字形。無 kana-fold。raw substring 只表示可觀察 habit，不聲稱形態或身份。

| Exact detector | global speaker: anchors | 真實 anchor / raw span | 觀察 |
|---|---|---|---|
| final `っ` | 与野9、柊木28、梅屋敷1、波多江35、ＯＬ9 | `ch2:115` / `ch2.json:1659`，`っ` | 撞聲者；可保留為 conditional component。 |
| final `ッ` | 与野1 | `ch3:583` / `ch3.json:9054`，`ッ` | exact script distinction；僅一 anchor。 |
| final `ぃ` | 与野2 | `ch3:46` / `ch3.json:717`，`ぃ` | 精確小母音；當前只有该 speaker，仍非 identity claim。 |
| final `ぅ` | 柊木2 | `ch3:532` / `ch3.json:8250`，`ぅ` | 精確表記；2 anchors。 |
| final `ぁ` | 与野3、柊木1、梅屋敷1、波多江1 | `ch3:264` / `ch3.json:4087`，`ぁ` | collision。 |
| final `ぉ` | 与野2、柊木2、波多江1 | `ch2:156` / `ch2.json:2284`，`ぉ` | collision。 |
| final `ァ` | 与野1 | `ch3:52` / `ch3.json:810`，`ァ` | exact kata small vowel；1 anchor。 |
| `ィ/ゥ/ェ/ォ` final | 0 | — | unsupported。 |
| opening `ん……` | 与野1、柊木1、羽根田10 | `ch2:181` / `ch2.json:2670`，`ん……` | global collision，不能假稱羽根田唯一。 |
| opening `えへへ` | 柊木5、波多江1 | `ch3:225` / `ch3.json:3490`，`えへへ` | collision，適合測 pair component。 |
| opening `ふふ` | 柊木1、波多江1 | `ch3:144` / `ch3.json:2236`，`ふふ` | collision。 |
| opening `はあ` | 与野1、柊木1、波多江31、ＯＬ1 | `ch2:268` / `ch2.json:4005`，`はあ` | 強偏向但有 global collision。 |
| opening `ああ` | 与野4、柊木4、波多江13 | `ch2:127` / `ch2.json:1842`，`ああ` | collision。 |
| `ふふっ/はぁ/へえ/へぇ/あぁ` | 0 | — | discovery inventory；不授權。 |

### 句末可見性：現行 immediate-quote matcher 的實測缺口

現行 static final patterns 多要求緊鄰 `」`（`voice_classifier.py:66-79`）。探針以 exact clause/quote end 加入 `？/！/……/〜`，不把 longer/shorter span 雙投票。

| Exact end | all boundary-aware anchors | current immediate static anchors | 可見性事實 |
|---|---:|---:|---|
| `だぞ` | 2 | 1 | 新見 `ch3:263` / `ch3.json:4070`：`だぞ〜」`；現行 `だぞ」` miss。 |
| `ねえ` | 5 | 1 | 例 `ch2:146` / `ch2.json:2129`：`ねえ……」`；現行 immediate pattern miss。全局仍与野1、柊木3、波多江1 collision。 |
| `じゃねえ` | 1 | 1 | 無本次 punctuation visibility gain。 |
| `だろ` | 20 | 20 | 無本次 visibility gain，且与野10、波多江7、羽根田3 collision。 |
| `だぜ` | 0 | 0 | 此 snapshot 無 exact quote-end evidence。 |
| `だろう` | 波多江1、羽根田3 | n/a（現行無此 static cue） | `ch2:202` / `:2988`、`ch2:208` / `:3087` 可組 same-quote pair；global collision。 |
| `だな` | 与野1、波多江3 | n/a | collision。 |
| `かな` | 与野1、柊木5、波多江6、羽根田1 | n/a | collision。 |
| `よね` | 柊木4、ＯＬ1 | n/a | punctuation-boundary exact form，collision。 |
| `だよ` | 与野6、柊木8、梅屋敷2、波多江4、羽根田1 | n/a | collision。 |

這部分是 **A 的可見性證據**：至少 `だぞ〜」`、`ねえ……」` 本來已在 confirmed source、卻被 immediate `」` static pattern 看不見。它不證明 speaker identity。

### 同引句 pairs：joint uniqueness，不假設 singleton uniqueness

Pair miner 只從同一 confirmed direct quote 建 anchor；要求 component span 不重疊。33 個 overlap/dependent occurrences 排除，例如同一語尾長/短重疊不能當兩票。Pair 的所有 global speakers 先判唯一，再套同一 speaker 的實驗性 2-anchor support。結果：

- [COMPUTED·HIGH] global unique pair (min2) `15`；global-colliding pair `3`；這是兩個分開數字，chapter roster 不會移除後者。
- [COMPUTED·HIGH] 可檢查 examples：
  - `@end_だろう + @opening_ん_ellipsis` → 羽根田，`ch2:202/ch2:208`；兩個 component 位於 opening 與 quote end，獨立位置。
  - `@final_っ + @opening_はあ` → 波多江，5 anchors（`ch2:268,275,311; ch3:367,540`）；`final_っ` singleton 明顯碰撞，但 conjunction 可被研究。
  - `@opening_えへへ + あたし` → 柊木，`ch3:225/ch6:260`；opening 與 exact self form 不重疊。
  - `@end_だよ + あたし` → 柊木，4 anchors；`だよ` single collision，pair global unique。
- [COMPUTED·HIGH] `@end_だろう + ん……` 與 `@end_だろう + @opening_ん_ellipsis` 有相同 anchors；後者/前者是 nested detector duplication，**不是兩份獨立 pair evidence**。output 保留此 overlap/subset dependence，不能加總作強度。

### Same-snapshot end-to-end deltas

Expanded-single 是實驗 matcher：exact non-control observed surfaces 進 rule table；single observed speaker 暫作 decisive，只用來暴露 transitions，非批准閾值。Strict-pair overlay：pair speaker 必須與現有 decisive evidence concord；若不同，abstain，不覆寫。

| Stage | suggested | ambiguous | weak | none | key transition / loss |
|---|---:|---:|---:|---:|---|
| baseline | 402 | 384 | 29 | 1429 | — |
| expanded exact singles | 423 | 853 | 55 | 913 | A visibility/surface creates `none→suggested 33`、`ambiguous→suggested 7`；但也 `suggested→ambiguous 19`。 |
| expanded singles + strict pairs | 462 | 822 | 47 | 913 | B strict overlay adds from single stage `ambiguous→suggested 33`、`weak→suggested 8`，並 `suggested→ambiguous 2`；4 disagreement cases abstain。 |

- [COMPUTED·HIGH] baseline→single speaker changes `85`，包括 `柊木→None 4`、`波多江→None 1`、`羽根田→None 5`、`ＯＬ→None 9`；沒有隱藏既有 suggested loss。
- [COMPUTED·HIGH] baseline→strict-pair speaker changes `118`；完整 status matrix / speaker map 在 output `transitions`。這是 suggestion-state comparison，沒有 unreviewed gold label，不能稱 accuracy。
- [INFERRED·MED] 可觀察到的 A portion 是 punctuation/ellipsis endpoint visibility（如 `だぞ〜」「ねえ……」`）；B portion 是 41 strict pair applications（其中 4 conflicts explicitly abstain）。它們都是值得 parent 讀 design 的 evidence，不是產品行為宣告。

## Caveats / Not Found

- 本輪沒有說「small kana 整體無用」；前輪 broad CUT / 75/36 pair 結論已標 LEGACY。精確字形有 distinct evidence，但沒有未確認候選 gold labels。
- current static `だろ/ねえ` 與 boundary-aware variants、及 longer/shorter forms，必須在單一 occurrence 去重；不把 substring 重疊當 conjunction。
- address `くん` 仍是 hearer-oriented surface；pair 的 observed speaker relation 只是在本書 confirmed quote 中的 habit evidence，不把人名轉 speaker。
- 沒有提出 user label campaign、長 benchmark、統計模型或自動寫入；所有 threshold 都是 probe experimental constants。

## Reproducibility

```bash
uv run python .trellis/tasks/09-25-apriori-coverage/research/probe_japanese_orthographic_cues.py
uv run ruff check .trellis/tasks/09-25-apriori-coverage/research/probe_japanese_orthographic_cues.py
```

最後 stdout：`FIXTURES=PASS CONFIRMED_DIRECT=771`；baseline `402/384/29/1429`；`ELAPSED_S=6.832 STATE_UNTOUCHED=True`；ruff `All checks passed!`。

- [COMPUTED·HIGH] 6.832s 包含讀取後的 21 current API baseline calls、exact-surface mining、pair mining、three transitions；fingerprint 在計時前、JSON output 在計時後。不是單 GET runtime claim。

### Related Specs

- `.trellis/spec/backend/speech-web.md` — chapter roster/read-only projection contract。
- `.trellis/spec/guides/high-entropy-review-guide.md:29-37` — 原話、否決軌跡與實錘保留。

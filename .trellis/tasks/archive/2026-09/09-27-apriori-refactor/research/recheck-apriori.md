# Recheck — apriori refactor（09-27 全改）

- **State**: `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All`
- **Method**: 逐章產品 roster 建 voice rules；全書序列規則；STATE_UNTOUCHED bytes/sha256 前後比對。
- **STATE_UNTOUCHED**: PASS（70 files）。
- **Boundary**: 本報表僅逐章 roster 口徑；舊數字基線見 `09-26-punct-boundary-classifier/research/recheck-per-chapter.md`（342/388/26/1185，pair 增益 0）。跨報表總數不可直接比對（規則已全改＋state 為活資料，例 ch4 confirmed=189/573）；stop 判定以本報表內 base-vs-pair Δ 為準。

## Per-chapter four-state counts

| Chapter | Roster | Base sug | Base amb | Base weak | Base none | Pair sug | Pair amb | Pair weak | Pair none |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2 | 8 | 3 | 0 | 0 | 4 | 3 | 0 | 0 | 4 |
| 3 | 4 | 4 | 1 | 0 | 8 | 4 | 1 | 0 | 8 |
| 4 | 6 | 7 | 10 | 0 | 45 | 7 | 10 | 0 | 45 |
| 5 | 5 | 32 | 11 | 0 | 104 | 32 | 11 | 0 | 104 |
| 6 | 4 | 14 | 11 | 0 | 65 | 14 | 11 | 0 | 65 |
| 7 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 8 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 9 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 10 | 5 | 16 | 4 | 0 | 47 | 16 | 4 | 0 | 47 |
| 11 | 5 | 25 | 65 | 0 | 157 | 25 | 65 | 0 | 157 |
| 12 | 8 | 37 | 105 | 10 | 69 | 37 | 105 | 10 | 69 |
| 13 | 8 | 62 | 57 | 7 | 165 | 62 | 57 | 7 | 165 |
| 14 | 7 | 58 | 44 | 2 | 182 | 58 | 44 | 2 | 182 |
| 15 | 6 | 19 | 16 | 2 | 77 | 19 | 16 | 2 | 77 |
| 16 | 6 | 21 | 0 | 0 | 22 | 21 | 0 | 0 | 22 |
| 17 | 6 | 13 | 15 | 0 | 38 | 13 | 15 | 0 | 38 |
| 18 | 5 | 32 | 24 | 3 | 67 | 32 | 24 | 3 | 67 |
| 19 | 4 | 33 | 6 | 0 | 75 | 33 | 6 | 0 | 75 |
| 20 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Whole-book transitions

| State | Base | Pair | Δ |
|---|---|---|---|
| suggested | 376 | 376 | +0 |
| ambiguous | 369 | 369 | +0 |
| weak | 24 | 24 | +0 |
| none | 1125 | 1125 | +0 |

| Transition | Count |
|---|---|
| suggested → suggested | 376 |
| ambiguous → ambiguous | 369 |
| weak → weak | 24 |
| none → none | 1125 |

## Per-speaker gains

| Speaker | New suggested |
|---|---|
| None | +0 |

- Total suggested gains: **+0**; losses: **0**.
- Stop: pair 家族維持 stop（增益≈0）。

## Ordered rules old-vs-new

- legacy keys: 9; new keys: 9; kept: 9; dropped: 0; added: 0; anchor/speaker drift: 0.
- 新舊 key 完全一致。
- kept anchors 全一致。

## Habitual convergence

- decisive multi-anchor rules: 69
- ベラベラ族 keys (4): ['「ベラベラベラベ', 'ベラベラベラベラ', 'ラベラベラベラ」', 'ラベラベラベラベ']
  - [('「ベラベラベラベ', ['ch4:172', 'ch4:176', 'ch4:177', 'ch4:178', 'ch4:187', 'ch4:188', 'ch4:194', 'ch4:195']), ('ベラベラベラベラ', ['ch4:172', 'ch4:173', 'ch4:176', 'ch4:177', 'ch4:178', 'ch4:186', 'ch4:187', 'ch4:188', 'ch4:194', 'ch4:195']), ('ラベラベラベラ」', ['ch4:172', 'ch4:173', 'ch4:176', 'ch4:177', 'ch4:178', 'ch4:186', 'ch4:187', 'ch4:188', 'ch4:194', 'ch4:195'])]
- ジャパニーズ keys (3): [' ジャパニーズボ', '! ジャパニーズ', 'ジャパニーズボー']
  - [(' ジャパニーズボ', ['ch4:171', 'ch4:193']), ('! ジャパニーズ', ['ch4:171', 'ch4:193']), ('ジャパニーズボー', ['ch4:171', 'ch4:193'])]

## 收斂評估（誠實記錄，未達 PRD「單一」字面）

- 舊行為：同段 68 次 occurrence 計數灌榜（前 12 全被同族佔據），`ジャパニーズ`（2 distinct 段）被擠出。
- 新行為：distinct 支持排序＋同支持子串剪枝後，ベラベラ族剩 4 maximal 8-gram（支持 8–10 段），`ジャパニーズ` 3 變體入選（支持 2 段，不再被擠出）。
- 未收斂為單一的原因 `[COMPUTED]`：n-gram 窗上限 8 字，68 字連續重複的不同 8 字窗口支持度不全等（8 vs 10 段），同支持剪枝無法合併；引號邊界字（`「`/`」`）另產 2 變體。
- 後續選項（本次不做）：A) 接受 4-maximal 為收斂（去冗目標已達：不再灌榜）；B) 追加工：引號剝離＋可變長 maximal-repeat 挖掘。待主上拍板。
- **決策（09-27）：主上選 A——接受 4-maximal 為收斂，本任務結案。**

## Command

```bash
uv run python .trellis/tasks/09-27-apriori-refactor/research/probe_apriori.py
```

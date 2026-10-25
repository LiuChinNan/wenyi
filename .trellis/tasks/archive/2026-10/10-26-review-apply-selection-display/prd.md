# review-apply 交互增强：Review 来源可选/可合并 + 选号行信息密度

## Goal

双目标（2026-10-26 主上两连裁示合成）：

1. **来源层**：砍掉「默认只取最新 completed review」——来源变成**交互选择菜单**
   （可单选/多选 `parse_selection` 同语法，`a`=全部合并）；无交互时
   `--all`＝非交互合并全部 viable review。
2. **行信息密度**：选号行从「旧文截 40 字」升级为
   `原文（日文全行）＋舊譯全文＋新譯全文＋审校理由行`，不离开终端即可判断。

## 背景（已核实）

- 现状（commit e9aacff）：`ReviewApplyService._load_review` 预设永远取
  `_iter_review_results_newest` 第一个 completed；CLI `_select` 行只印
  `[n] ch.. seg.. 旧40字 → 新全文`，无原文无理由。
- 真书实证：验收用的 ch2 重审产出 3 笔；主上跑默认入口只见了那 3 笔，
  无法主动选择/合并其他 review 的 changes。
- 数据源充足：`reviews/<id>/result.json` 的 `issues[]`（public 版）带
  `issue_key/chapter/index/type/detail/suggestion`；`changes[].issue_keys`
  可 join；`err` 章对象就在 service 手里，原文 `segment.source`（或 `eff`）
  直接可得。

## Requirements

### 来源层（R1-R4）

- **R1（review 菜单）**：无 `--review-id` 且非 `--all` → 交互列出全部
  **viable** completed review：`[n] review-<stamp>  scope  termination
  問題K 建議M`；提示 `选号（如 1 / 1,2 / a=全部合并 / r=取消）：`。
  viable ⇔ `status=completed` 且 `content_digests.context == 当前正文 digest`
  （新鮮度閘上移至候选层；被剔者列名字+原因，不进入菜单）。
- **R2（合并语义）**：多选时逐 review 抽 `changes` 求并；同 `(chapter,index)`
  suggested 相同 → 折叠（来源计数）；不同 → **较新 review 覆盖**，summary 记
  `superseded_count`。任一选中集 ctx digest 互不一致 → 整体 ValueError 拒绝
  （fail-closed，半套禁止）。
- **R3（单源直通）**：`--review-id X` → 跳过 review 菜单，行为同现状单源
  （rows 菜单照走）；`--all` → 合并全部 viable、免两轮交互（显式申请）。
  `--review-id` 与 `--all` 互斥 → 拒绝。
- **R4（r 语义统一）**：review 菜单层 `r`/回车＝取消 → 零写入零目录（目录
  仍只在行选完成后创建——继承 e9aacff 契约）。

### 行显示层（R5-R7）

- **R5（rows enrichment）**：service 在 rows 上补
  `source`（`segment.eff`，即 R1 显示口径）与
  `reasons[] = [{type, detail, suggestion}]`（join 各源 review 的
  public issues，按 issue_key 匹配；缺失 key 安静跳过不打印）。
- **R6（CLI 显示）**：每行 =
  `[n] ch2 seg63 來自 review-<stamp>（mistranslation×1）` +
  `原文：` / `舊譯：` / `新譯：`（全文，Rich 自动折行） +
  `理由：detail；建議：suggestion`；全部文本经 `Rich Text` 对象渲染
  （防 markup 注入，继承 P2-9）。
- **R7（summary）**：result.json `summary` 增
  `source_reviews: [id...] / superseded_count / excluded_reviews: [{name,
  reason}]`；其余字段与 `applied[]` 契约不变（e9aacff 不回归）。

## Acceptance Criteria

- [ ] AC1：交互入口见 review 菜单（含 viable/stale 分隔与剔除理由）；
  选 `1` 吃单源、`1,2` 合并、`a` 全部合并；`r` → 无 apply 目录。
- [ ] AC2：合并冲突折叠——fixture 造两个 review 同位置 suggested 相同/不同
  各一例：相同折叠一行、不同 newer 胜 + `superseded_count=1`。
- [ ] AC3：选中集 ctx 不一致 → ValueError、零写入。
- [ ] AC4：合并后 changes 为空 → ValueError，不建目录。
- [ ] AC5：行显示含 原文/舊譯/新譯/理由 四要素；缺 issue_key 安静跳过。
- [ ] AC6：`--review-id` 与 `--all` 不再走"最新"路径；互斥校验生效。
- [ ] AC7：e9aacff 现有 23 tests 全绿不回归；新增决定性测试覆盖 AC1-AC6。
- [ ] AC8：真书演練——对实书跑合并入口（含 ch2 重审那 3 笔 + 任一其他
  viable source），确认菜单/行显示/落盘正常。

## Out of Scope

- Web 面板挑选 UI、translate 一键自动 apply（原 PRD 已裁 out）。
- 不修改 review/qa 命令本体。
- 不做跨 review "部分位置取捨" 人工 per-row 调停（自动 newer-win 明示即可）。

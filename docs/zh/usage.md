# 使用指南

[English](../usage.md)

## 安装与运行

从源码运行需要 Python 3.10+ 与 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync
export DEEPSEEK_API_KEY=sk-...
uv run trans-novel --version
uv run trans-novel translate book.epub
```

显示的版本号由仓库 Git 标签自动生成：标签构建显示正式版本，开发构建还会包含距标签的提交数与提交哈希。

每次启动程序都会检查当前目录的 `config.yaml`；文件不存在时会创建一份带注释的默认配置。开始正式翻译前请检查模型配置。

## Windows

Windows Release 提供 `wenyi-windows-x64.zip`，运行前请使用
`SHA256SUMS.txt` 校验文件。

使用打包版 `wenyi.exe` 时，在 PowerShell 中设置 API Key：

```powershell
# 仅当前窗口有效
$env:DEEPSEEK_API_KEY = "sk-..."
.\wenyi.exe translate .\book.epub
```

要永久保存环境变量，执行下列命令后重新打开 PowerShell：

```powershell
setx DEEPSEEK_API_KEY "sk-..."
```

也可把 `language.source` 设为已知的语言代码，避免调用模型自动识别源语言。

## Linux

Release 提供 `wenyi-linux-x64.tar.gz` 和 `wenyi-linux-arm64.tar.gz`。请下载与
处理器架构匹配的压缩包，使用 `SHA256SUMS.txt` 校验后执行：

```bash
tar -xzf wenyi-linux-arm64.tar.gz  # x64 系统请改用 wenyi-linux-x64.tar.gz
chmod +x wenyi
export DEEPSEEK_API_KEY=sk-...
./wenyi translate book.epub
```

## macOS

Release 分别提供适用于 Apple Silicon 的 `wenyi-macos-arm64.tar.gz` 和适用于
Intel Mac 的 `wenyi-macos-x64.tar.gz` 终端程序。下载与处理器匹配的压缩包，先用
`SHA256SUMS.txt` 核对文件，再执行：

```bash
tar -xzf wenyi-macos-arm64.tar.gz  # Intel Mac 请改用 wenyi-macos-x64.tar.gz
chmod +x wenyi
export DEEPSEEK_API_KEY=sk-...
./wenyi translate book.epub
```

这些命令行程序由 PyInstaller 做 ad-hoc 签名，但没有使用 Apple 开发者证书完成
notarization。macOS 仍可能隔离下载的程序；确认校验和无误后，如系统提示拦截，
可在 **系统设置 → 隐私与安全性** 中批准运行。

## 输入与输出

- 输入格式：EPUB、FB2、TXT、Markdown、HTML、PDF。
- 默认输出：源文件所在目录 `output/` 中的单语版 `<书名>.zh.epub`；双语版 `<书名>.zh-bi.epub` 需按需开启。
- `--format txt|html|markdown|pdf`：改为导出指定格式；所有输入默认仍生成 EPUB。
- EPUB 输入会尽量按原 XHTML 模板回填译文，保留样式、图片、目录和锚点。
- 双语版按段展示译文与原文，原文默认淡化；设置 `output.bilingual_preserve_source_style: true` 可改为继承书籍正文样式。排列顺序由 `output.bilingual_order` 控制。
- EPUB 默认在书末附加“关于此翻译”说明，可通过 `output.about_page: false` 关闭。
- 状态文件位于 `state/`，包含章节中间结果、术语 SQLite 库和报告。

### 实验性 PDF 支持

PDF 输入和 PDF 导出目前均属于实验性支持。

#### PDF 输入

首次读取 PDF 需设置 `MINERU_API_KEY`：

```bash
export MINERU_API_KEY=...
uv run trans-novel translate book.pdf
```

MinerU 转换生成的 HTML 会保存到 `state/<书名>/source/converted.html`。
后续运行会直接复用该文件，也可人工修正后再续跑。

#### PDF 导出

默认 PDF 引擎为 WeasyPrint。安装对应的可选依赖后，无需指定
`--pdf-engine`：

```bash
uv sync --extra pdf-output
uv run trans-novel assemble book.html --format pdf
```

如需不依赖系统排版库的跨平台轻量引擎，可使用 `fpdf2`：

```bash
uv sync --extra pdf-output-lite
uv run trans-novel assemble book.html --format pdf --pdf-engine fpdf2
```

`fpdf2` 可处理基础排版和图片，但只支持有限的 HTML/CSS；与文字混排的图片
会作为独立区块输出。它会查找系统中的中文字体；如果未找到，请用
`TRANS_NOVEL_PDF_FONT` 指定 TTF、OTF 或 TTC 字体文件。此方案也适用于
Windows。

## 常用命令

```bash
# 一键完整翻译、只翻指定章节，或只准备而不翻译
uv run trans-novel translate book.epub
uv run trans-novel translate book.epub --chapter 3
uv run trans-novel translate book.epub --format txt
uv run trans-novel prepare book.epub
uv run trans-novel translate book.pdf

# 覆盖配置中的最终审校、内联润色与一致性 QA 开关
uv run trans-novel translate book.epub --review --polish --qa
uv run trans-novel translate book.epub --no-review --no-polish --no-qa

# 同时生成单语和双语版 / 仅生成双语版
uv run trans-novel translate book.epub --bilingual
uv run trans-novel translate book.epub --no-mono --bilingual
```

`prepare` 会解析书籍、识别语言、生成风格指南和初始术语表，并完成配置中启用的全书预扫，但不翻译任何正文。之后对同一源文件运行 `translate`，即可复用状态继续翻译。

## 中断与续跑

已完成的批次会写入状态目录。中断后使用同一个源文件执行：

```bash
uv run trans-novel translate book.epub
uv run trans-novel status book.epub
```

已完成的翻译批次不会自动重跑。Review 不同：每次执行 `review` 都会全量重审完整
译文（或配合 `--chapter N` 只审指定章节），并创建新的时间戳只读审校目录。若上次
审校后正文被改动（例如执行过 `polish`），CLI 会依据 content digest 判断旧审校已
过期并提示。只有需要从头翻译时才应使用新的状态目录或清理对应状态。

## 独立阶段与术语管理

```bash
uv run trans-novel review book.epub
uv run trans-novel review book.epub --chapter 3
uv run trans-novel polish book.epub --chapter 3
uv run trans-novel polish book.epub --chapter 3 --mode expand
uv run trans-novel polish book.epub --chapter 3 --mode drill
uv run trans-novel glossary list book.epub
uv run trans-novel glossary conflicts book.epub
uv run trans-novel glossary resolve book.epub "原文术语" "指定译名"
uv run trans-novel qa book.epub
uv run trans-novel report book.epub
uv run trans-novel assemble book.epub
uv run trans-novel understand book.epub
uv run trans-novel understand book.epub --chapters 2,3
uv run trans-novel understand book.epub --no-dialog --no-reduce
```

`review` 会使用最终术语库检查完整译文。原有 Reviewer 提示词先并发检查连续
文本块；候选问题随后可进入有界取证循环，互相矛盾的跨块一致性建议还可获得
终局建议。确认的问题可以生成仅限本次运行的完整单段影子替换；同轮 Fixer 都读取
同一份不可变快照，下一轮全书 Review 不接收旧问题说明，只盲审更新后的影子译文。
这些替换不会写入 manifest、章节 JSON 或术语库。每次运行会把面向用户的统一
`result.json`、本次模型用量、事件和内部逐轮记录写入
`state/<书名>/reviews/review-<时间戳>/`。同一份用量增量还会且只会计入一次
本书累计 `usage.json`；`report.json` 只保存简短的只读审校摘要。

`review --chapter N` 把工作项限定到第 N 章，但证据索引仍覆盖全书，跨章术语与
上下文照常可用。每次运行记录 `scope: {"chapter": N}`，并在
`content_digests.subject` 保存被审章节摘要、在 `content_digests.context` 保存全书
摘要。若上次审校后正文被改动（例如执行过 `polish`），subject digest 不再匹配，CLI
会提示证据过期。

独立 `polish` 命令会带 before/after 快照把译文写回一章状态。它一次只处理一章（`--chapter N`），
并保持段拓扑不变——段数、index、anchor、source 全部不动，只改写每个段的
`target` 文字。三种模式共用同一个等长契约：`polish`（默认）在不改原意的前提下
提升文学性流畅度；`expand` 在段内用换行分隔的新段补充概念与细节（成稿 EPUB 中
渲染为 `<br>`）；`drill` 剃刀式收紧冗余与过度概念，但不删段。每次运行前会把整章
快照写入 `state/<书名>/polishes/polish-<时间戳>/before/`（回滚源），并记录
after 快照与 content digest。模型输出未通过校验时错误上抛、run 标记 failed，
正文不会写入。

`qa` 和 `report` 默认只汇总问题，不会修改正文；`assemble` 可在不重新调用模型
的情况下重新导出已有译文。

`understand` 跑全书理解管线，分三步：`extract`（逐章证据：digest + 章分析）、
`dialog`（说话人归属预填）、`reduce`（canonical + bible + 术语库 + 全书概览归并）。
默认三步全开；`--no-extract` / `--no-dialog` / `--no-reduce` 可单跑子集
（三步全关为 usage error）。`--chapters 2,3` 把重跑限定到指定章。有 X-NER
标注时（`apply-nlp` 已渲染 `source_annotated`），LLM 输入消费标注文本；
`apply-nlp` 更新后重跑自动重投受影响章（无 `--force`）。

## 審校 Workbench Web UI（`web`）

```bash
corepack pnpm@9.15.4 --dir frontend install
corepack pnpm@9.15.4 --dir frontend build
uv run trans-novel web book.epub
uv run trans-novel web book.epub --no-browser
```

- 前端只需首次构建一次；`web` 只服务 `trans_novel/web_static/` 下已构建
  资产，不会隐式执行 Node 构建。缺 `index.html` 时直接失败并给出上述构建指引。
- 服务仅绑定 `127.0.0.1`，成功监听后才打开浏览器，只展示源文件推导出的单本书。
  按 Ctrl+C 停止。
- 对话列表在自有滚动面板内展示，审校 marker 栏吸顶；上/下一待审把目标段滚到
  面板顶部并聚焦其说话人控件。说话人下拉列出本章 X-NER roster 全名（`target`，
  仅撞名时显示 `target (source)` 消歧），保存恒为 canonical `source`。
- 仅已有 attribution state（`meta` 含 `speaker`/`conf`/`status` 任一键）的段可编辑；
  无 state 旁白只读。改动均为本地草稿，点「保存全部」后才经既有 `RunStore` 契约
  写回（`save_chapter` + `speech_fix` 事件，`provenance="human"`、`channel="web"`）。

## NLP 標注命令

这些命令管理 HanLP 的 token/POS/NER sidecar 与手动 NLP 词典。它们写入
`corrections.json`、`nlp_dict.manual.json`、`ner_candidates.csv`，从不修改正文译文。

```bash
uv run trans-novel prepare-nlp book.epub
uv run trans-novel prepare-nlp book.epub --apply
uv run trans-novel review-nlp book.epub --chapter 3
uv run trans-novel nlp-fix fix book.epub "羽根田" --idx 4/199/12 --type PERSON
uv run trans-novel lexicon book.epub --side new --kind entities
uv run trans-novel apply-nlp book.epub
uv run trans-novel nlp-util book.epub --grep "羽根田"
```

- `prepare-nlp` — 用 HanLP 標注源文後，以 LLM 全書修正 POS/NER 並寫入
  `corrections.json`（sidecar 保持唯讀、不覆寫）。選項：`--confidence`（覆蓋
  `config.nlp.confidence_upper`）、`--force`（強制重跑 refine）、`--apply`（A2 增量
  重標：只重標 manual dict surface 命中章 + 套用 `dict_tags`，不跑 LLM refine）。
- `review-nlp` — 在範圍內以 LLM 審校 POS/NER 標注（只寫 `corrections.json`，不碰
  sidecar/chapters）。選項：`--chapter N`、`--sentence ch{N}:text{M}:seg{K}`、
  `--paragraph`（章內段落塊）、`--confidence`、`--show-low`（列低 confidence 修正，
  不跑 LLM）、`--force`。
- `nlp-fix fix` — 人治閉環核心（grep 選號或 `--idx` 單錨點；NER label 由 glossary
  `--type`/`--subtype` 派生）。寫 glossary DB + manual dict + `ner_candidates.csv`
  （reviewed=true），並重渲染 `source_annotated`。`nlp-fix` 整組免 LLM API key 檢查
  （export/import/fix 皆無 LLM 呼叫）。完整參數表見下方 glossary 人治閉環段。
- `lexicon` — 列全書 `lexical_evidence` 四組（entities/nouns × new/reviewed），純唯讀。
  選項：`--side new|reviewed`（必填）、`--kind nouns|entities|all`（缺省 all）；
  `--side new` 另寫 `ner_candidates.csv` 待辦清單（reviewed=false 行）。
- `apply-nlp` — 把 reviewed NER 渲染進 `chapter.json` 的 `source_annotated`（source
  字串 replace，不覆寫 source）。選項：`--chapter N`（缺省全書）。全面重寫語意：
  有命中的段渲染 `<X-NER type=... extra=... alias-to=...>surface</X-NER>`，其餘段清空
  `source_annotated`。
- `nlp-util` — 全文檢索 / POS 篩選 NLP 標注（純唯讀，不寫任何檔案）。選項：
  `--grep <子字串>`（可跨 tok 邊界；與 `--pos` 互斥）、`--before N` / `--after M`
  （命中點前後上下文，缺省 2）、`--chapter N`（限章）、`--pos <tag>`（可重複=OR、
  case-insensitive）、`--skip-reviewed`（`--grep` 專用，跳過已審核段）。

## 術語庫管理命令

```bash
uv run trans-novel glossary set book.epub "term" --field target --value "译名"
uv run trans-novel glossary-set book.epub "term" "译名"
uv run trans-novel glossary-refine book.epub "term" --apply
uv run trans-novel glossary-review book.epub
uv run trans-novel glossary-review book.epub --apply
uv run trans-novel glossary-keep book.epub "termA" "termB"
uv run trans-novel glossary-merge book.epub --apply
uv run trans-novel glossary pick-names book.epub
uv run trans-novel glossary pick-names book.epub --apply
```

- `glossary set` — 人工顯式覆寫術語欄位（target/reading/type/gender/note）。
  選項：`--field` + `--value`，或 gender 快捷 `--female`/`--male`/`--unknown`
  （三者互斥，且不可與 `--field`/`--value` 並存）。
- `glossary refine`（子命令）— 用 LLM 深度研究術語並把建議回寫術語庫（沿用衝突機制）。
  選項：`--source`（缺省列未決衝突供挑選）、`--target`（預填譯名）、`--yes`（跳過確認）。
- `glossary-set`（頂層命令）— 手動直接設定術語 target（過語言對規則校驗，失敗報錯不寫）；
  空 target 建 `source_only` 條目。
- `glossary-refine`（頂層命令）— 用 LLM 重譯單條術語 target（`--dry-run` 預設只顯示
  舊→新提案、`--apply` 才寫入）。
- `glossary-review` — 審校術語庫噪音：零 LLM 規則引擎判定 keep/noise（dry-run 寫報告
  不改庫；`--apply` 停用 noise 條目 + 拆分括號污染源 + 過濾死條目）。選項：`--apply`、
  `--batch-size`（缺省 100）。
- `glossary-keep` — 人工白名單標記（純 DB 操作）：`glossary-keep INPUT <source>...
  [--remove]`；標記後 `glossary-review` 自動無條件判 keep。
- `glossary-merge` — 合併同實體重述術語：零 LLM 預分組 + LLM 裁決 canonical；dry-run
  寫報告，`--apply` 吸收成員並停用。選項：`--apply`、`--batch-size`。
- `glossary pick-names` — 用聯網人名研究重裁 PERSON 譯名（意義優先於讀音，遵 zh-TW
  慣例），不重譯，零 LLM。預設 dry-run 只出報告不寫術語庫；唯一選項是 `--apply`，
  經 `validate_term_claim` 收斂（既有 ok 分歧記 conflict，manual 條目跳過）。

## canonical 映射命令

```bash
uv run trans-novel canonical list book.epub
uv run trans-novel canonical edit book.epub "羽根田" --canonical "羽根田ゼミ" --type term
```

- `canonical list` — 列 canonical 映射與衝突（術語 SSOT 為 `glossary.db`，`canonical.json` 僅為 merge 日誌；角色身份以 `analysis.json` 為 SSOT）。
- `canonical edit` — 把 source 改掛到指定 canonical 名（manual:true，觸發重 merge）。角色身份修正請用 `nlp-fix fix`（`--canonical` / `--alias-to`）。
  選項：`--canonical`（目標名，必填）、`--alias`（可重複）、`--type character|term|auto`（缺省 auto）。

## 角色身份命令（analysis.json SSOT）

角色身份（master / aliases / manual / pragmatics）以 `analysis.json` 為唯一權威來源
（角色 SSOT）；術語 SSOT 為 `glossary.db`；`canonical.json` 僅為 merge 日誌
（非 SSOT，不作為角色身份權威）。角色身份修正走 `nlp-fix fix`（`--canonical` /
`--alias-to`），無獨立 `character edit` 入口。

```bash
uv run trans-novel character merge book.epub
```

- `character merge` — 重跑角色/術語終局歸併（reduce），刷新 `analysis.json` 角色聖經。
  僅跑 reduce（`extract`/`dialog` 關），不重跑逐章提取與對話預填。

`character` 整組免 LLM API key 檢查（`merge` 跑 LLM reduce 時才需 key）。

## 術語庫人治閉環命令（manual review loop）

Pipe_p1 後逐 term 人審的 5 步閉環。域鐵律：glossary=term 級、nlp=occurrence 級。

```bash
# 1. 全量置未審（keep=0）
uv run trans-novel glossary mark-nonreviewed book.epub

# 2. 匯出術語候選 CSV（uniqued，14 欄 + idx + grep_count）
uv run trans-novel glossary export book.epub

# 3. 單 term 人審：grep 列 occurrence → 選號 → 寫全鏈路
uv run trans-novel nlp grep book.epub "大海渡" --skip-reviewed
uv run trans-novel nlp-fix fix book.epub "大海渡" --alias-to "大海渡幸代" --female
#    互動選號：stdin 輸入選集（1,2,3,5 / a=全選 / r=全拒）
#    單錨點：uv run trans-novel nlp-fix fix book.epub "大海渡" --idx 0/12/3
#    只寫 term 不標源文：--no-grep；批量全選：--all

# 4. 未審 term 退休（keep=0 → status=retired 軟刪）
uv run trans-novel glossary retire book.epub

# 5. reviewed 檔往返（同書重套 / 異書 merge）
uv run trans-novel nlp-fix export book.epub
uv run trans-novel nlp-fix import book.epub
uv run trans-novel nlp-fix import other.epub --candidate --from pack.csv
# 舊 glossary import 為棄用 shim（行為不變），新流程用 nlp-fix
```

- `glossary mark-nonreviewed` — 將 glossary.db 全量 `keep=0`（閉環第一步，重置所有條目為未審）。
- `glossary export` — 匯出 `glossary_candidates.csv`：每 surface 一行（NFKC+casefold 去重），
  14 欄 `term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep`
   + `idx`（occurrence 錨點清單 `ch:seg:occ` 以 `;` 連接，供 import 重套）
   + `grep_count`（term 在全書 source 中的總出現次數，預設降序排列）。
   glossary.db 為優先源，analysis 僅補空缺欄。
- `nlp grep` — 唯讀預覽 term 在全書的 occurrence 位點（occurrence 級，`--skip-reviewed`
  跳已審、`--all` 列全部）。純只讀，不寫任何檔案。
- `nlp-fix fix <input> <term>` — 人治閉環核心（one command to rule them all）。
  - **位置參數**：`<input>`（已建翻譯狀態的源檔，如 `book.epub`）、`<term>`（術語原文 source PK）。
  - **完整選項**（皆選填，partial override：提供才覆蓋 DB 原值，未提供保留原值）：

    | 選項 | 說明 |
    |---|---|
    | `--type <26類白名單>` | 術語類型 |
    | `--subtype <str>` | 受控子類型（自由字串） |
    | `--note <text>` | 術語說明 |
    | `--gender 男\|女\|未知` | 性別 |
    | `--female` / `--male` / `--unknown` | 性別快捷（與 `--gender` 互斥，`--gender` 優先） |
    | `--extra <text>` | 補充註解（寫入 `<X-NER extra>`，自由文本） |
    | `--alias-to <canonical>` | 指向的 master 名（觸發 alias 雙寫：glossary.db 受信源 + 角色寫 `analysis.json`／術語寫 `canonical.json`） |
     | `--canonical` | 把本 term 自為 master（角色寫 `analysis.json`／術語寫 `canonical.json`，manual=true；與 `--alias-to` 互斥）。
        若 term 已是別的 master 的 alias，`--canonical` 會將其**提升為 master**（旋轉）：
        舊 master 降為 alias，其其餘 aliases 搬過來。 |
    | `--target <譯法>` | 提供則覆蓋 DB 原 target |
    | `--reading <讀音>` | 提供則覆蓋 DB 原 reading |
    | `--aliases <a,b\|>` | 別名（逗號/、\| 分隔，提供則覆蓋 DB 原 aliases） |
    | `--status <str>` | 提供則覆蓋 DB 原 status |
    | `--provenance <str>` | 來源標記（預設 human） |
    | `--idx <ch>/<seg>/<occ>` | 單錨點模式（跳過 grep 直接標單處；錨點須存在於 NLP sidecar，否則 `Exit 2`） |
    | `--all` | 非交互批量：全選所有未審 occurrence（等價選號 `a`） |
    | `--no-grep` | 跳過 occurrence 選號（只寫術語欄位，不標注源文） |
    | `--no-db` | 跳過 glossary DB 寫入（不建 Store／不 upsert／不 set_keep／不 DB alias merge），但仍經 `validate_pack_row` 校驗欄位；
       `TERM` 必填（空 term 經 validator 回 `missing_term` → Exit 2）；未綁 anchor 的 term claim 存 `nlp_dict.manual.json.no_db_terms`；已綁 anchor 的存 NER entry（`no_db=true`）+
       reviewed CSV + 批末 rerender；`--all` 超 cap 200 停止並提示分批 `--idx`。`nlp-fix` 整組免 LLM API key。 |

  - **互動選號**（非 `--all`/`--no-grep` 時）：stdin 輸入 `1,2 3-5` / `a`=全選 / `r`=全拒。
  - **流程**：grep 選號 → `validate_term_claim(writer="manual")` → `upsert_term(manual=True)`
    （顯式覆寫，不走 extractor 衝突保護）+ `set_keep(1)` + alias 雙寫 → 僅選集寫 manual dict
    + `ner_candidates.csv` → apply-nlp 全量重寫 `source_annotated`（冪等）。
    > **Gotcha**：`--alias-to` **空值**（`--alias-to ''`）是 **no-op**——空串在 `fix_all` 被 `if alias_to:`
    > 跳過，不寫 glossary.db 也不寫 canonical.json／analysis.json（輸出 `canonical=False`）。`--alias-to` 語意是
    > 「本 term 是某 master 的別名」，不是「本 term 升為 master」。
    > **非空** `--alias-to <master>` 觸發**雙寫**：同時寫 glossary.db `aliases` 列（`merge_absorb` 受信源）
    > + 角色寫 `analysis.json`（`character_identity` 嚴格閘：master 須已註冊）／術語寫 `canonical.json`
    > （`build_canonical_update` 驗證先於 DB 寫入，避免半寫）。
     > 要讓某 term 成為 master：用 `nlp-fix fix <book> <term> --canonical` 註冊
     > （角色進 `analysis.json`、術語進 `canonical.json`，manual:true）；
     > 之後其他 term 用 `--alias-to <master>` 才會 `canonical=True`。
     > `--canonical` 與 `--alias-to` 互斥（同時提供 → Exit 2）。
     > 重置別名的 master：角色用 `nlp-fix fix <book> <alias> --alias-to <新master>`（寫 `analysis.json`）；
     > 術語用 `canonical edit <book> <alias> --canonical <新master>`（寫 `canonical.json`）；
     > 脫離變獨立 master：`nlp-fix fix <book> <alias> --canonical`／`canonical edit <book> <alias> --canonical <alias>`。
     > **plain-fix**：`nlp-fix fix <book> <term>`（無 `--canonical` 也無 `--alias-to`）
     > 允許直接編輯 alias 行字段（target/type/note/gender 等）；身份關係（master/alias）
     > 不變。身份變更仍用 `--canonical`（旋轉提升）或 `--alias-to`（掛靠）。
     > **旋轉（promotion）**：`--canonical` 且 term 已是別 master 的 alias → 旋轉：
     > term 成為新 master，舊 master 降為 alias，舊 master 的其餘 aliases 搬過來。
- `glossary retire` — 把 `keep=0` 剩餘全 `retire_term` 軟刪（`status=retired`）；全拒 term 亦退。
- `glossary import` — reviewed CSV 往返（**已棄用 shim**，建議改用 `nlp-fix import`）：
  - 同書（無 `--to-candidate`）：逐行 `validate_term_claim(manual)` → `upsert_term` +
    `set_keep`；`idx` 非空 → 重套 NER + apply-nlp（reentrant）。
  - `--to-candidate`：合併進目標書 `glossary_candidates.csv`（seed worklist），不碰 db/annotation。
- `nlp-fix export <book>` — 匯出同書 nlp-fix 包 `nlp_fix_pack.csv`（含 `idx` occurrence），
  與 `glossary_candidates.csv` 同 15 欄 schema（含 `no_db` 欄）；供跨 session / prompt 更新後回放。
  `no_db=1` rows：未綁 anchor 者 `idx=""`（claim only），已綁 anchor 者 `idx` 有值（NER entry）。
  **預設只匯出已審 term**：排除 `status=retired` 的 db 條目，以及 analysis 中無審查信號（target 空 且
  status 空 且 keep≠1）的純未審原始抽取；`no_db` 手動聲明視為已審、始終保留。加 `--all` 才含全量
  （含 retired + 未審 analysis）。依賴舊全量 pack 的腳本需顯式加 `--all`。
- `nlp-fix import <book> [--from <csv>]` — 同書回放：逐 row 判 `no_db` 欄位：
  - `no_db` 空/0 → normal row：upsert glossary.db + 按 `idx` 重套 NER（reentrant，冪等 double-import 不變）。
    **冪等細節**：row 的 term 已存在 db → 跳過 `validate_term_claim` 直接 `upsert_term`（即便
    FOREIGN_LANG 缺 `原語:` 也照常回放，不漲 `skipped`）；不存在才走完整 `validate_term_claim(writer="manual")`。
  - `no_db=1` → no-DB row：不建 Store，只保存 claim（`no_db_terms` 或 NER entry `no_db=true`）；
    有效 `idx` 則 materialize manual NER + reviewed CSV 並於批末 rerender；無 `idx` 僅 backup claim。
  - Collision：同 occurrence 同時有 normal 與 no-DB row 時，DB-backed wins（與 import 順序無關）。
  - 回報處理計數：upserted / ner_applied / no_db_claims / collisions / skipped。
   `--from` 默認 `<run_dir>/nlp_fix_pack.csv`。
    - **角色身份以 `analysis.json` 為 SSOT**：PERSON/CHARACTER alias/master 回放效果寫入
      `analysis.json`；術語 canonical 仍寫 `canonical.json`（術語 SSOT 為 `glossary.db`）。
      `canonical.json` 僅為 merge 日誌，不作為角色身份權威。
- `nlp-fix import <book> --candidate [--from <csv>]` — 跨書模式：丟棄 occurrence（忽略
  `idx`/`grep_count`），只把 term 斷言合併進目標書 `glossary_candidates.csv`（14 欄寫回含 `no_db`，
  不開 Store、不碰 db/annotation/manual_dict）。

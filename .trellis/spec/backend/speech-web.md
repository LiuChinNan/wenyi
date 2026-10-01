# Speech Web：本机说话人审校契约

## 1. Scope / Trigger

`web` 把既有单书 `speech fix` 人工归属工作流与 glossary 逐词审查投影为 localhost Web UI（Workbench：dialog + glossary 双面板）。它读取 `RunStore` 状态，修改章节段落的 `meta.speaker/conf/status`，并写入 glossary DB（`glossary.db` SSOT：术语 fix/keep/NER 重套）；浏览器草稿、筛选和审校进度均为前端易失状态，禁止新增 state 文件、session 或 CORS（glossary 写入走既有 `glossary.db`，非新增 DB）。

## 2. Signatures

```text
uv run trans-novel web <source-file> [--host 127.0.0.1] [--port 4569] [--no-browser]

GET  /api/v1/book
GET  /api/v1/chapters/{chapter}
POST /api/v1/chapters/{chapter}/speaker-batch
```

- CLI 必须复用 `_runstore_for()`；`web` 是无 LLM 本机命令，需在 API credential check 中豁免。
- `start_speech_web(store, static_dir, port, host="127.0.0.1", open_browser)`；默认仍只 bind `127.0.0.1`（2026-09-20 定案：API 无鉴权可写库，默认对外即局域网任意设备可写）；`--host 0.0.0.0` opt-in 对外（含 Tailscale `100.*` 网卡，无需专属 socket 逻辑），此时默认不开浏览器并打印 LAN/Tailscale 候选 URL + 安全警告；成功 bind 后才可打开浏览器。
- Vite 前端产物位于 `trans_novel/web_static/`；启动前必须有 `index.html`，否则不监听并提示 `pnpm install && pnpm build`。
- 构建产物不入库（`.gitignore: trans_novel/web_static/`）：git clone 后必须先 `pnpm --dir frontend build`，wheel/sdist 才含 UI；`git rm --cached` 已清旧跟踪产物，工作区文件保留供本地运行。

## 3. Contracts

### 章节读取

`GET /api/v1/chapters/{chapter}` 返回原顺序完整 segments（含旁白）的 `index/source/target/kind/meta`、章节 roster、`review_counts` 与 `revision`。

- roster 必须复用 `select_chapter_characters()`，但 GET 注入无副作用 event sink：fallback/passthrough 绝不能写 `events.jsonl`。
- roster 显示字段可包含 `source/target/aliases/reading/gender/pragmatics`；前端候选可见名称为 `target`，持久化身份一律为 canonical `source`。
- `revision` 是 chapter 序列化内容及实际 roster 的规范 JSON hash。它不是持久化字段。

### 批量写入

请求体：

```json
{
  "revision": "<GET value>",
  "operations": [
    {"segment_index": 12, "action": "confirm"},
    {"segment_index": 13, "action": "assign", "speaker": "canonical source"},
    {"segment_index": 14, "action": "narration"}
  ]
}
```

在 `RunStore.lock()` 内重新加载 chapter/roster、验证 revision 和全部 operations、内存应用、仅一次 `save_chapter()`，随后为每个 operation 写 `speech_fix` event，附 `provenance="human"`、`channel="web"` 与 action。章节 JSON 请求内原子；JSON 与 JSONL 跨文件不承诺事务。

| action | 前置条件 | 结果 |
| --- | --- | --- |
| `confirm` | 段有 attribution state，且当前 speaker 是非空 canonical source 或唯一 alias | 规范化为 canonical source，写 `status="confirmed"`，保留 `conf`。 |
| `assign` | 段有 attribution state，且 speaker 为本章 roster canonical source | 写 `speaker`、`conf=1.0`、`status="confirmed"`。 |
| `narration` | 段有 attribution state，且不是 `mixed` | 仅删除 `speaker/conf/status`，保留其它 meta。不是永久人工锁。 |

attribution state 是 `meta` 含任一 `speaker`、`conf` 或 `status` 键；`speaker=null, status="unresolved"` 仍是可编辑段。无 attribution state 的段是只读旁白：前端不得显示说话人下拉、标旁白或首次指派入口；服务端必须拒绝其 `confirm`、`assign`、`narration`，不写章节也不追加事件。前端和服务端必须使用相同三键判定，不能从引号、源语言或 UI 状态推断可编辑性。

`mixed` 仅供显示/筛选，拒绝全部首版 mutation。重复 `segment_index`、未知段、未知 action、空/非 roster speaker 都必须拒绝整个 batch。

## 4. Validation & Error Matrix

| 条件 | 行为 |
| --- | --- |
| static `index.html` 缺失 | CLI Exit 2；未 bind、未开浏览器。 |
| 非法章节 / malformed JSON / 非法 Content-Length | HTTP 400 或 404 JSON；不写 state/event。 |
| 未知 `/api/*` 路径 | HTTP 404 JSON；不得 SPA fallback。 |
| revision 不匹配 | HTTP 409 `{status:"stale", revision}`；零写入、零事件。 |
| batch 任一 operation 非法 | HTTP 400；零章节写入、零事件。 |
| operation 指向无 attribution state 段 | HTTP 400；零章节写入、零事件。 |
| static path 越出 `web_static` | 不得读取目标；仅 SPA 入口可回退。 |

## 5. Good / Base / Bad Cases

- **Good**：`conf >= 0.9` 且非空 auto speaker 的前端确认请求，保留原 conf、规范化 alias、一次保存并逐段追加 event。
- **Base**：用户将候选段标为 narration；只清三项 attribution keys，其它 meta（如 `nlp_digest`）不变。
- **Base**：`speaker=null, status="unresolved"` 段仍可 `assign` 为 roster 角色；它不是只读旁白。
- **Bad**：前端以旧 revision 提交、或一个 batch 混入不存在段；必须完整拒绝，不能部分落盘。
- **Bad**：state-free 旁白段出现下拉或被 batch `assign`；UI 无 mutation affordance，服务端拒绝且保持 state/events 不变。

## 6. Tests Required

- `tests/test_speech_web.py`：CLI bind/asset 前置、单书 GET、GET 无 event、canonical/alias 确认、assign/narration、state-free 段的 confirm/assign/narration 原子拒绝、mixed/重复/非法 batch 原子拒绝、409、事件字段、安全静态路径、未知 API 不回 SPA；`TestHostBinding`：默认仍 bind `127.0.0.1`、`--host` 透传（fake store，不起真网）。
- 既有 `tests/test_speech_fix_cli.py` 与 `tests/test_dialog_prefill.py`：保持 CLI 行为与 confirmed 人工锁。
- 前端：所有 filter 下段落仍存在；state-free 段没有 mutation affordance；预览候选不生成 dirty；确认/批量确认生成可撤销本地 operations；切章 dirty guard；409 保留草稿。
- 构建：`pnpm --dir frontend build` 后检查 wheel 含 `trans_novel/web_static/index.html` 与 assets。

### Common Mistake: 测试调 `server.shutdown()` 却不起 `serve_forever` 线程致整套件死锁（2026-09-20 实证）

**Symptom**：pytest 跑到新增 bind 用例时整套件零输出卡死（120s/300s 超时无输出）。

**Cause**：`ThreadingHTTPServer.shutdown()` 阻塞等待 `serve_forever` 循环；未起服务线程即调 `shutdown()` 永不返回。

**Fix**：每个起真 server 的测试先 `threading.Thread(target=server.serve_forever, daemon=True).start()`（与本套件既有模式一致），teardown 再 `shutdown()` + `server_close()`。

**Prevention**：新增 server 绑定用例一律抄既有测试的 daemon 线程模板，不得裸调 `shutdown()`。

## 7. Wrong vs Correct

```python
# Wrong：浏览器章节读取记录 chapter-character fallback event。
roster, _ = select_chapter_characters(store.log_event, ci, characters, chapter.text_segments)

# Correct：读取投影无副作用；事件只属于成功人工 mutation。
roster, _ = select_chapter_characters(_noop_event, ci, characters, chapter.text_segments)
```

```python
# Wrong：先保存合法 operations，随后遇到非法 operation。
for operation in operations:
    apply_and_save(operation)

# Correct：锁内全量验证/内存应用，再只保存一次。
with store.lock():
    validate_all(operations)
    apply_in_memory(operations)
    store.save_chapter(chapter)
```

```python
# Wrong：以 UI 是否显示控件作为权限边界，允许 API 指派任意 segment。
if action == "assign":
    seg.meta["speaker"] = speaker

# Correct：在同一全量验证循环中按既有 attribution metadata 拒绝 state-free 段。
if not any(key in seg.meta for key in ("speaker", "conf", "status")):
    raise ValueError("无 attribution state（只读旁白），不可操作")
```

```python
# Wrong：typer.Option 默认值引用函数内懒 import 的常量（decorator 默认值在 def 时求值，
# 函数体 import 来不及执行）→ import cli 即 NameError。
from .speech_web import _candidate_urls, start_speech_web  # 函数内懒 import（CLI 启动提速）
def web(..., port: int = typer.Option(DEFAULT_WEB_PORT, "--port")): ...

# Correct：decorator 默认值写字面量 + 注释指明同值常量；改值时两处同改。
def web(..., port: int = typer.Option(
    # 字面量 4569：与 speech_web.DEFAULT_WEB_PORT 同值；decorator 默认值在 def 时求值，
    # 无法引用函数内懒 import，故写死（改端口时两处同改）。
    4569, "--port")): ...
```

## 8. 前端审校交互契约（09-18 内滚面板 + 下拉全名）

### 1. Scope / Trigger
- Trigger：长章节全页滚动会把 marker 导航滚出视口；下拉曾显示非全名；方向键导航曾被定位 effect 重置。

### 2. Signatures
- 对话列表容器：`data-testid="segment-scroll-panel"`，`max-h-[calc(100vh-12rem)] overflow-y-auto`（`frontend/src/App.tsx:120`）。
- Marker 栏：`data-testid="marker-bar"`，`sticky top-0 z-10`（`frontend/src/components/SegmentFeed.tsx:84`）。
- Marker 导航 effect：`segRefs` + `scrollIntoView({ block: "start" })` + combobox `.focus()`，含 jsdom 守卫（`SegmentFeed.tsx:67-80`）。
- 下拉选项：`useMemo` 稳定 `options`/`filtered` 引用（`SpeakerCombobox.tsx:21-35`）。

### 3. Contracts
- 所有 segments 持续渲染（只高亮/降透明，不隐藏）；inspector 与列表并列不变。
- Marker prev/next 必须把目标段滚到面板顶部并聚焦其 combobox。
- 下拉主名一律为 `target`（缺失回退 `source`）；仅当多个角色 `target` 撞名时显示 `target (source)` 消歧；保存值恒为 canonical `source`；移动候选只预览、确认才写 dirty。
- `options`/`filtered` 必须引用稳定；定位 effect 不得在下拉打开期间因重渲染重置 `active`。

### 4. Validation & Error Matrix
| 条件 | 行为 |
|---|---|
| 长章节滚动 | marker 栏吸顶可见；列表在自有面板内滚动 |
| marker 导航 | 目标段 `scrollIntoView({ block: "start" })` + combobox 聚焦 |
| `target` 撞名 | 选项显示 `target (source)`；保存仍为各自行 `source` |
| jsdom 无 `scrollIntoView` | 跳过滚动调用，不抛错 |

### 5. Good / Base / Bad Cases
- Good：点击下一待审 → 目标段到面板顶部 + 其 combobox 聚焦。
- Base：无撞名 roster → 选项纯 `target` 文本。
- Bad：每次渲染新建 options 数组 → 方向键一下即被弹回原说话人。

### 6. Tests Required
- `frontend/src/App.test.tsx`：滚动面板 + marker 栏存在；marker 导航断言 `scrollIntoView` 以 `{ block: "start" }` 调用且目标 combobox 聚焦；jsdom mock 经 `unknown` 中转、try/finally 还原 prototype。
- 下拉：非撞名显示全名；撞名消歧且提交 `assign` 携带各自行 canonical `source`；方向键移动预览不写 dirty、Enter 才写 dirty。

### 7. Wrong vs Correct
```tsx
// Wrong：每次渲染新建数组，定位 effect 依赖它 → 方向键导航被重置。
const options = roster.map((c) => ({ label: c.target || c.source, value: c.source }));
useEffect(() => { setActive(idx); }, [open, currentSpeaker, options]);

// Correct：引用稳定，定位只在打开/说话人变化时执行。
const options = useMemo(() => roster.map((c) => ({ ... })), [roster]);
```

## 9. 章节待審數 + 焦點/TT + 性別配色 + V/X（09-18 五項修復）

### 1. Scope / Trigger
- Trigger：後端 `build_book_payload` 早已回 `unconfirmed_count`，前端 `ChapterSummary` 無此欄、下拉無顯示（跨層契約漂移）；旁白段點擊污染 `focusedIndex` 致 marker 按鈕全 disabled；confirmed 段 combo 與原文 summary 搶 Tab；缺 V/X 快捷；缺性別色。

### 2. Signatures
- `ChapterSummary += unconfirmed_count?: number`（`frontend/src/types.ts`）；下拉標籤 `` `${c.title} (待審 ${c.unconfirmed_count ?? 0})` ``（`App.tsx`）。
- `SpeakerCombobox += tabbable?: boolean` → button `tabIndex={tabbable ? 0 : -1}`；`SegmentFeed` 傳 `tabbable={isPending(seg)}`。
- `normalizeGender(g)`：`male/男/m/man/boy` → male；`female/女/f/woman/girl` → female（大小寫不敏感、去空白）；餘 → unknown。
- `effectiveSpeaker(seg, dirty)`：該段 dirty（assign 取 `op.speaker`、narration 取 null）優先，否則 `seg.meta.speaker`。
- V：`testid confirm-{i}`（confirm 髒操作，空 speaker disabled）；X：沿用 `testid narration-{i}`（文字 ✕ + `title`/`aria-label`「標為旁白」）。

### 3. Contracts
- 計數 SSOT = 後端；本地 dirty 不重算下拉數，`saveAll` 成功後重拉 `fetchBook()`（失敗靜默）。
- 性別四態：男已確認 `bg #DBEAFE/fg #1E40AF/實線`；男未確認 `bg #EFF6FF/fg #1E40AF/虛線`；女已確認 `bg #FCE7F3/fg #9D174D/實線`；女未確認 `bg #FDF2F8/fg #9D174D/虛線`；unknown 維持現有樣式。篩選 `hit` 高亮優先於性別 bg。
- 卡片 `onClick` 僅 `isDialogue(seg)` 才 `onFocus`；`details/summary` 全 `tabIndex={-1}`，summary click `stopPropagation`；`tabIndex=-1` 不擋 marker 導航的程式 `.focus()`。
- V/X 只 render 於 `isPending` 對話段；替換舊控件必須保留原 `testid`（既有測試不破）。

### 4. Validation & Error Matrix
| 条件 | 行为 |
|---|---|
| 後端加 payload 欄位 | 前端 `types.ts` 同步對齊，否則靜默丟失（本事故） |
| 點旁白段 | `focusedIndex` 不變，marker prev/next 不 disabled |
| V 且 speaker 空 | disabled + tooltip，不產生 dirty |
| gender 非英文字（如 `男/女`） | 正規化後上色，不掉中性 |

### 5. Good / Base / Bad Cases
- Good：點旁白段後「下一待審」仍可用；dirty assign 即時換性別色。
- Base：unknown 性別維持現有白卡樣式。
- Bad：全卡 `onClick → onFocus`（旁白污染焦點）；替換按鈕改 `testid`（既有 11 用例全破）。

### 6. Tests Required
- `App.test.tsx`：mock chapters 帶 `unconfirmed_count`；下拉文字 `(待審 N)` 含 0；旁白點擊不改 marker；V 空 speaker disabled；性別四態 class；confirmed combo `tabindex="-1"`。

### 7. Wrong vs Correct
```tsx
// Wrong：全卡點擊都聚焦，旁白 index 不在 markers 內 → indexOf -1 → 兩鈕全 disabled。
onClick={() => onFocus(seg.index)}

// Correct：只有對話段可聚焦；旁白點擊不碰 focusedIndex。
onClick={() => { if (isDialogue(seg)) onFocus(seg.index); }}
```

## 10. Glossary 逐詞審查端點（09-19 Workbench 第二面板）

### 1. Scope / Trigger
- Trigger：Workbench 新增 glossary per-term 面板（看→定→鋪→研），後端在 `speech_web.py` 加 7 個 glossary 分支（讀 3 + 寫 3 + research 1 路徑實為 2 POST），dialog 3 端點零改動。

### 2. Signatures
```text
GET  /api/v1/glossary?status=&search=          # build_glossary_payload (speech_web.py:134)
GET  /api/v1/glossary/{term}/occurrences?skip_reviewed=  # build_glossary_occurrences (:189)
GET  /api/v1/glossary/{term}/conflicts         # build_glossary_conflicts (:215)
POST /api/v1/glossary/fix                      # _handle_glossary_fix (:558)
POST /api/v1/glossary/nlp-fix-apply            # _handle_glossary_nlp_fix_apply (:638)
POST /api/v1/glossary/refine/research          # _handle_glossary_refine_research (:697)
POST /api/v1/glossary/refine/apply             # _handle_glossary_refine_apply (:746)
POST /api/v1/glossary/retire                   # _handle_glossary_retire：人工软删除，retire_term + note_append="web_retire"
```
- term 路徑段經 `unquote` 解碼（`:494/:503`）；分支插未知 `/api/*` 404 分支前，static/SPA fallback 不動。
- list 回 `glossary_revision = max(updated_at)`（`_glossary_revision:359`）；寫請求 revision 不符 → 409。

### 3. Contracts
- 讀：`all_terms`（含 retired 供檢視）+ 逐詞 `review_term_verdict` verdict/reason + `keep`；occurrences 為 `Occurrence` 清單，索引 `ch:seg:occ` 冒號契約；conflicts 為 `term_conflicts` 只讀投影。GET 零副作用（禁寫 events/state）。
- 寫 fix：單詞 `fix_all` 語義（validate→upsert+canonical+選集 NER；`idx: ["ch:seg:occ"]` 經 `_parse_idx_list_to_selected:370`）。**R2（2026-10-01）：保存不設 keep**——確認走 `/glossary/confirm`（見 §17）。
- 寫 fix / batch 行新增 `canonical?: boolean`（預設 false；`true` ≡ CLI `--canonical` 提升；與 `alias_to` 並存 → 400 互斥）。前端 TermCard 提供 alias_to 輸入 + 提升勾選（互斥），透傳經 dirty→saveAll/rows。
- 模型註記（2026-09-21 查實）：per-alias 獨立譯名是現行模型——alias surface 是 glossary.db 獨立 PK row 自帶 target（如 `ゼミ`→`研討課` vs `羽根田ゼミ`→`羽根田教授的研討會`）；`alias_to`/canonical 只做身份歸組，不覆寫 alias row target。
- 退役 retire：`retire_term(term, note_append="web_retire")` 軟刪（status='retired'，不物理刪除，note 換行追加）；revision 不符 409 零寫入；未知术语 404；成功記 `glossary_retire` 事件並回新 revision。前端每行「退役」鈕（confirm 對話框 + mutationBlocked 門禁），成功後重拉（行合法離開 ok 視圖）。
- refine 兩步：research 只回 proposal（source/target/reading/type/subtype/gender/aliases/note/rationale）零寫庫，附【出現文脈】（`build_occurrence_context:grep.py` SSOT：子串命中前 5 × 同章前 6 段原文，零 hit 省略）；apply 需 `confirm===true` 才 upsert。`[LEGACY]` 舊文「+ `set_keep`」已 **DEPRECATED by §17**（R2：保存不設 keep，確認走獨立端點 `/glossary/confirm`）。refiner 可選注入（`SpeechWebHandler.refiner:415`，None → refine 端點 503；`run_dir` 構造期注入，禁 per-request 可變）。**note 雙軌（2026-09-27 `09-27-refine-apply-fix`）**：短落地注 `note` 進庫供 translator、長理由 `rationale` 僅提案卡展示不入庫；`refiner.apply` 對 note 硬截斷 `NOTE_MAX_LEN=64`（refiner.py，獨立於 SSOT 鍵 `_MAX_TERM_LEN`）；web 响應帶 `note_truncated: boolean`（原始 note 超長即 true）。
- refine apply 可選 `note_only: boolean`（缺省 false）：true 且庫內有既有條目 → `target` 對齊既有值強制走 `upsert_term` unchanged 合併分支（只寫 reading/gender/aliases/note，不改 target）；既有條目 target 為空 → `ValueError`（refiner origin 禁空 target）→ 400。`refiner.apply` 的 `ValueError` 包 400 `{error:<code>}`（沿用 `validate_term_claim` 錯誤碼，如 `invalid_term_target_rule:*`、`speech_marker`）。`[LEGACY]` 舊文「/`set_keep`」已 **DEPRECATED by §17**（refine apply 只 `upsert_term`，不設 keep）。409 stale 零寫入語義不變。成功事件 `glossary_refine` 帶 `note_only` 欄（審計 note_only 重發）。
- 鎖：handler 不預持 run 鎖——`RunStore.lock` fcntl 不可重入（`runstore.py:88-97`），`_apply_nlp_rerun` → `apply_manual_ner` 內部自取鎖（`nlp/apply.py:55`）；DB/JSON/manual-dict/csv 各腿沿 CLI 語義（僅 rerender 腿內鎖）。
- 憑證：`web` 在 `_API_CHECK_EXEMPT_COMMANDS`（`cli.py:61`）——無 key 可跑 dialog + glossary 讀寫；refine 無 key 時 503。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 寫請求 revision 不符 | 409 `{status:"stale"}`；零寫入、零事件 |
| fix 單行非法 / nlp-fix-apply 行非法 | 400；整批零寫入、零事件 |
| fix canonical 與 alias_to 並存 | 400 互斥錯；零寫入、零事件 |
| refine apply 缺 confirm | 400；零寫庫 |
| refine apply `ValueError`（假名 target / speech_marker / 空 target 等） | 400 `{error:<code>}`；零寫庫、零事件 |
| refine apply note>64 | 入庫硬截斷至 64 字；響應 `note_truncated:true` |
| refine apply `note_only:true` 既有條目 | target 對齊既有值 → unchanged 合併分支；舊譯法不變 |
| refiner 未注入 | refine 端點 503 |
| retire 未知术语 | 404；零寫入 |
| 未知 `/api/*` | 404 JSON；不得 SPA fallback（沿 §4） |

### 5. Good / Base / Bad Cases
- Good：單詞 fix 落庫三處（db + canonical + 選集 NER）；keep 不動（R2 解耦，確認走 confirm 端點）。
- Base：research 回 proposal 不寫庫；confirm 才 apply。
- Bad：handler 預持 run 鎖 → 與內層 `apply_manual_ner` 取鎖死鎖（fcntl 不可重入）；必須不預持。

### 6. Tests Required
- `tests/test_speech_web.py::TestGlossaryEndpoints`（list 形+verdict、GET 零事件、occurrences、unknown 404）、`TestGlossaryWriteEndpoints`（fix 落庫+keep、非法原子拒絕、no_db claim、409、事件欄位）、`TestGlossaryRefineEndpoints`（research 零寫庫斷言、未 confirm 拒絕、confirm 落庫、conflicts 讀形狀；fake LLM；**2026-09-27 增補**：note 截斷+flag、note≤64 不 flag、note_only 合併不改 target、假名 target 400、speech_marker 400、note_only 無既有條目保持提案 target、stale 409 零寫入）。
- 前端：`App.test.tsx`（路由/守衛/hash）、`GlossaryGrid/GrepScroller/RefineChat.test.tsx`；`RefineChat.test.tsx` 鎖定（2026-09-27）：proposal 保留 + stale 提示（無關 revision 變化）、自身 apply bump 不算 stale、conflict 文案 + note_only 次按鈕、note_truncated 警告；`vitest` 必須在 `frontend/` cwd 跑（根目錄 `--dir frontend` 會使 config 失效致全敗，2026-09-20 實證 50 全敗）；`tsc --noEmit` 乾淨；本機無 pnpm 時直調 `./node_modules/.bin/tsc|vitest`（node_modules 隨 frontend 入庫）；`GlossaryGrid.test.tsx` 鎖定 alias_to/canonical 互斥 + payload（`glossary-alias-to-*` / `glossary-canonical-*`）。
- 後端增補：`TestGlossaryWriteEndpoints::test_fix_canonical_promotes_alias`（alias 守門 400 → canonical=true 提升成功）、`test_fix_canonical_alias_to_mutually_exclusive`（並存 400 零寫入）。

### 7. Wrong vs Correct
```python
# Wrong：glossary 寫 handler 預持 run 鎖（照抄 apply_speaker_batch），內層 rerender 再取鎖 → 死鎖。
with store.lock():
    fix_all(...)  # → _apply_nlp_rerun → apply_manual_ner → store.lock() → fcntl 死鎖

# Correct：handler 不預持；各腿沿 CLI 語義，僅 rerender 腿內鎖。
_handle_glossary_fix(...)  # validate→upsert→canonical→选集→rerender（内锁）
```

## 11. Dialog TERM 批量指派（09-20 BulkAssignBar）

### 1. Scope / Trigger
- Trigger：對話面板需把含同一子串的多對話段一鍵歸給同一說話人；既有 FilterBar 只高亮不隱藏、單段 Combobox 逐段點，批量誤選率高。

### 2. Signatures
```tsx
bulkHits(segments: Segment[], term: string): Segment[]  // useSpeechReview.ts
<BulkAssignBar term selected: Set<number> targetSpeaker: string|null showFull
  onTermChange/onToggleOne/onSelectAll/onClear/onSpeakerChange/onApply/onToggleShowFull />
// testid：bulk-term/count/select-all/clear/speaker/apply/show-full/row-{i}/check-{i}
```

### 3. Contracts
- R7 命中（09-20 用戶定案 regex always，免開關）= `isDialogue(seg)`（三鍵判定）+ `new RegExp(term, "i")`（ECMAScript，非 POSIX；`[[:class:]]`/BRE 不支持）對 `source+"\n"+target` 測試；空 TERM 不構造 RegExp、不列段；非法 pattern 由調用方 try/catch（App 與 SegmentFeed 兩處调用点都必须守），行內報錯 `bulk-regex-error`、零命中、全選/應用禁用、選集清空；placeholder 註明正則。
- TERM 非空且 `!showFull` 只渲染命中段；`showFull` 全文可見且命中併入高亮；每命中附 ±6 段 `<details>` 上下文（只讀、不可選）。
- 選集 = 命中 dialogue 段子集；全選 = 命中全選；0 選或無角色時應用禁用；文案 `共 N 處命中，已選 M` + `應用選集（M，其中已確認 K）`；覆寫 confirmed 無二次確認。
- 應用 = 逐段既有 `handleAssign`（assign dirty），後清空選集保留 TERM；TERM 切換與切章皆清空 bulk 選集/狀態；角色下拉 label 沿 SpeakerCombobox（target 全名，撞名加 `(source)`，值恆 canonical source）。
- `pendingMarkers`/FilterBar 鏈零改；bulk 狀態全前端易失。
- R8/R8b 跳過已確認（09-20 用戶追加 + 勾選即隱藏修正）：應用鈕旁 `bulk-skip-confirmed` checkbox（默認 unchecked；TERM 切換保留偏好，切章清空）。勾選即隱藏：confirmed 命中段不渲染（單一真相源 = App 派生 `visibleHits`，BulkAssignBar 與 SegmentFeed 皆吃此 prop，SegmentFeed 不再自算 bulkHits）；N/K/J 全按可見集計——N = visibleHits.length、勾選時 K = 隱藏的 confirmed 命中數（顯式數 `bulkHitIndices ∩ status==="confirmed"`，勿用減法——兩開關並集時減法會把 assigned 誤計入 K）、未勾時 K = 選中 ∩ `status==="confirmed"`；勾選瞬間把已選中的 confirmed index 移出選集（`handleSkipConfirmedChange` 同 handler 內 prune），全選 = 可見集；文案勾選 `應用選集（M'，跳過 K）`、未勾 `應用選集（M，其中已確認 K）`；有效 M'=0（未選或全被跳過）或無角色或 regexError 時禁用；`showFull` 全文對照仍渲染全部（逃生口語義不變）；dirty-preview 不改 status，K 恆按底層 `meta.status` 計。
- R9 跳過已指派（09-20 用戶追加）：`bulk-skip-assigned` checkbox（默認 unchecked；TERM 切換保留偏好，切章清空）。assigned = 有效 speaker 非空——`effectiveSpeaker`（SegmentFeed 導出複用，單一真相源）：dirty assign 取 `op.speaker`、dirty narration 取 null、其餘取 `meta.speaker`；空/空白 = 未指派。勾選時已指派命中段不渲染（confirmed 或否）；與 skipConfirmed 取並集過濾 `visibleHits`；J = 隱藏已指派中非 confirmed 部分（`assigned ∧ ¬confirmed`，K∩J 構造性不重疊）；勾選瞬間 prune 已選已指派 index；全選 = 可見集；文案統一 `應用選集（M'，跳過{parts}）`：K>0 → `K確認`、J>0 → `J指派`、`、` 連接、皆零 → `應用選集（M'）`、兩開關全關沿 R4；有效 M'=0 或無角色或 regexError 禁用；`showFull` 仍渲染全部。
- R6 409 恢復：`useSpeechReview.refreshChapter()` 重拉本章取新 revision，清 stale/error，dirty 與 bulk 選集全保留（09-20 實測：術語面板 fix/nlp-fix-apply 帶 rerender 重寫章節後，dialog revision 過期且無恢復路徑）。SaveBar stale 區顯示「刷新章節（保留草稿）」（`data-testid="refresh-chapter"`，saving 中禁用）；刷新後再保存即以新 revision 落盤。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 空 TERM | 只輸入提示，無列表無按鈕；不構造 RegExp |
| 無命中 | 「無匹配對話段。」；全選禁用 |
| 非法正則 pattern | 行內 `bulk-regex-error` 報錯；零命中；全選/應用禁用；選集清空 |
| 0 選/無角色 | 應用禁用 |
| 切 TERM/切章 | 選集清空（防殘留 index 產非法 dirty）|
| 旁白段 | 無 checkbox、無 mutation |
| 勾選跳過且選中全 confirmed | confirmed 行消失；M'=0 → 應用禁用（文案 `跳過 K確認`）；取消勾選即重現 |
| 勾選跳過已指派 | 已指派行消失（confirmed 或否）；J 按非 confirmed 計；取消重現 |
| 保存 409 → stale | SaveBar 出刷新按鈕；點擊重拉新 revision 保留草稿，再保存成功 |

### 5. Good / Base / Bad Cases
- Good：TERM→N 命中→勾 M→選角色→應用→SaveBar +=M。
- Base：showFull 切回全文對照，命中高亮。
- Bad：TERM 切換不清選集 → 殘留 index 應用出非法 op（服務端整批 400）；切章不清 bulk → 同理。

### 6. Tests Required
- `App.test.tsx`：命中/隱藏/全文切換高亮、上下文只讀、全選=命中、0 禁用、應用→dirty+=M、旁白無框、撞名值 source；R6：409→stale→刷新（dirty 保留、stale 清）→再保存成功；R7：正則命中（`哈+`/`再+` 形）、i flag（`bulkHits` 單元測試：hello 匹配 Hello、非 dialogue 不命中、空 TERM 零命中）、非法 pattern 報錯+禁用、空 TERM 提示；R8：勾選跳過 confirmed 段不產 dirty、全 confirmed+勾選禁用（M'=0）、取消恢復全量文案；R8b：勾選 confirmed 行消失/取消重現、計數按可見集（N=2→1→2）、勾選瞬間已選 confirmed 移出選集（pruned）；R9：勾選已指派行消失/取消重現、兩開關並集文案 parts（`1確認`、`1指派`、`、`）、R8 斷言同步 `跳過 1確認`。
- `vitest run`（frontend cwd）+ `tsc --noEmit` + `pytest tests/test_speech_web.py -q` 全綠。

### 7. Wrong vs Correct
```tsx
// Wrong：TERM 變了選集還留著，切章 bulk 也不清 → 應用殘留 index。
onChange={(e) => setBulkTerm(e.target.value)}

// Correct：TERM/切章即清空 bulk 選集。
function handleBulkTermChange(v: string) { setBulkTerm(v); setBulkSelected(new Set()); }
// handleChapterChange 內同清 bulkTerm/bulkSelected/bulkTargetSpeaker/bulkShowFull
```

## 12. Glossary Grid 工作台（09-21 card→grid；09-22 CSV count + 行序凍結）

### 1. Scope / Trigger
- Trigger：術語審查主入口由 prev/current/next 卡片改為可編輯 grid（1000 詞規模）；oracle review 抓到 `no_db` 誤接 `/fix` 靜默失效 + 切詞舊異步回寫兩個 blocker；用戶定案 `no_db` 只屬 Nlp Fix、`reading` 永不寫、`note` 可編輯、默認按 `grep_count` 倒序、action 面板與 grid 同寬。

### 2. Signatures
```tsx
// types.ts
export function isGlossaryTypeValid(type: string): boolean  // SSOT 判據緊貼 TERM_TYPE_PRIMARY_ORDER；LEGACY TermCard 反向 re-export
interface NlpFixRow { term; idx; target?; type?; subtype?; gender?; extra?; alias_to?; canonical?; no_db?: string; keep? }
interface GlossaryDirtyOp { term; target?; type?; subtype?; gender?; extra?; alias_to?; canonical?; note?; prev }  // 無 no_db、無 reading
interface GlossaryListPayload {
  grep_counts_available: boolean;
  grep_counts: Record<string, number>;
}
// useGlossaryReview
loadList(): request sequence 僅允許最新 response 寫 list；appliedListEpoch 每次成功 list +1
// TermReviewWorkbench
frozenSourceOrder: string[]  // 只在使用者 filter/sort 意圖時計算；refresh 保留既有相對序
```

### 3. Contracts
- `no_db` 是 `"1"`/`""` 字串旗標（`fix_io.py:171,188` 以 `== "1"` 判定）。只有 `/nlp-fix-apply`（`import_pack`）認它；`/glossary/fix`（`fix_all` 無此參數，`speech_web.py:606-620`）靜默丟棄——前端絕不把它放進 dirty/fix/saveAll，只出現在 Nlp Fix 行。
- `reading` 永不進任何寫路徑（全頁唯讀顯示）；`note` 經 fix/dirty 可編輯（`fix_all` 收 note）。
- `OccurrenceRow` 7 欄（index/chapter/segment/occurrence/surface/snippet/target，2026-09-27 起含 `target: string | null`）：`Occurrence` dataclass 加 `target`（`nlp/grep.py`，預設 None 保 CLI 相容，`grep_term` 填 `seg.target`）→ `build_glossary_occurrences` 透出 `"target"`（`speech_web.py`）→ `OccurrenceRow.target`（`types.ts`）；`OccurrenceGrid` 同 cell 雙行堆疊（原文行 `lang="ja"` surface+snippet + 譯文行 `lang="zh-tw"` `target ?? "—"`，`whitespace-pre-wrap` 不截斷），`key`/`grep-row-{index}`/選擇鍵不動。
- 切詞異步：所有 term-bound effect 必須 cleanup `active` 旗 / request sequence，舊 source 響應一律丟棄（含 refine proposal/conflicts）。RefineChat staleness 拆兩 effect（2026-09-27）：清提案只跟 `[term]`；`[revision]` 變化只標 stale + 重拉衝突，提案卡保留（`appliedRevision` ref 區分自身 apply 觸發的 revision bump，不算 stale）。conflict 結果顯示「未覆写：已记冲突，去下方冲突列表裁决」+「仅写备注/别名」次按鈕（note_only 重發）；`note_truncated` 顯示截斷警告。
- cell 提交：值未變的 blur 不寫 dirty（`event.target.value !== value` 才 commit；checkbox 靠 onChange）。
- 寫門禁：`mutationBlocked = stale || saving` 蓋 save/adopt/nlp-fix/refine 四路；任一路 409 → `markStale` 保 dirty。
- 行身份全頁 = `source`（key/selection/dirty/scroll）；排序只重排派生 rows。
- `build_glossary_payload()` 每次 glossary list load 只讀一次 `glossary_candidates.csv`：CSV `term` 精確投影至 live `source`，回 `grep_counts_available` + `grep_counts`。CSV 不在 → `false/{}`；可用但缺 key = unknown（`—`，不是零）；CSV-only key 不得外洩。前端不可解析 CSV、不可逐詞 occurrence fan-out。
- `grep_counts` 只填 cell，不是排序事件。`frozenSourceOrder` 在使用者 filter/sort 意圖時依當下排序 materialize；一般 refresh 保留 retained 相對序，新增匹配行追加末尾。adopt 讓目前詞離開 view 時，先選舊序列下一個 retained row 並滾動至它。
- 預設 review view（2026-10-01 B3 起）= 工作隊列：API 不傳 status（`EMPTY_GLOSSARY_FILTERS status=""`），讀入時排除 `retired`；`open_conflict_count>0` 穿透 confirmation 篩選留隊待裁決（`TermReviewWorkbench`）。舊 `status=ok + unconfirmed` 預設 [DEPRECATED by B3]——refine 異譯落 `status=conflict` 會離開舊視圖。confirmation 只讀 live `keep`，與 `verdict` 獨立。
- 佈局：workbench 垂直堆疊（toolpanel → grid → 全寬 action），grid ≤30vh、occurrence 25–30vh（27vh）各獨立 HV scroller；RWD 三檔 desktop/iPad-tabs/phone-sheet，觸控 ≥44px。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| `no_db` 進 `/fix` payload | 後端靜默忽略且 dirty 照清 → 禁止此路徑（見 §7） |
| 無 CSV count | 命中欄灰顯 `—`；header 與 cell tooltip 都是 `trans-novel glossary export <input>` |
| CSV 可用但 source 缺 key | 顯示 `—`；已知 `0` 必須顯示 `0` |
| 篩選/搜索 list 在途 | 新 request sequence 覆蓋舊 request；舊 response 不得改 terms/revision/counts |
| refresh count 改變 | row order 不動；只更新 count cell |
| 切詞時舊 occurrence/refine 在途 | 回來後丟棄，不回寫新詞狀態 |
| 未改 blur | 不產生 dirty |
| 任一寫 409 | 全門禁 + stale 橫幅 + 保留草稿 |

### 5. Good / Base / Bad Cases
- Good：勾 `no_db` → 只經 Nlp Fix apply 落 `no_db_terms`/NER；切詞中舊 fetch 回來被丟棄。
- Base：CSV snapshot 給既有 count；無 CSV 時整欄灰顯，列表仍可審。
- Bad：grid `no_db` 欄進 saveAll（靜默失效）；effect 無 cleanup（A 詞 idx 配到 B 詞 apply）；無比較 blur（滿屏假草稿）。

### 6. Tests Required
- `GlossaryGrid.test.tsx`：CSV batch count 排序、無逐詞 occurrence request、無 CSV 灰顯 tooltip、`keep` confirmation 獨立於 verdict、連點/refresh count 不改 frozen order、舊 filter response 不覆蓋新 list、adopt 後選下一 retained row；untouched blur 不產 dirty；`no_db` 不在 fix payload、只在 nlp-fix rows。
- `GrepScroller.test.tsx`：表頭全選/indeterminate/計數一致、切詞清選集、`no_db` 透傳。
- `vitest run`（frontend cwd）+ `tsc --noEmit` 全綠。

### 7. Wrong vs Correct
```tsx
// Wrong：no_db 進全局 dirty/saveAll —— /fix 靜默丟棄，用戶以為存了 no-DB。
edit({ no_db: checked ? "1" : "" })  // grid cell
await submitGlossaryFix({ ..., no_db: op.no_db, revision });

// Correct：no_db 只活在 Nlp Fix 作用域。
<input type="checkbox" />  // FixFieldSummary，組 rows 時 no_db: checked ? "1" : ""
```
```tsx
// Wrong：term effect 無守衛 —— A 詞慢響應覆寫 B 詞列表。
useEffect(() => { fetchOccurrences(term).then((p) => setOccurrences(p.occurrences)); }, [term]);

// Correct：cleanup + sequence 雙保險。
useEffect(() => { let active = true; fetchOccurrences(term).then((p) => { if (active) setOccurrences(p.occurrences); }); return () => { active = false; }; }, [term]);
```

## 13. Speaker Suggestions 只讀投影（09-25 generic-speaker-classifier）

### 1. Scope / Trigger
- Trigger：規則建議器（`trans_novel/agents/voice_classifier.py`，確定性逐書角色語 cue，非 LLM、非統計）需要一個零副作用的讀取面，把同章所有未確認對話候選段的建議投影給 Web UI。寫入仍唯一走 `speaker-batch` 人工鏈。
- 任務出處：`.trellis/tasks/09-25-generic-speaker-classifier/`（prd / design / implement + § v1 implementation record + § Check pass record）。

### 2. Signatures
```text
GET /api/v1/chapters/{chapter}/speaker-suggestions
```
- `build_speaker_suggestions(store, ci)`（`speech_web.py:162`）：載入全書章節 + **章級 roster**（`_roster_for_chapter`，與 `speaker-batch` 同一校驗宇宙）→ `build_voice_rules` → 全書有序 pair 規則（`build_ordered_pair_rules`，見 §9）→ `suggest_speakers(..., pair_rules=...)` → 過濾到目標章。回 `{"chapter": ci, "suggestions": [...], "counts": {"suggested","ambiguous","weak","none"}}`。
- 單條 suggestion：`{"chapter", "segment", "speaker" | null, "status": "suggested"|"ambiguous"|"weak"|"none", "matched_cues": [...], "anchors": ["chN:segment", ...], "colliding": [...]}`。`speaker` 恆為 canonical `source`（可被 `assign` 直接接受）；`anchors` 目前只有 `chN:segment`，無 file:line（miner 內禁 I/O，見設計決策）。`weak` = 零 decisive 命中且 supporting-only unique-max 指向唯一人，顯示必須標不可靠，點選仍走既有 `assign` dirty（09-25 使用者批准選項 A）。

### 3. Contracts
- GET 零副作用：事件 sink 為 no-op；不寫章節 JSON、不追加事件（回歸測試斷言前後 bytes 一致）。
- roster 必須用章級 roster，不能用書級 `analysis.json` 全量 characters——否則 UI 會建議寫入路徑拒收的 speaker（check 實錘：跨層 roster 斷裂，`speech_web.py:162` 已修）。
- 建議是臨時投影：前端載入/顯示建議絕不產生 dirty；點選建議只產生既有 `assign` dirty，沿 revision/atom 儲存鏈落盤。
- `ambiguous`/`none` 只供顯示/篩選，不得偽裝成可選答案、不得自動套用或自動儲存。`weak` 同為顯示專用（灰階虛線加不可靠標記），點選才產生既有 `assign` dirty；`weak` 永不成為訓練標籤（訓練只吃 `confirmed`）。
- 分類器本體（`voice_classifier`）不讀 `analysis.json` / `target` / `source_annotated` / HanLP sidecar；Web 層讀 roster 供校驗是另一回事，兩者不得混淆。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 非法章節索引（非整數） | HTTP 400；零寫入、零事件 |
| 章節不存在 | HTTP 404（`FileNotFoundError` 轉換，與章節 GET 同口徑）；零寫入、零事件 |
| 正常章節 | HTTP 200 + payload；章節 JSON 與 events.jsonl bytes 不變 |

### 5. Good / Base / Bad Cases
- Good：未確認對話段命中唯一 cue 組合 → `suggested` 附 cue + anchors；人工一點即 `assign` dirty，存檔走既有鏈。
- Base：多說話人碰撞 → `ambiguous` 列 colliding；無命中 → `none`；都只顯示，不可選。僅 supporting 唯一指向 → `weak`（不可靠標記，可點選走既有 assign）。
- Bad：建議端點用了書級 roster → UI 建議的 speaker 被 `speaker-batch` 打回「不在 roster」；必須同章級 roster（本事故已修）。

### 6. Tests Required
- `tests/test_voice_classifier.py`：cue 抽取（confirmed-only、direct-vs-mixed、字形保留、字面 escape、話語末位邊界、稱呼 vs 說話人、衝突/conjunction、確定性、逐書隔離、棄權、`weak` 語義：supporting-only 唯一 → weak、decisive 主導、並列 → ambiguous）+ API 零副作用（章節 JSON / events.jsonl 不變，counts 含 `weak` 鍵）。
- 前端：`RuleSuggestion.test.tsx`（四態區隔含 weak 不可靠標記、anchors/colliding 展開）、`App.test.tsx`（建議顯示不產 dirty、點選走既有 assign、409/stale 不變）；`tsc --noEmit` + `vitest run` + `vite build` 全綠。

### 7. Wrong vs Correct
```python
# Wrong：建議用書級 characters 建規則 → UI 建議寫入路徑拒收的 speaker。
rules = build_voice_rules(chapters, book_characters)

# Correct：章級 roster，與 speaker-batch 同一校驗宇宙。
roster = _roster_for_chapter(store, ci)
rules = build_voice_rules(chapters, roster)
```
```tsx
// Wrong：載入建議即寫 dirty，存檔把模型輸出當人工確認送出去。
useEffect(() => { suggestions.forEach((s) => s.speaker && handleAssign(seg, s.speaker)); }, [suggestions]);

// Correct：建議只渲染；人點了才 handleAssign（assign dirty），存檔沿既有鏈。
{suggestion.status === "suggested" && <button onClick={() => onApplySuggestion(suggestion)}>套用</button>}
```

### 8. Gotcha：NFKC 歸一化空間漂移（2026-09-25 check 實錘）
- **Symptom**：開頭 cue `ん……`/`えへへ` 永遠不命中，規則靜默缺席。
- **Cause**：匹配前做 NFKC，`……`（U+2026）會變 ASCII `...`；pattern 卻寫在未歸一化空間。
- **Fix**：pattern 寫在歸一化空間（`ん\.\.\.`），加全 cue 家族自一致測試守邊界漂移。
- **Prevention**：凡先 normalize 再匹配的管線，pattern 常數必須寫在 normalize 之後的空間，並有測試鎖定。
- **同型延伸（2026-09-25 apriori-coverage 實錘）**：句末 cue 另有標點尾巴盲區——已確認直引實有 `だぞ〜」`（`ch3:263`）、`ねえ……」`（`ch2:146`）被 immediate `cue」` 看不見。Fix：final 家族 pattern 改 `_SPAN_TAIL`（容忍 `。！？!?/.../~/〜/～` + `」`，允許空故既有命中不變）。代價實測：新可見碰撞 cue 使部分 `none → ambiguous`（+31）、`suggested → ambiguous` 1 例（`ch12:196`）；禁止為消數字而回退——ambiguous 附候選仍服務審校，見 §9 成功準則。

### 9. 有序 2-item pair overlay（09-25-apriori-coverage）
- **Scope**：同一 quote-span 內有序 conjunction（`a before b` ≠ `b before a`），只晉升、永不覆寫既有 decisive。任務出處：`.trellis/tasks/09-25-apriori-coverage/`。
- **Signatures**：`quote_spans(norm)`、`span_hits(norm)`（opening 錨起始/ending 錨結尾/inner  span 內）、`ordered_pairs(hits)`、`build_ordered_pair_rules(chapters)`（全書共用，不套 roster）、`suggest_speakers(..., pair_rules=None)`（`None` 時行為與舊版一致）。
- **Contracts**：pair 授權 = 同一 quote-span 共現 + 全域先驗唯一 + 同 speaker `≥2` distinct `chN:segment` anchors（experimental 常數 `_PAIR_MIN_DISTINCT_QUOTES`，Q1 待產品拍板）；overlay 只動非 `suggested`，pair speaker 須與既有 decisive 一致否則 abstain 為 `ambiguous`，多 pair 衝突維持原狀；chapter roster 只在輸出層過濾，全域碰撞永不靜默刪除。
- **實測（21 章 / 2244 candidates，STATE_UNTOUCHED）**：`suggested` 402 → 421（`none → suggested` 11、`ambiguous → suggested` 9，僅 1 例 `suggested → ambiguous` 損失）；pair 單獨貢獻約 +15/−6（ambiguous），其餘來自 §8 TAIL 可見性。
- **Tests Required**：span 抽取（多組保序/嵌套/敘述）、位置語義（opening/ending/lexical っ）、有序方向 key、全域先驗唯一（A2/B1 拒判）、min-2、overlay 晉升/abstain/不覆寫（`tests/test_voice_classifier.py::TestQuoteSpanOrderedPairs`）。
- **Dump（view-only derived cache，09-25-apriori-coverage C 定案）**：`build_speaker_suggestions` 每次構建原子覆寫 `state/<book>/voice_rules.json`（`RunStore` 原子寫契約）；內容 `speaker → sorted [regex]`（decisive 單 cue + 有序 pair 順序近似），**無 anchors、無 `chN:segment`**；matcher 不讀回；章節 JSON/events.jsonl 不寫；state-hash 比對排除此檔；重複構建 bytes 一致（`tests/test_speech_web.py::TestVoiceRulesDump`）。`DEPRECATED by 09-26 R7，現行巢狀見 §10`
- **Wrong vs Correct**：
```python
# Wrong：pair 缺席也跑 overlay，或拿 speaker-level 交集偽造共現。
cand = {sp for pair in all_pairs if sp in speaker_seen_x and sp in speaker_seen_y}
# Correct：同一 quote-span 序列包含該有序 pair，且全域唯一 + min-2 + decisive concord。
cand = {sp for pair, (sp, _a) in valid.items() if pair in seq_pairs and sp in roster}
```

### 10. 標點邊界收緊（09-26-punct-boundary-classifier，direct change）
- **Scope**：同一 span 內再按強終止符分句；跨 span、跨句一律不配對；`『』` span 零命中。任務出處：`.trellis/tasks/09-26-punct-boundary-classifier/`。
- **Signatures**：`_STRONG_TERM = [。．！？!?♪♡☆]`（`voice_classifier.py:59`）；`span_hits(norm) -> list[(display, span_idx, sent_idx, off)]`（`:363`，四元；`『』` 跳過、`「」` 內按 `_STRONG_TERM` 切句）；`ordered_pairs(hits)` 僅同 `(span_idx, sent_idx)` 組內配對（`:403`）。PUCT SSOT（B）：`_PUCT_TERM_CORE` 唯一裸字面（`:60`），`_SPAN_TAIL`/`_STRONG_TERM`/dump 收斂類全 f-string 組合；`_expand_punct()`（`:76-90`，進 `__all__`，`$SPAN_TAIL`/`$PUCT_TERM`/`$STRONG_TERM` 長度降序 replace）；choke points＝`Cue.__post_init__`＋`_CUE_PATTERNS` 構建。
- **Contracts**：`INLINE_CONT` / `WEAK_TERM`（延長波線類）不分句，首版不引入權重；dump 巢狀 `{"speakers": {…}, "__punct__": {"PUCT_TERM","SPAN_TAIL","STRONG_TERM"}}`（B 定案），speaker 串 `$` 佔位形（pair 類 `[^$PUCT_TERM」』]*?`），byte 確定，view-only，matcher 不讀回；`normalize_text` 不動。檢視稱謂：speakers 內分「單 cue 式」與「pair 順序近似式」，勿稱整檔可執行 regex。
- **實測**：`240/469/52/1273 → 245/466/50/1273`（+3 跨波多江秀一/羽根田あやめ，LOSS=0，stop rule 未觸發；state 漂移下複跑同結論）。PUCT 後複跑 `225/483/53/1203 → 230/480/51/1203`，LOSS=0，matcher 零變。
- **Tests Required**：`test_cross_span_pair_eliminated`（`「はあ」「そうだろ」==[]`）、`test_real_multi_quote_segments_zero_cross_span`（`ch11:393/ch12:9/ch4:79`）、`test_pure_daii_quote_not_authorized`（純 `『』` 鎖死）、`test_dump_punct_roundtrip`（`$` 形展開等價＋`re.compile` 合法）、`test_punct_literal_single_source`（core 字面單一來源 grep 斷言）。
- **`$` 模板註記**：dump 中 speaker 串為模板（`$SPAN_TAIL`/`$PUCT_TERM`/`$STRONG_TERM` 佔位）非可執行 regex；驗收/編譯前先經 `_expand_punct()` 展開，展開後語義與現行等價（roundtrip 測試鎖定）。

## 14. MISC 虛擬說話人（09-26-misc-speaker-dropdown：雜角只手動指派）

### 1. Scope / Trigger
- Trigger：對話審校需一個「出現一兩次零散角色集合」手動歸屬桶；旁白（narration）與空（未定）皆不可兼任。任務出處：`.trellis/tasks/09-26-misc-speaker-dropdown/`（方案 A：前端虛擬選項 + 後端放行特例，零遷移、僅未來手動用）。

### 2. Signatures
```text
MISC_SPEAKER = "MISC"          # SSOT 歸 voice_classifier.py；speech_web.py 反向 import（禁反向依賴）
MISC_LABEL   = "MISC（雜角）"   # 前端顯示；寫入值恆 "MISC"
POST /api/v1/chapters/{chapter}/speaker-batch  # assign/confirm 收 MISC；其餘校驗不變
```

### 3. Contracts
- 前端：`SpeakerCombobox` options 尾加虛擬項（Bulk 共用同一元件）；`FilterBar` 說話人篩選尾加；`speakerDisplayLabel("MISC")` 回 label；`emptyLabel` 維持「未定」；roster 空亦顯示；搜尋 `label.includes` 自然命中；`1-9` 快選沿既有契約。
- 後端寫入：`_roster_sources` 併入 MISC（assign 通過）；`_resolve_canonical("MISC")` 首行直回（confirm 通過）；`conf=1.0 status=confirmed`；與 narration（strip-meta）零交叉。
- 永不自動建議：`build_voice_rules` / `build_ordered_pair_rules` 跳過 MISC 引文（**roster 為空亦跳過**——空 roster 舊 `if roster_sources:` 守衛會放行全量，此為 09-26 實錘洩漏根因）；`_top_speakers` / pair overlay 顯式排除 MISC；dump 寫前 `dump.get("speakers", dump).pop(MISC_SPEAKER, None)`（巢狀/扁平雙形狀相容，見 §10 B）。
- `RuleSuggestion` / `CharacterInspector` / prompt 模板 / roster 構建零改動。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| assign/confirm `MISC`（舊服務未重啟） | 400「不在 roster」→ 重啟 `web` 進程（實錘：repo 碼在位但常駐進程是舊碼） |
| MISC 已確認段參與 rule 構建 | 靜默排除，不進 rules/dump/suggestions |
| dump 形狀變更（扁平↔巢狀） | 防禦 pop 必須跟形狀走；`dump.get("speakers", dump)` 雙相容 |

### 5. Good / Base / Bad Cases
- Good：行內下拉選 MISC → `assign speaker=MISC` 落盤；Filter 選 MISC 命中該段。
- Base：空 roster 章仍顯示 MISC 可指派；舊章無 MISC 段零影響（revision 不變）。
- Bad：dump 出現 MISC 鍵（本事故：`build_voice_rules(chapters, [])` 空 roster 零過濾 → MISC 確認段變 decisive cue → dump 洩漏）。

### 6. Tests Required
- `tests/test_voice_classifier.py::TestMiscSpeakerExclusion`：MISC 確認段後 dump 無 MISC 鍵（含空 roster 調用）、`suggest_speakers` 永不回 `speaker=MISC`（suggested/weak/ambiguous/none 全斷言）、pair rules 無 MISC。
- `tests/test_speech_web.py`：assign/confirm MISC 成功、空 roster 下 MISC 可 assign、dump 端到端無 MISC、`TestVoiceRulesDump` 既有形狀斷言不破。
- 前端 `App.test.tsx`：行內下拉含 MISC、Filter 含 MISC、空 roster 顯示 MISC。

### 7. Wrong vs Correct
```python
# Wrong：dump 防禦寫死單一形狀，形狀一變即靜默失效（或 KeyError）。
dump["speakers"].pop(MISC_SPEAKER, None)   # 扁平形即 KeyError
dump.pop(MISC_SPEAKER, None)               # 巢狀形即靜默洩漏

# Correct：雙形狀相容（09-26 實錘：punct lane 並行把 dump 改巢狀當天命中）。
dump.get("speakers", dump).pop(MISC_SPEAKER, None)
```
```python
# Wrong：只靠 roster 過濾擋 MISC；dump 用 build_voice_rules(chapters, []) 空 roster 調用即全洩漏。
quotes = [q for q in quotes if q[2] in roster_sources] if roster_sources else quotes

# Correct：MISC 排除與 roster 過濾正交，空 roster 亦排除。
quotes = [q for q in quotes if q[2] != MISC_SPEAKER and (not roster_sources or q[2] in roster_sources)]
```

## 15. Apriori 通用挖掘核心（09-27-apriori-refactor，全改）

### 1. Scope / Trigger
- Trigger：口頭禪舊滑窗用 occurrence 計數（同段 68 次灌成 12 規則，`ジャパニーズ` 2 段被擠出）；有序 pair 是手寫方向 key，非序列挖掘。任務出處：`.trellis/tasks/09-27-apriori-refactor/`（主上全改拍板＋選 A 接受 4-maximal 收斂）。

### 2. Signatures
```text
trans_novel/agents/apriori.py          # 泛型 core：零 CJK 字面（grep 斷言鎖死）
  Transaction(items: frozenset[str], anchor: str)
  SequenceTransaction(sequence: tuple[str,...], anchor: str, speaker: str = "")
  mine_frequent_singletons(transactions, min_support_count) -> dict[str, set[str]]
  prune_subsumed_strings(item_to_anchors) -> dict[str, set[str]]
  mine_frequent_sequences(transactions, min_support_count, max_len=3) -> dict[tuple[str,...], set[str]]
trans_novel/agents/voice_classifier.py # 日語 adapter：NFKC／n-gram／位置抽取
  _habitual_ngrams(norm) -> set[str]    # 段內去重候選集
  _extract_habitual_phrases(quotes_by_speaker) -> list[(phrase, speaker, anchors)]
  _sequence_transactions(chapters) -> list[SequenceTransaction]  # 同 span 同句一條
```

### 3. Contracts
- support 一律 distinct anchor 計數（段內重複只貢獻 1；序列多 boundary 單元回壓同一 `ch:seg`）；`min_support_count` 皆 distinct 口徑。
- 閉包剪枝：同支持 anchor 集的子串／子序列不輸出（`prune_subsumed_strings` 子串等集剪枝；序列含等集子序列剪枝，留 maximal）。
- adapter／core 邊界：分詞／正規化／候選／位置屬 adapter；頻繁／閉包／序列屬 core（core 禁 NFKC／n-gram／日語字面，英文 docstring 是刻意例外）。
- Freeze：`build_voice_rules`／`suggest_speakers`／`rules_to_regex_dump` 簽名＋回傳形狀；overlay abstain 語義；dump 巢狀＋`__punct__`；`ordered_pairs`／`span_hits` 邊界語義不動。行為允許變（全改代價）：逐章重跑＋stop 重估為必做門檻。
- 口頭禪錨點 = 全部包含短語的確認直引（sorted 去重，不只首段）；撞通用文法 cue 名保留文法規則。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| 單段 68 次重複 | 只計 1 distinct 支持，不灌榜 |
| 同支持子串（如 `、今日だろ` vs `、今日だろ」`） | 只輸出 maximal 形 |
| 跨 span／跨 STRONG_TERM | 不配對（boundary transaction 隔離） |
| core 出現 CJK | `TestCoreHasNoJapaneseLiteral` 紅 |

### 5. Good / Base / Bad Cases
- Good：ベラベラ族 12 灌榜→4 maximal（支持 8–10 段）；ジャパニーズ 2 段入選。
- Base：新舊有序規則 9／9 keys＋anchors 全一致；逐章 base-vs-pair Δ=0，stop 維持。
- Bad：拿 occurrence 排序截前 12（舊病）；core 寫 NFKC／日語字面（破邊界）；改 dump 形狀或 overlay 語義（破 freeze）。

### 6. Tests Required
- `tests/test_apriori.py`：distinct 支持、等集子串剪枝／異集保留、序列方向區分、distinct anchor（非 transaction 計數）、非連續子序列、core 零 CJK（合成無語言 fixture）。
- `tests/test_voice_classifier.py`：maximal＋全錨點、distinct（同段重複不灌榜）、家族收斂、跨段短語入選；既有 position／overlay／dump／MISC 全綠。

### 7. Wrong vs Correct
```python
# Wrong：occurrence 計數＋出現次數排序（同段重複灌榜）。
counts[g] = counts.get(g, 0) + 1  # 每滑窗位置 +1

# Correct：段內去重為集，core 按 distinct anchor 計支持。
Transaction(items=frozenset(_habitual_ngrams(norm)), anchor=f"{speaker}#{idx}")
mine_frequent_singletons(transactions, _HABITUAL_MIN_RECUR)
```

> Gotcha（09-27 實證）：固定 5–8 字窗下，68 字連續重複的不同窗口支持不全等（8 vs 10 段），同支持剪枝只能收斂到 4 maximal 而非單一；引號邊界字另產變體。主上選 A 接受 4-maximal 結案；要單一需引號剝離＋可變長 maximal-repeat（另案）。

> Oracle 複審・呈現分組備案（09-27 ora-1）：同族不同支持（如ベラ 8／10／10／9，差集段 `ch4:173/186` 有內文無開頭式）與前綴鏈（如 `「波多江く` 21 vs `くん` 20，差集 `ch6:135` 實為「くぅん」；`ちゃ` 52 vs `ちゃん` 51，差集 `ch5:78` 實為「ちゃーん」）**不可合併刪項**——短詞覆蓋的正是長詞沒有的變體段。方向：視圖按「重複串／稱呼」分組，組內保留原 regex＋支持＋錨點可展開（如 `ベラ(ベラ)+` 只配做組標題）；`$XXXX` 模板暫不加（`$` 為標點語義專用）。成功＝組數縮、子項／錨點／四態不變；任一漂移即停。

> Oracle 複審・適用邊界（09-27 ora-1）：seq Apriori **適用有界**——適合找本書已確認直引的重複字面＋既定 cue 順序（如 `ch5:263/ch6:194`「はあ…俺」同句非相鄰），不適合當「日語詞法」或已驗證習慣。已知缺口：① 5–8 字窗切殘詞（召回可、命名不可）；② 專屬≠口癖（`莉々子ちゃん` 51 段實為稱呼聽者；`波多江くん` 混梅屋敷 2 段）；③ core 挖至 len 3、出口只用 len 2，本書 pair 增益 Δ=0（不錯判，只是不值擴大）。分類器不讀 HanLP sidecar 是硬契約且有實證支撐（sidecar 切碎 `ch5:78`「莉々子／ちゃーん」、`ch6:135`「あた／し」），非包袱。後續實證方向（另案）：內存逐章 held-out，對比「文法」vs「文法＋字窗」新增正確／錯誤；淨新增 ≤0 或新增錯誤即停。

## 16. refine 錯誤可追溯：web_error 事件 + code/log_ts（09-28-frontend-missing-orig-spelling）

### 1. Scope / Trigger
- Trigger：refine apply 報裸 `ApiError: missing_orig_spelling`，後端無日誌、前端無位點，用戶被迫復現。任務出處：`.trellis/tasks/09-28-frontend-missing-orig-spelling/`。

### 2. Signatures
```text
POST /api/v1/glossary/refine/research
POST /api/v1/glossary/refine/apply
_log_web_error(store, endpoint, *, term, code, message, revision) -> dict  # 包 log_event try/except，寫失敗吞掉不改主語義
ApiError += code?: string; logTs?: string  # frontend/src/api.ts；request() 自錯誤 JSON 解析 code/log_ts
```
- `endpoint ∈ {"refine_research", "refine_apply"}`；`term` 盡力提取（apply 缺 source 時回 `""`）；`message ≤ 200 字`；`revision` 缺省 `""`。
- 錯誤包形狀：`{"error": <原樣不動>, "code": <snake碼或原樣>, "log_event": "web_error", "log_ts": <ts>}`；`error` 欄位原樣保留，舊前端只讀 `error` 不破。

### 3. Contracts
- 兩個 refine handler 的**所有**失敗分支（400/409/503/500 + 未捕獲異常轉 500）先 `log_event("web_error", endpoint/term/code/message/revision)` 再回包；成功不記（防膨脹）。proposal/target/note 只記長度不記全文（`content_len` 模式）。
- research handler 必有 `try/except ValueError → 400 / except Exception → 500`（此前裸奔斷連接）；apply 沿既有 except，只補日誌。
- 前端錯誤條：`ApiError <status> (<code>) · 已记日志 <logTs>`；無 code/logTs 回退原樣（兼容舊包）。
- 不新增 state 文件（沿 §1 禁令，複用 `events.jsonl`）；不碰鎖/DB 路徑；`log_ts` 與行 `ts` 同格式（`timespec="seconds"`），`grep web_error` 即定位。

### 4. Validation & Error Matrix
| 條件 | 行為 |
|---|---|
| refine 任一失敗分支 | 先寫 `web_error` 行再回包（含 code/log_ts） |
| research 未捕獲異常 | 500 + 日誌（不斷連接） |
| `log_event` 寫失敗 | 吞掉，主流程語義不變 |
| 舊前端收新包 | 只讀 `error`，顯示不破 |

### 5. Good / Base / Bad Cases
- Good：apply 400 回包帶 `code=missing_orig_spelling + log_ts`，`events.jsonl` 有同 ts 的 `web_error` 行，下次免復現。
- Base：無 code 舊錯仍渲染原樣。
- Bad：為追溯新開 `web_errors.jsonl`（需鎖/清理治理，否決）；把 proposal 全文記入事件（膨脹，否決）。

### 6. Tests Required
- `TestGlossaryRefineEndpoints`：apply 400 含 code/log_event/log_ts + `web_error` 行欄位齊；409 也記；research 異常 → 500 + 日誌；research ValueError → 400。
- `RefineChat.test.tsx`：400 顯示 `400 (code) · 已记日志 <ts>`；舊錯回退。

### 7. Wrong vs Correct
```python
# Wrong：失敗分支直接回包，無日誌、無位點（本次事故）。
except ValueError as e:
    self._json(400, {"error": str(e)})

# Correct：先記 web_error 再回包，包帶 code/log_ts。
info = _log_web_error(self.store, "refine_apply", term=term, code=str(e), message=str(e), revision=rev)
self._json(400, {"error": str(e), **info})
```

## 17. 術語審校狀態機：保存／裁決／確認三步解耦（2026-10-01，task `10-01-term-review-state-ui` 已落地）

> 取代同日稍早的「P1 後現行契約」as-is 記錄（該記錄所述 fix 設 keep、refine 恆
> `keep_set:true`、resolve 設 keep 的耦合行為已由本任務拆除）。狀態機依 PRD
> R1-R7 落地：`conflict → resolved → confirmed` 分步，不可一步跳過。

### 1. Scope / Trigger

- 觸發：任何改動 glossary Web 寫入端點（fix / resolve / refine apply / confirm / unconfirm / retire）、`retire_unreviewed`、未決衝突投影或術語工具條的工作。
- 語意軸（三件事正交，UI 不得互相假稱）：
  - **保存** = 寫欄位（fix_all，manual upsert；不改 keep、不動衝突）
  - **裁決** = 選定最終 target、關閉同 source 全部未決 `term_conflicts`、置 `status=ok`（不設 keep）
  - **確認** = 只切 `glossary.keep`（`keep=1` 即「詞條已確認」，收緊後不再是單純白名單）

### 2. Signatures (API / DB)

```text
POST /api/v1/glossary/fix              # fix_all → upsert_term(manual=True)；keep_set=False 恆定（R2）
POST /api/v1/glossary/resolve          # resolver.resolve → resolve_term + mark_conflicts_resolved；不設 keep（R2）
POST /api/v1/glossary/confirm          # 只 set_keep(True)；守衛：存在(404)→未退役(400)→未決=0(400)→revision(409)
POST /api/v1/glossary/unconfirm        # 只 set_keep(False)；守衛鏈同 confirm
POST /api/v1/glossary/refine/apply     # Refiner.apply；upsert_result=conflict 時清 keep=0，其餘不動 keep（R3）
GET  /api/v1/glossary                  # 每詞附 open_conflict_count（term_conflicts resolved=0 計數，R5）
glossary.keep                           # 確認標記（R2 後新語意；由 confirm/unconfirm/CLI glossary-keep 寫）
term_conflicts.resolved                 # 逐筆衝突是否已裁決（0/1）
```

### 3. Contracts

- **R1 合法動作投影**（前端工具條按此顯示，服務端同樣守衛）：未退役且 `open_conflict_count>0` → 僅「處理衝突」；未決=0 且 keep=0 → 僅「確認」；未決=0 且 keep=1 → 僅「取消確認」；`retired` → 無動作。**「可否確認」以未決數為準，不以 `status==ok` 推導**（`merge_absorb` 可記衝突而 status 仍 ok，`store.py:1136-1150`）。
- **R3**：僅 `refine/apply` 實際回 `upsert_result="conflict"` 才清原 keep=0；研究、備註/note_only 對齊、同譯 unchanged 一律**不動 keep**（保留原值，非隱式 confirm）；回包 `keep_set` 恆 `False`。
- **R4**：`retire_unreviewed` 跳過未決衝突 >0 的詞；待裁決詞不被當「不保留」停用。
- **R6**：狀態動作收斂到 `TermToolPanel`「選中詞」分組（NLP Fix／研議留詳情區）；A2UI SSOT 先行更新（`term-review.a2ui.json` `TermSelectionActions`）。暫時不可操作（saving／stale／有草稿）禁用並說明原因；成功刷新後才移動選中（`runSelectedAction` await action 回 true 才 transfer）。
- 環境／憑證：不引入新 env key；Web 基本讀寫免 API key，LLM refine 缺 key 時回 503（沿 §10）。

### 4. Validation & Error Matrix

| 路徑／條件 | HTTP 與持久化結果 |
|---|---|
| `confirm`/`unconfirm` 未知 term | 404、零寫入 |
| `confirm`/`unconfirm` 已退役 | 400、零寫入 |
| `confirm`/`unconfirm` 未決 >0 | 400、零寫入（不可從衝突直接確認，AC1） |
| `confirm`/`unconfirm` revision 過期 | 409 `{status:"stale"}`、零寫入 |
| `fix` 保存 | 落欄位；keep 不變、未決數不變（AC2） |
| `resolve` 成功 | 衝突全 resolved=1、`status=ok`、**keep 不變**（AC1：裁決後 keep 仍 0，須另按確認） |
| `resolve` 未知 term | 404、零寫入 |
| `resolve` 已退役 | 400、零寫入（退役詞不可復活；守衛只在 Web handler，共用 `resolver.resolve` 供 CLI 語意不動） |
| `resolve` 未決 = 0 | 400、零寫入（無衝突可裁） |
| `resolve` revision 過期 | 409 `{status:"stale"}`、零寫入 |
| `refine/apply` 不同 target | 200 `upsert_result="conflict"`；原 target 不變、未決+1、keep 清 0（AC3） |
| `refine/apply` 同譯/note_only 對齊 | 200 `unchanged`；keep 不動 |
| `retire_unreviewed` 遇待裁決詞 | 跳過，不退（AC4） |

### 5. Good / Base / Bad Cases

- **Good**：keep=1 詞經研議寫入新衝突 → keep=0、未決+1 → 「處理衝突」裁決 → status=ok、未決=0、keep 仍 0 → 「確認」→ keep=1。
- **Base**：`status=ok` 但未決 >0（merge_absorb 遺留）→ 列表仍只顯示「處理衝突」（AC5）。
- **Bad（禁止）**：從衝突狀態直接調 confirm（400）；resolve 順手 set_keep；fix/refine 隱式確認；把 `keep_set` 解讀為「譯法已套用」（conflict 時原 target 未變）。

### 6. Tests Required (assertion points)

- `tests/test_speech_web.py::TestGlossaryConfirmUnconfirm`：payload `open_conflict_count`、confirm/unconfirm 成功落 keep、404/退役 400/未決 400 零寫入/409 零寫入。
- `TestGlossaryRefineEndpoints::test_apply_with_confirm_lands_and_keep`（conflict：keep=1→0、keep_set=False）、`test_apply_unchanged_preserves_keep`（同譯不動 keep 雙向）。
- `TestGlossaryWriteEndpoints::test_fix_lands_in_db_and_keep`（fix 落庫、keep=0）、`test_resolve_marks_term_ok_and_conflicts_resolved`（resolve 不設 keep）。
- `tests/test_glossary_review_loop.py::TestRetireUnreviewed::test_retire_unreviewed_skips_open_conflicts`（R4）。
- 前端 `GlossaryGrid.test.tsx`：待裁決只顯示處理衝突、裁決後 keep=0 且選中移下一列。

### 7. Wrong vs Correct

```python
# Wrong：resolve/refine/fix 順手 set_keep——確認與裁決/保存耦合，衝突一步跳確認。
resolver.resolve(...); gstore.set_keep(term, True)

# Correct：各端點只改自己狀態；確認唯一入口 = confirm 端點（未決=0 守衛）。
resolver.resolve(...)   # 只關衝突 + status=ok
# → UI「確認」→ POST /glossary/confirm → set_keep(True)
```

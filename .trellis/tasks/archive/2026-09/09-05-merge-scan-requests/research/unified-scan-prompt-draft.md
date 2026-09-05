# 統掃 prompt 草案（migration 用，pilot-validated 形狀）

## 第一性原則

- digest 輸入是 analyzer 輸入的嚴格子集（同 `source[:8000]` 窗，`analyzer.py:737-744` vs `synopsis.py:30-32`）；差異只在輸出（200 字文本 vs JSON）。合併 = 同一輸入多一輸出欄，無信息損失。
- digest 原獨立 persona（梗概员）無獨立輸入依賴，可折疊為 analyzer system 末一條欄位指令。

## 對抗性審查

| 風險 | 緩解（證據） |
|---|---|
| digest 被長 JSON 任務稀釋注意力，變空/超長 | pilot 3/3 非空且 161/187/145 字（`research/pilot-3chapters.md`）；欄位放頂層首位，先寫短文本 |
| 新 JSON 範例破靜態守衛 | 不加第二個 JSON 範例，只用散文描述欄位（守衛：`tests/test_glossary.py::test_analyzer_json_examples_are_valid_json`，見 prompts-conventions §9） |
| `$` 佔位殘留 | 常量經字串串接進模板本體（同 `_ANALYZER_BILINGUAL_POLICY` 模式，prompts-conventions §5），不用 render 後追加 |
| normalize 白名單丟 `digest` | 先取 digest 再進 `normalize_chapter_evidence`（pilot.py:149-150 同式），whitelist 不動 |
| 指紋全失效致整書重掃一次 | 預期內一次性成本；`action_fingerprint`（`understanding.py:82`）消息重構即生效 |

## geju 判斷

- Thesis：統掃不是新 prompt，是 analyzer 模板 + 一條欄位指令；殺獨立 digest 模板調用（保留模板防回退），persona 身份句不動。
- Confidence：HIGH（pilot PASS 即驗證體）。
- Kill list：`_map_chapter_evidence` 內 `digest_chapter` 並行支（`understanding.py:353`）；digest-only 快捷改統掃-only。

## goudi 落地

- Verdict：go（最小步 = 常量 + 串接 + 解析 3 行 + 落盤 2 行）。
- Stop rule：digest 連續空/超長 → 回退 `digest_chapter` 單請（模板保留不斷）。

## 草案（prompts.py 差分形）

```python
# 統掃 digest 欄位（與 _ANALYZER_BILINGUAL_POLICY 同模式：串接進模板本體，
# $src_label/$tgt_label 經 render() 解析；禁止 render 後追加含 $ 佔位的常量）。
_UNIFIED_DIGEST_FIELD = (
    "\n【額外產出：章節梗概 digest】\n"
    "輸出 JSON 頂層首欄新增 \"digest\"：$tgt_label 梗概，不超過 200 字，"
    "交代本章關鍵情節推進、登場人物及其處境、重要信息或轉折，去除細枝末節，"
    "須具 high entropy、有鑑別度、能分辦本章與本書其他章節；"
    "以流利 $tgt_label 散文書寫，純正文，不含解釋或標籤。"
)

# ANALYZER_CHAPTER_SYSTEM 末尾：
#   + "}\n"
#   + "$target_rules"
#   + _UNIFIED_DIGEST_FIELD      # ← 新增，顶层首欄指令；不加第二個 JSON 範例
# ANALYZER_CHAPTER_USER 不動。INLINE_ANNOTATION_RULE 照舊 render 後追加。
```

解析端（`analyzer.py` / `understanding.py`，示意）：

```python
parsed = self._ask_json(system, user, tier="cheap")   # system 含統掃欄
digest = str(parsed.get("digest", "") or "")[:200]    # 先取，後進白名單
scope = normalize_chapter_evidence(source_text, parsed)  # whitelist 照舊丟未知鍵
# 落盤：loaded[ci].meta["source_digest"] = digest；chapter_analysis = scope
```

## 與 pilot 差異說明

- pilot 用 render 後追加英文常量（驗證用，最小改）；生產版改串接本體 + `$tgt_label` 解析 + high-entropy 子句（取自 `CHAPTER_DIGEST_SYSTEM:1052-1053`），形狀一致，措辭升級。
- tier cheap 不變；digest 原 fast 升檔成本 pilot 已吸收（9 次呼叫內）。

# Design — prepare/understand ruby 注音抽取與語義陷阱感知

> **LEGACY**：v1 設計快照存於 `research/planning-v1-legacy.md`。
> **Deprecated by** 2026-09-13 revalidation（`research/ruby-revalidation.md`）。

## 第一性原則

回到根本：這個任務到底解決什麼問題？

- **真問題**：DOM ruby 的 base pairing 與 occurrence 身分在 ingest 後遺失。inline `〘reading〙` 已進 LLM prompt，但 base 邊界（哪個漢字被注音）與 occurrence 身分（同 surface 不同 reading）在 bearing 字串中不可逆。
- **最小可驗證單元**：在 DOM walk 當下（`_segment_content` 的 `raw_length`）保存 ruby occurrence metadata，使 base 邊界與 reading 可檢視、可重組。

## geju — 格局打開：target 與 options

### Target（理想態）

- ruby occurrence 在 DOM walk 當下保存為 `Segment.meta["epub_ruby"]`（最小 shape 候選見「候選 shape」一處，未凍結）。
- 長段 split 後首段保留 metadata，續段由既有 group 走法重組（**非**直接呼叫 `AnnotationService`）。
- `ruby_sense_divergence` 具名可檢索欄位（非 note 前綴；型別未定）。
- glossary reading 回填走既有 `Refiner` 路徑，不另造新寫入權威。

### Options（3 條，geju 格局）

| 選項（canonical label） | 描述 | 代價 |
|---|---|---|
| **Conservative path（僅 prompt）** | 只在 analyzer prompt 加 `ruby_sense_divergence` 欄位說明，不改 ingest。 | 不解決 base pairing 遺失；LLM 只能從 `eff` 字串猜 base，不可靠。 |
| **Clean target（全面 DOM 證據管道）** | 一次性實作 ingest metadata + analyzer 欄位 + glossary 回填 + prompt 改動。 | 一次改動面大；prompt 改動影響全書分析。 |
| **Staged clean path（先 proof 再接，推薦）** | P0 驗證 gate（DOM collision / partial / multi-rt / first-find）→ P1 ingest 留證 → P2 輸入接線 → P3 具名 schema 與 glossary 建議/確認 → P4 固定語料語義評估。 | 階段多、週期長；每階段可獨立驗收。 |

**推薦 Staged clean path**：因**未知契約尚未證明**（base 起點、occurrence 身分、semantic projection 皆未實證），先 P0 proof 再逐階段接線；P0 未通過不進 P1。
> 不用「diff 大＝風險高」這種空想理由；推薦依據是**契約未證明**，而非改動面大小。

## trap + kill / merge / preserve / defer

### Trap（v1 的陷阱）

- **Trap 1**：v1 假設 `extract_ruby_map(source)` 可從 source 字串 derive base 邊界。實證：bearing 字串不含 base 起點（DOM collision），derived 路徑不可靠。
- **Trap 2**：v1 假設 marker 串接 = 完整讀音。實證：partial 標音（`梅〘うめ〙屋敷櫻子〘こ〙`）串接只得 `うめこ`（部分注音），DB 中 `梅屋敷櫻子` 的 reading 為 `うめやしき`（不同值）。
- **Trap 3**：v1 假設 bool 欄位可穿透 normalize。實證：`_clean_field(True)` 和 `_clean_field(False)` 都回 `""`（bool 被清空）。

### Kill / Merge / Preserve / Defer

| 決策 | 處置 | 理由 |
|---|---|---|
| `extract_ruby_map(source)` 純函式 | **Kill** | bearing 字串不可逆 base 起點；改為 DOM walk 當下保存 metadata。 |
| `seed_glossary` 的 `source_text` 參數 | **Merge** 進既有 `Refiner.research(source, existing_entry_context)` 路徑 | 兩 seed caller 皆全書層，無章級 source；reading 回填走既有 Refiner 路徑。 |
| `ruby_sense_divergence` 具名欄位 | **Preserve** | 具名可檢索，不用 note 前綴冒充 machine 欄位；**型別未定**（既有 `_clean_field(bool)` 清空僅反證原設計，不能推導唯一正解是 string bool），projection 待 P0/P2 研究後定案。 |
| `meta.epub_ruby` 的 `items` 是否含 base marker 範圍 | **Defer**（P0 驗證後決定） | 待 P0 構造 DOM 樣本證明後才凍結 shape。 |
| 多 `<rt>` 與 nested 呈現 | **P0 驗證**（非 YAGNI 延後） | 無語料頻率證據，不能以「罕見」延後；P0 包含 multi-rt fixture，nested 是否支援由實際 fixture 決定並明示結果。 |

## 既有 group ownership / dataflow / contracts

### Group ownership

- **沿用既有 head+cont 原段落群組的資料契約與走法**：`AnnotationService.annotation_contexts_for_segments`（`pipeline/annotations.py:61-105`）是處理 `epub_annotations`/`noteref` 的服務，**不接受 `epub_ruby`**；`align_segment_annotation`（`:175-219`）是**已譯完的注釋對齊**（可呼叫 LLM / 寫 store），**不是 ruby prepare/render 路徑**。
- **不直接呼叫上述注釋服務處理 ruby**：ruby consumer 借既有 group 走法（head 段保 metadata、cont 段重組），自組 `group_source` 並驗證 span；不擴大注釋 registry、不引入翻譯/寫入副作用。
- **split 保持不變**：`split_long_segments`（`segmenter.py:69-107`）保首段 anchor/meta、續段 cont=True；`assemble/html_renderer.py:512-536`、`epub_writer.py:430-448`、`writer_common.py:95-110` 相同 group 契約。
- **重要收斂**：選 group metadata，不另造逐 segment spans rebase。

### Dataflow（精確）

```
DOM ruby raw boundary（_segment_content 的 raw_length 握 base 起點）
  ▼
_normalize_html_text 的 raw→normalized boundary map
  ▼
head Segment.meta 候選 epub_ruby（source_length + items；shape 未凍結，見「候選 shape」）
  ▼
既有 split（head 段保 metadata/anchor、cont 段 cont=True，邊界不變）
  ▼
新增最小 ruby evidence 組字串處理（借既有 group 走法：head+cont 重組 group_source、驗 span）
  ▼
既有 Analyzer / Refiner 的 context 輸入（reading 提案走既有 Refiner.research/apply）
```

- 不改 `source` / `eff` / segment 邊界。
- **不直接呼叫 `AnnotationService` 處理 ruby**（該服務只處理 `epub_annotations`/`noteref`）；ruby consumer 自組 group_source 並驗 span。

### Contracts（不變式）

- **不改 `source`/`template` 儲存格式**：ruby 仍留 `source`，供組版。
- **不改 raw 與 eff 既有契約**：`eff = source_annotated or source` 不變。
- **不呼叫 assembler private helper 倒置分層**：純 group helper 只有真實多 caller 才評估抽取。
- **不新增獨立 DB 欄位**：`ruby_sense_divergence` 以具名 evidence 欄位承載（型別未定，待 P0/P2 研究），不加 `GlossaryTerm` 新欄位 / DB 欄位。

## 候選 shape（未凍結，待 P0 驗證）

```python
meta.epub_ruby = {
  "source_length": int,  # len(group_source)，不是字串
  "items": [
    {"source_start": int, "source_end": int, "reading": str},
    ...
  ]
}
```

- `source_length` 為整個 normalized-bearing 原段落的 `len(group_source)`，不是字串。
- `base` 由 `group_source[start:end]` 取得。
- `list` 順序為 ruby ordinal。
- 長段 metadata 只保 head，在 consumer 重組驗證。
- **base 是否需 marker 範圍 / 多 rt 及 nested 呈現**：待 P0 驗證後決定，不先新增冗餘 base 欄。

## Tradeoff / First Falsifier

- **Tradeoff**：`meta.epub_ruby` 增加每章 JSON 體積（每個 ruby occurrence 一個 item）；換取 base 邊界與 occurrence 身分可檢視。
- **First Falsifier**：若 P0 構造 DOM collision 樣本（`A梅〘うめ〙` vs `A梅〘うめ〙` 同 bearing），驗證 metadata 可區分 base 起點——若 metadata 也無法區分，則此方案不成立，需重新設計。

## 非目標

- 本次規劃／P0 不改 `state/` 或真 DB；未來產品正常 prepare 持久化與經確認的 glossary 寫入，不在此禁止範圍。
- 不自動舊書 migration。
- 不改翻譯結果。
- 不新增獨立 DB / LLM / vote / 專門 prompt 單元測試檔。
- 不為 prompt 加單測（遵循 ORCHESTRATION 約束）。

## Rollback（不做破壞性操作）

- **本次只動規劃 / research，無 live 資料變更**：本輪改動限於 task 文檔與 research 檔，未動 `state/`、真 DB、產品碼。
- **未來回退**：需先保存受影響的檔案 / 樣本（時間戳備份或 patch），並驗證相容性後再回退；**無破壞性操作授權**（`git reset --hard`、`git clean`、`git push`、`git rebase` 皆不做）。
- 不聲稱「`git revert` 即可完全回退且舊 metadata 不影響舊版」——此為未實證推論。

## 設計標籤與信心

| 設計決策 | 標籤 | 信心 |
|---|---|---|
| `meta.epub_ruby` shape（source_length + items） | [INFERRED] | MED（候選，待 P0 驗證） |
| group ownership（head meta + cont group 走法） | [KNOWN] | HIGH（既有 `segmenter`/`assemble` group 契約，程式事實） |
| `_clean_field(bool)` 清空 | [COMPUTED] | HIGH（probe 實測 `clean_bool '' ''`） |
| `ruby_sense_divergence` 型別未定 | [INFERRED] | MED（`_clean_field` 清空僅反證原設計；「正解是 string bool」是推論，未定案） |
| ruby reading 提案接入既有 Refiner 路徑 | [INFERRED] | MED（Refiner 已存在；ruby occurrence context 接線尚未實作） |
| Staged clean path（推薦） | [FRAME] | LOW（格局判斷，非實證；[FRAME] 上限 LOW） |

> 設計標籤說明：[KNOWN] 專案事實 · [COMPUTED] 計算推導 · [INFERRED] 推論 · [FRAME] 符號框架 · [GUESS] 無依據。
> 信心規則：[FRAME]/[GUESS] 上限 LOW；候選設計一律 [INFERRED · MED]；只有程式/實測才 [KNOWN]/[COMPUTED]。
> **不把推薦標為已實作**：所有設計為候選，待 P0 驗證 gate 通過後才凍結。

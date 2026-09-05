# Character pragmatics fields + dialog attribution

## Goal

角色語氣從 `note` 自由文本升級為 `analysis.json` characters 內結構化 `pragmatics` 欄（不新增 JSON 檔）：用語言學/語用學 guideword 分類 source voice，並產出 target language 可執行生成規約。translation / polish / review / QA 全鏈消費同一份角色語用檔；原文 segment 以 `meta` 標說話人歸屬（AI 預填＋人工複核），翻譯按說話人重生成符合語境的目標語語氣。

## Background（confirmed facts）

- `trans_novel/agents/analyzer.py:33-45` `_CHARACTER_FIELDS` 無語用結構欄；自稱/稱呼/語氣現全塞 `note`（俺、flat/片假名あたし/アタシ字形差、句尾ぞぜ、敬語タメ口混用），屬 rich 欄不計票、不收斂。
- `analyzer.py:810-819` `canonicalize_sources(drop_speech_marks)`：代名詞/敬語後綴禁入 glossary 主條（防污染），故語用檔另家於 analysis.json。
- translator prompt `#6` 敬稱/第一人稱指示為空話：無結構化語用分類、無 target language 生成規約、無 reviewer 核表。
- `ingest/models.py:18-26` `Segment.kind` 僅 text|heading；`meta` 自由 dict；`eff` 為 LLM 統一入口。故歸屬寫 `meta`、不動 `kind`，零遷移。
- 落盤：`pipeline/runstore.py:180-182` `chapter_path` → `chapters/ch{n}.json`；`Segment.to_dict/from_dict` 自然序列化 meta。
- CLI 形狀：`cli.py:2250` `nlp fix`（列表＋stdin 選號＋`--idx ch/seg/occ` 單錨）；新命令對標此形。
- 實證（全裸本 character.json ch2-6）：波多江=俺、柊木=あたし(平假名溫柔)、与野=アタシ(片假名爽利+ぞ)、OL=わたし+きみ丁寧、羽根田=ん…+敬語タメ口混用。這些 source markers 本身不該成為 state 主欄；translator 已看得到原文，缺的是可跨 batch 鎖定的 target language 語氣規約。

## Decisions（ brainstorm 定案）

- D1 pragmatics 欄：`analysis.json` characters 內新增 7 欄扁平物件 `pragmatics`，欄位固定為 `tenor/deixis/stance/act/modality/register/target_voice`。前 6 欄是語言學/語用學 guideword（SFL tenor、deixis、stance、speech act/politeness、modality、register），第 7 欄用 target language 寫可執行翻譯規約。
- D1a 禁止 source echo：不得再存 `jishou/keigo/habits` 這類日語本位欄位；不得只把 `俺/tame/ぜ` 抄進 state。source markers 只能作證據寫入各欄描述，不作主 key。
- D1b 禁止第二 SSOT：不得用硬編 `keigo -> 中文規則` 映射表；`target_voice` 本身就是目標語生成規約 SSOT。
- D2 粒度：segment 級；`meta={speaker, conf, status}`，status 枚舉 `auto/confirmed/unresolved/mixed`；mixed 段走書級預設語域。
- D3 QA：translator 自檢語用規約＋reviewer 逐句核改寫；QA 僅告警計數 `pragmatics_mismatch`（exit 0，不阻斷）。
- D4 複核：新命令 `trans-novel speech fix <input> --chapter N`（列表＋stdin 選號，`--idx <ch>/<seg>` 單錨），`provenance=human`，寫回 `chapters/ch{n}.json`，confirmed 鎖定不被 AI 覆蓋。

## Requirements

- R1 pragmatics 結構欄：`analysis.json` characters 內 `pragmatics`（D1 7 欄）；逐章抽取經三閘（source 命中／無控制符／白名單）→ MAJOR VOTING 收斂（多數→抽樣 tie-break→LLM 裁決）；LLM 輸出保護原則續守。
- R2 全鏈注入：translation / polish / review 輸入攜 characters（含 pragmatics）＋本批 seg `meta.speaker`；prompt 用 target language 依 `target_voice` 重生成語氣；unresolved/mixed 只用書級預設語域。
- R3 對話歸屬：AI 預填 speaker＋conf（status=auto，低 conf→unresolved）；人工複核為最高權威，寫回 chapters，後續 batch 沿用不重判。
- R4 自檢與 QA：reviewer 逐句核人際關係、人稱/稱呼、立場、言語行為、情態、語域與 target_voice 規約並改寫；QA 輸出 `pragmatics_mismatch` 計數，exit 0。

## Acceptance Criteria

- [ ] 同一角色 `pragmatics` 在 analysis.json 有 7 欄結構；glossary audit 零代名詞/敬語主條新增。
- [ ] 換掉角色 pragmatics 即有可觀測差異（与野≠柊木，OL 丁寧不串味，3 組最小對比）。
- [ ] `speech fix --chapter N` 列段正確，重跑冪等；confirmed 不被 AI 預填覆蓋。
- [ ] unresolved/mixed 段不套角色 pragmatics 強規則；QA 只計數不阻斷。
- [ ] 回滾：刪 pragmatics 欄＋清 meta 鍵即回舊行為，管線不中斷。

## Out of scope

- glossary.db schema 變更、新翻譯語言、句級切分、自動聲優/TTS。

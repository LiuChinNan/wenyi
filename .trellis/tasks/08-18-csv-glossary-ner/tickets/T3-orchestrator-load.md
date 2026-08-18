# Ticket T3: orchestrator `_load_lexical_evidence` 重写

> 依赖 T2。

## 阻塞边
- 必须 T2 先落地（调用 `ner_entities_from_csv` / `reviewed_surfaces_from_csv` / 新签名 `split_lexical_evidence`）。

## 改动点
`trans_novel/pipeline/orchestrator.py` `_load_lexical_evidence`（:451-483）：
- 保留 sidecar 校验（`nlp_chapter_is_valid`）。
- 读 `os.path.join(store.run_dir, "ner_candidates.csv")`；缺文件 → 空 rows（nouns 仍流）。
- `scope = self.config.pipeline.ner_scope`
- `entities = ner_entities_from_csv(rows, scope=scope, chapter=ci)`
- `reviewed_set = reviewed_surfaces_from_csv(rows, scope=scope, chapter=ci)`
- `nouns = split_lexical_evidence(lexical_evidence, reviewed_set)` 的 nouns 两键
- chapter scope：surface ∈ 章节源文（chapter_obj 或 store.load_chapter）校验，不在 → 跳过 + `logging.getLogger(__name__).warning`
- 回传 4-key dict

## 验收（TDD）
- 缺 csv → entities 空 + nouns 仍流
- csv 驱动 entities（all/chapter 差异）
- chapter stale 跳过 + warning（caplog 捕获）
- 回传 4-key dict（render_nlp_annotations 零改动）

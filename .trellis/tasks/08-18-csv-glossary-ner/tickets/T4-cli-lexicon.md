# Ticket T4: cli `_lexicon_impl` reviewed 源切换

> 依赖 T2。

## 阻塞边
- 必须 T2 先落地（调用 `reviewed_surfaces_from_csv` / `read_ner_candidates_csv`）。

## 改动点
`trans_novel/cli.py` :1446：
```
groups = ledger.aggregate_lexical_evidence(
    lexical_list,
    ledger.reviewed_surfaces_from_csv(
        ledger.read_ner_candidates_csv(os.path.join(store.run_dir, "ner_candidates.csv")),
        scope="all",
    ),
)
```
- `manual_path` 读取保留（apply-nlp/HanLP 路径仍读 manual dict）。

## 验收
- 既有 `tests/test_cli.py` lexicon 测试保持绿（显示字节不变：fix-nlp 同时写 csv 与 manual dict → reviewed=true 行 == manual surfaces）。

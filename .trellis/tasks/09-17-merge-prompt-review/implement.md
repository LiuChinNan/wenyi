# implement — merge prompt katakana bug

## Checklist（串行，一次一 agent）

- [ ] 1. `geju` 視角：打開格局——整串投票外，還有哪些假名 surface（`アタシたち/あたしたち/アタシら` 複數、`お前/きみ` 稱呼）同病？輸出 kill/merge/split 清單，不落碼。
- [ ] 2. `goudi` 收斂：把 geju 發散壓成最小 P0（`pragmatics.*` 子句級計票 + `deixis` relation sub-key vote + 抽樣不覆寫 surface 強證據）+ P1（reading 門 + hair/breast/body 小拆）+ 明確不做（全量重跑/全 schema 重構）。
- [ ] 3. `code-review` 審 `prompts.py:819-873` + `analyzer.py:674-767,1321-1456`：逐條給 file:line bug（P0/P1/P2），每條附反例檢驗。
- [ ] 4. 落碼 P0a：`pragmatics.*` 子句級計票；`pragmatics.deixis` 拆 `self` + per relation leaf（具名 relation 優先，否則 deterministic `someone1/someone2`）；子句/leaf 多數優先於抽樣 tie-break。
- [ ] 5. 落碼 P0b：`pragmatics.deixis.*` identity-like，不 union；reconstruct 後合回既有 `pragmatics.deixis` 字串；prompt 條款 12 寫 surface/sub-key 優先序。
- [ ] 6. 落碼 P1a：`_sanitize_reading`（去 `さん/くん/ちゃん/先生/せんせい/教授/女史`；截斷置空）+ 應用於 `vote_merge_character` LLM 回退兩路。
- [ ] 7. 落碼 P1b：`_rich_candidates` 對 `hair/breast_detail/body` 做小 facet parse（候選補充，不改持久化 schema，不丟原始字串）。
- [ ] 8. 驗證：最小樣本（莉々子 8 條 deixis）斷言 + `pytest tests/test_evidence_merge.py tests/test_canonical_vote.py tests/test_character_identity.py -q` + `ruff check`。

## Validation commands

```bash
uv run pytest tests/test_evidence_merge.py tests/test_canonical_vote.py tests/test_character_identity.py -q
uv run ruff check trans_novel/agents/analyzer.py trans_novel/agents/prompts.py
python3 - <<'EOF'
# 最小樣本：8 條 deixis（7x アタシ句式各異 + 1x あたし），斷言 pragmatics.deixis.self resolved=アタシ，合回字串不含「自稱「あたし」」
EOF
```

## Risky files / rollback

- 高危：`trans_novel/agents/analyzer.py:674-767`（改計票語義，全投票測試快照可能漂）。
- 中危：`trans_novel/agents/prompts.py:819-843`（system 前綴變，DeepSeek 前綴緩存失效一次）。
- 回滾：單 commit Revert；不寫 `state/`。

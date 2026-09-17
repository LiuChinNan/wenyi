# implement — merge prompt kana review（串行，一次一 agent）

## Lanes（串行，禁並行）

1. Lane1 對抗審查：逐 prompt 列 B1-B5，附 file:line + state 證據。
2. Lane2 geju：開理想 reading 管線（殺/併/分清單 + 證偽點）。
3. Lane3 goudi：收斂 prompt-only 最小修復 + stop rule。
4. Lane4 code-review：`code-review` skill 審 diff，不破邊界政策。
5. Lane5 implement：`implement` skill 落 prompt diff（只 `prompts.py` + 可選 `merge.py`）。

## Checklist

- [ ] Lane1 產缺陷表（含 `analysis.json` / `character.json` 證據行號）。
- [ ] Lane2-3 產定稿 reading 契約 4 條。
- [ ] Lane4 審 `prompts.py:618,745-870,873-921,1174-1189` + `merge.py:65-79`。
- [ ] Lane5 輸出 unified diff，跑 `ruff` + 相關 `pytest -q`。

## Validation

```bash
python3 ./.trellis/scripts/get_context.py --mode packages
uv run ruff check trans_novel/agents/prompts.py trans_novel/glossary/merge.py
uv run pytest tests/test_glossary*.py -q
```

## Rollback

- prompt 改壞 → `git checkout -- trans_novel/agents/prompts.py`；merge 改壞 → 同 `merge.py`。先 `git status --porcelain` 確認髒檔。

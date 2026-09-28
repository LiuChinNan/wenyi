# Implement — refine 原語保留 + web 错误日志

## Checklist（按序）

- [ ] 1. `refiner.py`：`apply()` 加 `_carry_orig_spelling(existing_note, new_note)`（抽 frag + 前置 + 上游截断），`apply()` 内调用；`__all__` 按需加。
- [ ] 2. `speech_web.py`：加 `_log_web_error(store, endpoint, term, code, message, revision)` 小 helper（包 `log_event` try/except 吞错，不改主语义）；`_handle_glossary_refine_apply` 所有失败分支（503/400/409/ValueError）补日志 + 响应加 `code/log_event/log_ts`；`_handle_glossary_refine_research` 加同套 + `try/except ValueError→400 / Exception→500`。
- [ ] 3. `frontend/src/api.ts`：`ApiError` 加 `code?/logTs?`，`request()` 解析；`RefineChat.tsx` 错误条显示 `status (code) · 已记日志 <logTs>`（无则回退）。
- [ ] 4. 后端测试：`Refiner.apply` 既有 FOREIGN_LANG + 新 note 缺原語 → 成功且入库 note 含 `原語:`；新旧皆缺 → 仍 400；新已有 → 不双写。web handler：apply 成功链不断；失败行在 events.jsonl 可 grep `web_error`；research 异常 → 500 + 日志。
- [ ] 5. 前端测试：`RefineChat.test.tsx` 加 code+logTs 渲染断言（mock `refineResearch/reject ApiError(400, code)`）；旧错（无 code）仍渲染。
- [ ] 6. 全量验证：`uv run ruff check .` + `uv run pytest tests/test_glossary.py tests/test_speech_web.py -q` + `pnpm --dir frontend` 侧 `tsc --noEmit` + `vitest run`（frontend cwd）。

## Validation commands

```bash
uv run ruff check trans_novel/glossary/refiner.py trans_novel/speech_web.py
uv run pytest tests/test_glossary.py tests/test_speech_web.py -q
# frontend（须在 frontend/ cwd）
./node_modules/.bin/tsc --noEmit -p frontend/tsconfig.json
# 真机证据（指定 state，不写库只读验证可先跑）：
python3 -c "import sqlite3;con=sqlite3.connect('state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/glossary.db');print(con.execute(\"SELECT type,note FROM glossary WHERE source='ハーレム'\").fetchone())"
```

## Risky files / rollback

- `trans_novel/glossary/refiner.py`：改 `apply()` 一处；回滚即回旧拒收。
- `trans_novel/speech_web.py`：只动两个 refine handler + 一 helper；不碰锁/DB 路径。
- `frontend/src/api.ts`、`components/RefineChat.tsx`：纯展示；旧包字段缺失已回退。
- prompt 模板零改（本任务禁 prompt 单元测试，按调度硬约束）。

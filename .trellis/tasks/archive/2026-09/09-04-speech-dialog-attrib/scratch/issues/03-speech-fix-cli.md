# 03: speech fix CLI

**What to build:** 對標 `nlp fix` 的人工複核命令：`speech fix <input> --chapter N` 列該章 dialog 段（seg id＋原文頭＋AI 歸屬＋conf），stdin 選號定 speaker；`--idx <ch>/<seg>` 單錨直標；human 寫回鎖定。

**Blocked by:** 02 (dialog AI 預填；無預填無物可審）.

**Status:** done (03 implement+check: 7修含無鎖寫/meta整包蓋/假speaker三實bug；orchestrator verified 37 passed, ruff clean, 基線零回歸)

- [ ] `--chapter N` 列表形狀正確（seg id／原文頭30字／AI 歸屬／conf／status）
- [ ] stdin 選號＋`--idx` 單錨皆寫回 `chapters/ch{n}.json`，provenance=human
- [ ] `confirmed` 不被 AI 預填覆蓋；重跑冪等
- [ ] `uv run pytest tests/ -x -q` 綠

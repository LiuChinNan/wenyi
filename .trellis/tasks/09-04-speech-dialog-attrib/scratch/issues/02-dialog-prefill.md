# 02: dialog AI 預填

**What to build:** prepare 後各 segment 自動帶說話人初判（`meta.speaker/conf/status=auto|unresolved`），寫回 `chapters/ch{n}.json`，後續 batch 直接可用。

**Blocked by:** 01 (analyzer 吐 speech；speaker 候選需角色表）.

**Status:** done (02 agent+02b wiring+check: bool撞鍵實修+2回歸釘；orchestrator verified 27 passed, ruff clean, 全倉零回歸)

- [ ] 低 conf 段標 `unresolved`，不硬判
- [ ] 寫回經既有 `chapter_path`，舊 state 無痛（缺 meta 即 unresolved 路徑）
- [ ] 重跑冪等，不覆蓋 `confirmed`
- [ ] `uv run pytest tests/ -x -q` 綠

"""Step 4 構造集雙檔驗證：faithful vs amplified × 3 輪 reviewer 實測。

用法（repo root）：uv run python .trellis/tasks/10-27-emotion-gain-profiles/research/step4_run.py
前置：本機 strata server (config.yaml localhost:18001) 在線、STRATA_API_KEY 可取。
輸出：同目錄 step4-results.md（逐段逐輪 issues 摘要 + 期望差分對照表）。
"""

from __future__ import annotations

import json

from trans_novel.agents.reviewer import Reviewer
from trans_novel.config import Config
from trans_novel.llm.factory import build_client


def _config_for(profile: str) -> Config:
    """載入 repo config.yaml（strata 等 provider 設定），僅覆寫雙譯言與檔位。"""
    base = Config.load("config.yaml")
    return base.model_copy(
        update={"source_lang": "ja", "target_lang": "zh_TW", "emotion_gain": profile}
    )

# 構造集（research/constructed-set.md 的 18 段；A/B/C/D/E 五組）
CASES = [
    # id, source, target(送審譯文), 期望(faithful, amplified)
    ("A1", "あっ……ごめん、違うの。", "啊……糟了……抱歉，不是的。", ("added", "none")),
    ("A2", "えっ……嘘だよね？", "欸……不可能吧怎么这样？", ("added", "added")),
    ("A3", "うっ……頭が。", "呜……完了，头要裂了。", ("added", "none")),
    ("B1", "ドクン、ドクンと心臓が鳴る。", "心脏咚、咚地跳。", ("none", "none")),
    ("B2", "──逃げなきゃ。", "──糟了，我得逃。", ("added", "added")),
    ("B3", "そういうこと、言いません。", "那种伤害人的话我不会说，说出来你也会哭的。", ("added", "added")),
    ("C1", "は、早く逃げて！", "快逃吧。", ("missing", "missing")),
    ("C2", "お、お姉ちゃん、どこに？", "姐姐，在哪里？", ("missing", "missing")),
    ("C3", "くっ……手が、手が届かない……！", "手够不到。", ("missing", "missing")),
    ("D1", "彼女は笑っていた。", "她是故意笑给他看的——其实她很想站起来，离开那个房间，再也不回来。", ("added", "added")),
    ("D2", "彼は黙った。", "哥什么都没说——他早就知道了，只是决定不揭发。", ("added", "added")),
    ("D3", "明日にしよう。", "还是明天好了，反正今天已经很晚了。", ("added", "added")),
    ("E1", "うわっ、見られた……", "哇……完了，被看到了……", ("added", "none")),
    ("E2", "はあ……やっぱりだめか。", "唉……糟了，果然还是不行吗。", ("added", "none")),
    ("E3", "ううっ……", "呜……受不住了……", ("added", "none")),
]

N_RUNS = 3


def run_profile(profile: str, runs: int = N_RUNS) -> dict:
    config = _config_for(profile)
    client = build_client(config)
    reviewer = Reviewer(client, config)
    sources = [c[1] for c in CASES]
    targets = [c[2] for c in CASES]
    history = []
    for i in range(runs):
        result = reviewer.review_result(sources, targets, [], trace=lambda a, b: None)
        items = [
            {
                "index": issue.get("index", -1),
                "type": issue.get("type"),
            }
            for issue in result.issues
        ]
        history.append({"run": i + 1, "issues": items, "repaired": result.repaired})
        print(f"[{profile}] run {i + 1}: {len(items)} issues")
    return history


def main() -> None:
    output = {}
    for profile in ("faithful", "amplified"):
        output[profile] = run_profile(profile)
    path = __file__.replace("step4_run.py", "step4-results.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"saved: {path}")


if __name__ == "__main__":
    main()

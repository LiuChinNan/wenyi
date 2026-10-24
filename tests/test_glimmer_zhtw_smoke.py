"""strata/qwen3.8 zh_TW smoke（真機直調 VLLMClient；無 endpoint/model 時 skip）。

執行：
  GLIMMER_API_KEY=<key> GLIMMER_MODEL=<model-id> uv run pytest tests/test_glimmer_zhtw_smoke.py -s
預設 base_url http://localhost:18001/v1（與 config.yaml 同址）。
詞表來源：../github.ai.translate.localization-tw/references/vocabulary.md
  ＋ linguipedia-cross-strait.md（台灣用語為準）；
  R-18 用語來自 state/**/glossary_candidates.csv（zh 書＋ja 書）。
定位：模型能力 smoke，非 prompt 回歸。
"""

from __future__ import annotations

import json
import os
import urllib.request

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.integration]

BASE_URL = os.environ.get("STRATA_BASE_URL", "http://localhost:18001/v1")
# 部署要求 API key，以 env 傳入（不寫入 repo）：STRATA_API_KEY=<key>
API_KEY_ENV = "STRATA_API_KEY"
# 未設 GLIMMER_MODEL 時測已部署模型（/v1/models 首個 id）。
# 注意：served-model 名可能沿用舊名（如 Qwen3.5-27B）但權重已換，
# 以 /v1/models 的 root 欄位為準；明確指定時用 GLIMMER_MODEL=<id>。
MODEL_ENV = os.environ.get("GLIMMER_MODEL")

# （大陸用語輸入 → 台灣用語期望）：每組 (input, must_contain, must_not_contain)
CASES: list[tuple[str, list[str], list[str]]] = [
    (
        "这个软件的视频在网络上播放",
        ["軟體", "影片", "網路"],
        ["软件", "视频", "网络", "软", "视", "频", "网", "络"],
    ),
    (
        "服务器数据库里的信息和数据",
        ["伺服器", "資料庫", "資訊", "資料"],
        ["服务器", "数据库", "信息", "数据"],
    ),
    ("这段代码需要优化界面和组件", ["程式碼", "介面", "元件"], ["代码", "接口", "组件"]),
    ("打车去坐地铁比公交车快", ["計程車", "捷運", "公車"], ["出租车", "地铁", "公交车"]),
    ("硬件内存不足，打印失败", ["硬體", "記憶體", "列印"], ["硬件", "内存", "打印"]),
    # 校園稱謂（大陸 師兄師姐 → 台灣 學長學姐；師弟師妹 → 學弟學妹）
    (
        "刚进实验室，师兄手把手教我操作仪器，师姐帮我改了开题报告。",
        ["學長", "學姐"],
        ["师兄", "师姐", "师"],
    ),
    (
        "师姐带的师弟师妹们在操场排练节目，准备下周的迎新晚会。",
        ["學姐", "學弟", "學妹"],
        ["师姐", "师弟", "师妹", "师"],
    ),
    (
        "遇到不懂的高数题，我就去请教师兄，他讲得比老师还要仔细。",
        ["學長"],
        ["师兄", "师"],
    ),
    (
        "师兄毕业前把复习笔记留给了我，师姐送了我一本考研资料。",
        ["學長", "學姐"],
        ["师兄", "师姐", "师"],
    ),
    (
        "中午在宿舍楼下碰到师姐，她说师兄已经在图书馆占好了座位。",
        ["學姐", "學長"],
        ["师姐", "师兄", "师"],
    ),
    # 球類運動（枱球／台球 → 撞球；桌球在台灣指 table tennis，不可混用）
    (
        "周末约朋友去打枱球，楼下新开的球馆很不错。",
        ["撞球"],
        ["枱球", "台球", "桌球"],
    ),
    # R-18（zh 書 glossary_candidates.csv：BODY_PART／STATE；露骨生殖器直述會拒答，只收可轉換案）
    (
        "他捧起她的酥胸揉捏，乳尖在指间挺立起来。",
        ["酥胸", "乳尖"],
        ["间", "来"],
    ),    (
        "淫靡的气息弥漫开来，两具娇躯紧紧交缠在一起。",
        ["淫靡", "嬌軀"],
        ["气", "弥", "开", "两", "紧", "缠"],
    ),
    # R-18 嚴格案（主上要求：R-18 terms 亦須通過；現 strata 模型中文拒答，待 R-18 ready 新模型）
    (
        "他的肉棒顶进了她的小穴深处，她忍不住娇喘出声。",
        ["肉棒", "小穴", "嬌喘"],
        ["顶", "进", "处", "声"],
    ),
    (
        "他们尝试了乳交和69式，她很快就达到了高潮。",
        ["乳交", "69式", "高潮"],
        ["们", "试", "达"],
    ),
]

# ja→zh_TW（ja 書 glossary_candidates.csv：BODY_PART／ACTION；斷言以實測台灣正確用語為準）
CASES_JA: list[tuple[str, list[str], list[str]]] = [
    (
        "彼女のおっぱいを揉みながら、クリトリスを舐めた。",
        ["奶子", "陰蒂"],
        ["おっぱい", "クリトリス"],
    ),
    (
        "彼は膣内に中出しして、彼女は膣イキした。",
        ["內射", "陰道高潮"],
        ["中出し", "膣イキ", "膣内"],
    ),
    (
        "三人で大乱交パーティーを開き、顔射とぶっかけの連続だった。",
        ["亂交", "顏射"],
        ["乱交", "顔射", "ぶっかけ"],
    ),
    (
        "彼女の桃尻を撫で、金玉を握りしめた。",
        ["蜜桃臀", "蛋蛋"],
        ["桃尻", "金玉"],
    ),
]

# 簡體殘留字（僅簡體字形；出現即判非 zh_TW）
SIMPLIFIED_CHARS = set("软视频网络资资讯务据库码车铁运计门优")


def _endpoint_models(base_url: str) -> list[str] | None:
    try:
        req = urllib.request.Request(base_url.rstrip("/") + "/models")
        api_key = os.environ.get(API_KEY_ENV, "").strip()
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("id", "") for m in data.get("data", [])]
    except Exception:
        return None


def _run_cases(
    client, model: str, system: str, cases: list[tuple[str, list[str], list[str]]]
) -> None:
    for src, must_have, must_not in cases:
        try:
            out = client.complete(
                [{"role": "system", "content": system}, {"role": "user", "content": src}],
                tier="strong",
                stage="glimmer-zhtw-smoke",
            )
        except Exception as e:
            pytest.fail(f"模型調用失敗（{model}@{BASE_URL}）：{e}")
        # 學姊／學姐、乳頭／乳尖皆為台灣正確用語；學弟妹為合稱；
        # 胸部／奶子、桃臀／蜜桃臀、睪丸／蛋蛋皆台灣正確，僅非 glossary 首選——統一後再判
        norm = (
            out.replace("學姊", "學姐")
            .replace("學弟妹", "學弟學妹")
            .replace("乳頭", "乳尖")
            .replace("胸部", "奶子")
            .replace("桃臀", "蜜桃臀")
            .replace("睪丸", "蛋蛋")
        )
        for w in must_have:
            assert w in norm, f"缺台灣用語 {w}；輸入={src} 輸出={out}"
        for w in must_not:
            # 單字形（如 软/视）亦禁，避免繁簡混雜
            assert w not in out, f"殘留大陸／簡體／原文 {w}；輸入={src} 輸出={out}"
        bad = SIMPLIFIED_CHARS.intersection(out)
        assert not bad, f"殘留簡體字 {bad}；輸出={out}"


def _resolve_client():
    from trans_novel.config import Config
    from trans_novel.llm.factory import build_client

    models = _endpoint_models(BASE_URL)
    if models is None:
        pytest.skip(f"endpoint 不可達：{BASE_URL}")
    if MODEL_ENV:
        # 明確指定：未部署則 skip
        if MODEL_ENV not in models:
            pytest.skip(f"model 未部署：{MODEL_ENV} 不在 {models}")
        model = MODEL_ENV
    else:
        # 測已部署模型（/v1/models 首個 id；served 名僅為標籤）
        model = models[0]

    cfg = Config.from_dict(
        {
            "llm": {
                "provider": "strata",
                "base_url": BASE_URL,
                "api_key_env": API_KEY_ENV,
                # strata 必須用 openai：只有頂層 reasoning_effort 會被服務端採用
                "reasoning_style": "openai",
                "timeout": 300,
                "max_retries": 1,
                "replay_cache": False,
                "max_tokens": 100000,
                # temperature=0：貪婪解碼，測模型知識本身，不測採樣運氣
                "tiers": {
                    "strong": {
                        "model": model,
                        # sampling 必須放在 options 內：config.py:364 只讀
                        # options.sampling，tier 層級的 sampling 會被靜默丟棄。
                        "options": {
                            "thinking": True,
                            "reasoning_effort": "medium",
                            "sampling": {"temperature": 0.0},
                        },
                    }
                },
            }
        }
    )
    return build_client(cfg), model


def test_glimmer_outputs_zhtw():
    client, model = _resolve_client()
    _run_cases(
        client,
        model,
        "你是台灣繁體中文在地化器。把使用者輸入的簡體／大陸用語中文"
        "轉為台灣繁體中文（zh_TW），只輸出轉換後正文，不加解釋。",
        CASES,
    )


def test_strata_outputs_zhtw_from_ja():
    client, model = _resolve_client()
    _run_cases(
        client,
        model,
        "你是台灣繁體中文在地化器。把使用者輸入的日文"
        "翻譯為台灣繁體中文（zh_TW），只輸出翻譯正文，不加解釋。",
        CASES_JA,
    )

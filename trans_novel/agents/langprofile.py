"""按源语言提供提示词的语言相关片段。

各 agent 的提示词主体语言无关，差异通过这里的 `$src_label`、`$lang_guidance`、
`$term_guidance` 占位注入。prompts.render() 会按 `src` 自动填入默认值，
调用方（如 translator 需带入敬称策略）可显式覆盖。
"""

from __future__ import annotations

LABELS = {
    "ja": "日文",
    "en": "英文",
    "zh": "中文",
    "zh_TW": "台灣繁體中文",
    "ru": "俄文",
    "ko": "韩文",
    "fr": "法文",
    "de": "德文",
    "es": "西班牙文",
    "it": "意大利文",
    "pt": "葡萄牙文",
}


def label(src: str) -> str:
    """把 ISO 源语言代码转换为提示词中的中文语言名称。"""
    return LABELS.get(src, f"{src}文" if src else "原文")


def honorific_rule(strategy: str) -> str:
    """返回指定敬称策略对应的提示词约束。"""
    return {
        "keep_style": (
            "体现敬称所含的人物关系与语气（如 先輩→前辈、ちゃん→小X）；"
            "根据具体人物关系确定“君”等称呼的译法，确定后同一关系全书沿用。"
        ),
        "normalize": "按统一规则处理敬称，避免同一敬称多种译法。",
        "drop": "在不影响语义和人物关系的前提下省略敬称。",
    }.get(strategy, "体现敬称语气并保持全书统一。")


# 若模型流程經過中文中介（例如 ja→zh→zh_TW），中介語言不得把簡體或
# 大陸用語帶進最終 target；這是跨 pair 共用的高熵規則。
_ZH_TW_PIVOT_RULE = (
    "- 若流程經過中文中介：不得把中介的簡體或大陸用語帶進 target；"
    "軟件→軟體、視頻→影片、信息→資訊、服務器→伺服器、"
    "出租車→計程車、地鐵→捷運、公交車→公車。\n"
    "- 兩岸同詞不同義依上下文判斷，不套第一義（如 行程：電腦 process／旅遊 itinerary；"
    "軟體 vs 軟件、資料 vs 數據）。\n"
)


def translate_guidance(
    src: str,
    honorific_strategy: str = "keep_style",
    *,
    tgt: str = "zh",
) -> str:
    """翻译/润色用：源语言相关 + target 相关的高熵规则。"""
    pivot = _ZH_TW_PIVOT_RULE if is_tw_target(tgt) else ""
    if src == "ja":
        return (
            "- 敬称：" + honorific_rule(honorific_strategy) + "\n"
            "- 依据【角色信息】与第一人称（私/僕/俺/あたし 等）体现的语域，正确选择"
            "“他/她”等代词与说话口吻。\n"
            "- 敬语阶层（常体/丁宁/尊敬/谦让）与性别语、句尾语气要转成角色关系与中文语气，"
            "不照抄日文形式。\n"
            "- 主语省略依中文语境补足；上下文未证明时保留指涉暧昧，不硬定性别/身份。\n"
            "- 拟声拟态词按中文小说习惯自然表达，不生硬直译。\n"
            "- 日文汉字词/和制汉语按日语义项翻译，勿照搬日文汉字写法，并沿用 glossary。\n"
            + pivot
        )
    if src == "en":
        return (
            "- 英文无敬称体系；Mr./Ms./Sir 等称谓按中文习惯自然处理，全书统一。\n"
            "- 情态、时态、冠词不逐字直译：依中文语境重建确定性、时间关系与指称。\n"
            "- 片语动词、惯用语翻功能而非字面；双关/伏笔需要时保留双层义。\n"
            "- 时态、关系从句、长句按中文表达重组断句；被动语态酌情转主动，避免翻译腔。\n"
            "- 叙事、对话、角色声音的语域要一致，不混用书面腔与口语腔。\n"
            "- 英文专有名词按通行译名规范音译/意译，并沿用 glossary，全书统一。\n"
            + pivot
        )
    if src == "zh":
        if is_tw_target(tgt):
            return (
                "- 来源是中文：先还原语义与语域，再输出台湾繁体；简体来源不得只做字形转换，"
                "繁体来源仍须检查大陆用语。\n"
                + pivot
                + "- 人名、地名、专有名词与 glossary 既有译名不得漂移；同一人物／术语全书一致。\n"
                "- 标点、引号与格式依本任务既有全形规范，不以来源标点为准。\n"
                "- 不为更像台湾腔而增译、改写或加入原文没有的语气；保留原文语域与 R-18 强度。"
            )
        return "- 来源是中文：先还原语义与语域，再输出目标语；不照搬中文语序与用词。"
    return "- 忠实传达原意，符合中文小说表达习惯。"


def is_tw_target(tgt: str) -> bool:
    """目標語是否為台灣繁體（含 zh_TW / zh-Hant 別名）。"""
    normalized = (tgt or "").strip().lower().replace("-", "_")
    return normalized in {
        "zh_tw",
        "zh_hant",
        "zh_hant_tw",
        "tw",
        "zht",
        "繁體",
        "繁体",
        "台灣繁體",
        "台湾繁体",
    } or normalized.startswith("zh_tw")


def term_guidance(src: str) -> str:
    """分析/术语抽取用：reading 字段与性别判断的语言相关说明。"""
    if src == "ja":
        return "reading 填假名读音（用于音译消歧）；人物依语气/第一人称判断性别。不显性别处须联系上下文判断。"
    if src == "en":
        return "reading 可留空（英文无需读音）；人物依姓名常识与上下文判断性别。"
    return "reading 可留空；人物依上下文判断性别。"

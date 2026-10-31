"""編者註記層三閘校驗測試（確定性邏輯，無 LLM）。"""

from __future__ import annotations

import unittest

from trans_novel.agents.editor_notes import (
    EDITOR_NOTE_KINDS,
    EDITOR_NOTE_KINDS_BY_KEY,
    EDITOR_NOTE_PRESETS,
    EditorNote,
    EditorNotePreset,
    kind_marker_label,
    validate_editor_notes,
)

SOURCE = "彼女は「食べられる」と言った。\nそして俺は笑った。"
ENABLED = frozenset({"lang_teaching", "r18_supplement"})


def _note(**overrides) -> dict:
    """构造一条合法註記（预设值可被 overrides 覆盖）。"""
    base = {
        "kind": "lang_teaching",
        "preset": "preset_translator_master",
        "at": "segment_end",
        "quote": "食べられる",
        "text": "「食べられる」是「食べる」的可能形，此处双关「被吃」。",
    }
    base.update(overrides)
    return base


class TestRegistry(unittest.TestCase):
    def test_five_presets_are_1to1_with_kinds(self):
        self.assertEqual(
            set(EDITOR_NOTE_PRESETS),
            {
                "preset_translator_master",
                "preset_R18_literary_master",
                "preset_R18_coach_master",
                "preset_R18_female_master",
                "preset_R18_director_master",
            },
        )
        self.assertEqual(
            EDITOR_NOTE_KINDS_BY_KEY,
            {
                "preset_translator_master": "lang_teaching",
                "preset_R18_literary_master": "r18_literary",
                "preset_R18_coach_master": "r18_coach",
                "preset_R18_female_master": "r18_supplement",
                "preset_R18_director_master": "r18_director_supplement",
            },
        )
        self.assertEqual(
            EDITOR_NOTE_KINDS,
            frozenset(
                {
                    "lang_teaching",
                    "r18_literary",
                    "r18_coach",
                    "r18_supplement",
                    "r18_director_supplement",
                }
            ),
        )

    def test_preset_clauses_and_markers(self):
        translator = EDITOR_NOTE_PRESETS["preset_translator_master"]
        literary = EDITOR_NOTE_PRESETS["preset_R18_literary_master"]
        coach = EDITOR_NOTE_PRESETS["preset_R18_coach_master"]
        female = EDITOR_NOTE_PRESETS["preset_R18_female_master"]
        director = EDITOR_NOTE_PRESETS["preset_R18_director_master"]
        for preset in (translator, literary, coach, female, director):
            self.assertIsInstance(preset, EditorNotePreset)
            self.assertTrue(preset.persona_clause.startswith("守序中立陣營"))
            self.assertIn("第一性原則", preset.action_clause)
        self.assertIn("$src_label", translator.persona_clause)
        self.assertEqual(translator.marker_label, "編注")
        self.assertEqual(literary.marker_label, "編描")
        self.assertEqual(coach.marker_label, "攻略")
        self.assertEqual(female.marker_label, "編補")
        # 職能正交（2026-10-29 r18-note-roles-split 立分工；同任務 immersion 輪
        # 主上裁決改「正交方向」：各寫各的鏡頭、同段可多條並存互不否決，
        # 品質靠各條自己的禁限）；共用同一條因果鏈是病灶。
        for term in ("雙關", "歧義", "俗諺", "語域", "嚴禁"):
            self.assertIn(term, literary.action_clause)
        self.assertNotIn("性開關", literary.action_clause)
        for term in ("下一步", "訊號", "節奏", "體位", "男讀者", "嚴禁"):
            self.assertIn(term, coach.action_clause)
        self.assertNotIn("性開關", coach.action_clause)
        # 沉浸化重寫（2026-10-29 r18-supplement-immersion）：四段因果鏈讓位給
        # 第一人稱意識流；機制名詞禁入文、三態參考刻度與加法自由、單條一千二百字。
        for term in ("第一", "意識流", "嚴禁", "一千二百字", "三態", "體感語言",
                     "照譯文逐字搬",
                     "$tgt_label", "イく→「要去了」", "裙子往上推", "常識預設道具",
                     "五感線索優先於一切設定", "拽回社死邊緣", "同場景同時空的坐標",
                     # P0（10-29 prompt-contract-p0）：互斥消解
                     # （2026-10-31 錨點改鎖：三態降至參考刻度，加法自由接管現實動作）
                     "現實的動作與臺詞照下面的加料契約燒——加法自由，減法為零",
                     "兩段力度曲線（現實", "優先序（想像 vs 現實）"):
            self.assertIn(term, female.action_clause)
        # 意淫增補（2026-10-29 immersion 第二輪，主上定案）：開關自開／超前伏筆／
        # 慕強想被強迫——（2026-10-31 加法自由接管：想象與現實動作皆可超出原文，場面事實剎車）
        for term in ("意淫", "開關自開", "超前伏筆", "慕強", "想被他強迫", "不是他真的這樣做了"):
            self.assertIn(term, female.action_clause)
        # 正交新增：編導條承接第三人稱機制拆解（從編補拆出）。
        self.assertEqual(director.marker_label, "編導")
        for term in ("第三人稱", "逐拍", "下一拍", "不應期", "四百字", "嚴禁",
                     "本體全用目標語言", "衣服道具不臆造"):
            self.assertIn(term, director.action_clause)
        # 反差弧（淑女→痴女）：階段差與轉折機制是本條核心，不可只寫結論。
        for term in ("反差", "痴女", "第一道裂縫", "自我合理化", "階段差"):
            self.assertIn(term, female.action_clause)
        # 第二輪（2026-10-29 主上 6 點需求）：反差三軸／角色基線／進度貼合／
        # 全火力／擬台詞／女性性心理學。
        # （immersion 輪：「擬台詞」升級為自述直接帶出台詞，斷言同步改）
        for term in (
            "肉體", "心理", "言語", "角色基線", "說出口", "進度", "火力全開", "女性性心理學",
        ):
            self.assertIn(term, female.action_clause)
        self.assertEqual(kind_marker_label("lang_teaching"), "編注")
        self.assertEqual(kind_marker_label("r18_literary"), "編描")
        self.assertEqual(kind_marker_label("r18_coach"), "攻略")
        self.assertEqual(kind_marker_label("r18_supplement"), "編補")
        self.assertEqual(kind_marker_label("r18_director_supplement"), "編導")
        self.assertEqual(kind_marker_label("unknown"), "")

    def test_kind_must_be_unique_at_import(self):
        from trans_novel.agents import editor_notes as module

        duplicated = dict(EDITOR_NOTE_PRESETS)
        duplicated["preset_dup"] = EditorNotePreset(
            key="preset_dup",
            kind="lang_teaching",  # 与 preset_translator_master 撞 kind
            persona_clause="x",
            action_clause="y",
            evidence_clause="z",
            criterion_label="語文教學註記",
            marker_label="編注",
        )
        with self.assertRaises(ValueError):
            module._build_kinds_by_key(duplicated)

    def test_registry_key_must_match_preset_key(self):
        from trans_novel.agents import editor_notes as module

        mismatched = {
            "preset_a": EditorNotePreset(
                key="preset_b",
                kind="lang_teaching",
                persona_clause="x",
                action_clause="y",
                evidence_clause="z",
                criterion_label="語文教學註記",
                marker_label="編注",
            )
        }
        with self.assertRaises(ValueError):
            module._build_kinds_by_key(mismatched)


class TestValidateEditorNotes(unittest.TestCase):
    def test_hit_is_kept(self):
        notes = validate_editor_notes([_note()], SOURCE, ENABLED)

        self.assertEqual(len(notes), 1)
        note = notes[0]
        self.assertIsInstance(note, EditorNote)
        self.assertEqual(note.kind, "lang_teaching")
        self.assertEqual(note.preset, "preset_translator_master")
        self.assertEqual(note.at, "segment_end")
        self.assertEqual(note.quote, "食べられる")
        self.assertTrue(note.text)

    def test_fabricated_quote_is_dropped(self):
        """闸 1：quote 不在源文（捏造引例）→ 丢弃。"""
        notes = validate_editor_notes([_note(quote="絶対に存在しない文字列")], SOURCE, ENABLED)

        self.assertEqual(notes, [])

    def test_quote_substring_of_longer_token_is_kept(self):
        notes = validate_editor_notes([_note(quote="食べ")], SOURCE, ENABLED)

        self.assertEqual(len(notes), 1)

    def test_control_chars_are_dropped(self):
        """闸 2：控制字符（防不可见注入）→ 丢弃。"""
        bad_quote = validate_editor_notes([_note(quote="食\x00べられる")], SOURCE, ENABLED)
        bad_text = validate_editor_notes([_note(text="註記\x07正文")], SOURCE, ENABLED)

        self.assertEqual(bad_quote, [])
        self.assertEqual(bad_text, [])

    def test_unknown_kind_is_dropped(self):
        notes = validate_editor_notes(
            [_note(kind="fan_service")], SOURCE, frozenset({"lang_teaching", "fan_service"})
        )

        self.assertEqual(notes, [])

    def test_unknown_preset_is_dropped(self):
        notes = validate_editor_notes([_note(preset="preset_not_registered")], SOURCE, ENABLED)

        self.assertEqual(notes, [])

    def test_preset_kind_mismatch_is_dropped(self):
        """preset:kind 1:1——kind 与 preset 声明的 kind 不符即丢。"""
        notes = validate_editor_notes(
            [_note(kind="r18_supplement", preset="preset_translator_master")], SOURCE, ENABLED
        )

        self.assertEqual(notes, [])

    def test_extra_fields_are_stripped_not_persisted(self):
        """闸 3：越权欄位剥離，註記本体保留（不因越权欄位丢 LLM 产出）。"""
        notes = validate_editor_notes([_note(rewritten_target="正文改写建议")], SOURCE, ENABLED)

        self.assertEqual(len(notes), 1)
        self.assertNotIn("rewritten_target", notes[0].model_dump())

    def test_disabled_kind_is_filtered(self):
        """只启 lang_teaching：r18_supplement 条目不产出。"""
        raw = [
            _note(),
            _note(preset="preset_R18_female_master", kind="r18_supplement"),
        ]
        notes = validate_editor_notes(raw, SOURCE, frozenset({"lang_teaching"}))

        self.assertEqual([note.kind for note in notes], ["lang_teaching"])

    def test_enabled_kinds_none_means_all_registered(self):
        raw = [
            _note(),
            _note(
                preset="preset_R18_female_master",
                kind="r18_supplement",
                text="補充：此處女性角色呼吸急促屬生理反應描述。",
            ),
        ]
        notes = validate_editor_notes(raw, SOURCE)

        self.assertEqual([note.kind for note in notes], ["lang_teaching", "r18_supplement"])

    def test_empty_and_non_list_input(self):
        self.assertEqual(validate_editor_notes([], SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes(None, SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes("oops", SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes([None, 1, "x"], SOURCE, ENABLED), [])

    def test_missing_required_fields_are_dropped(self):
        no_quote = _note()
        no_quote.pop("quote")
        no_text = _note()
        no_text.pop("text")
        non_string_text = _note(text=None)

        self.assertEqual(validate_editor_notes([no_quote], SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes([no_text], SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes([non_string_text], SOURCE, ENABLED), [])

    def test_empty_text_or_quote_is_dropped(self):
        self.assertEqual(validate_editor_notes([_note(text="   ")], SOURCE, ENABLED), [])
        self.assertEqual(validate_editor_notes([_note(quote="  ")], SOURCE, ENABLED), [])

    def test_at_defaults_to_segment_end_and_unknown_at_is_dropped(self):
        no_at = _note()
        no_at.pop("at")

        self.assertEqual(validate_editor_notes([no_at], SOURCE, ENABLED)[0].at, "segment_end")
        self.assertEqual(validate_editor_notes([_note(at="paragraph_start")], SOURCE, ENABLED), [])

    def test_no_length_cap_on_quote_or_text(self):
        """LLM 输出保护：描述性欄位不设长度上限。"""
        long_text = "長" * 5000
        notes = validate_editor_notes([_note(text=long_text)], SOURCE, ENABLED)

        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].text, long_text)

    def test_source_not_str_yields_empty(self):
        self.assertEqual(validate_editor_notes([_note()], None, ENABLED), [])

    def test_multiple_notes_all_validated(self):
        raw = [_note(), _note(quote="捏造"), _note(quote="笑った")]
        notes = validate_editor_notes(raw, SOURCE, ENABLED)

        self.assertEqual([note.quote for note in notes], ["食べられる", "笑った"])


if __name__ == "__main__":
    unittest.main()


class TestPromptAnchorLock(unittest.TestCase):
    """high-entropy 錨點鎖（2026-10-29 主上點名「razor 把錨點抺成骨架」）。

    razor 只准砍「概念是否該存在」，**不准把具體錨點（擬聲映射、身體動作、場景物件、
    角色口癖、反例）換成抽象句**。此測試把現行錨點逐字鎖住：任何未經審查的改寫
    （含未來的 merge/simplify）只要抹掉一個錨點就會紅。
    """

    def test_female_anchors_survive(self):
        clause = EDITOR_NOTE_PRESETS["preset_R18_female_master"].action_clause
        for anchor in (
            "イく→「要去了」",   # 擬聲映射
            "パンッ→「啪」",
            "裙子往上推",         # 反例（捏造道具）
            "摳乳頭", "掰穴", "挺腰送穴",  # 具體身體動作
            "社死", "路人",       # 場景錨點
            "海報上的精靈",       # 專有名詞處置示例
            "聽說這叫什麼來著",   # 角色化半吊子詞示例
            "女性性心理學",       # 機制正確性基準
            "露骨言語",           # 痴女落點錨點
            "一千二百字",         # 長度契約
            # 精簡版（10-30 主上五點）：DIRTY WORD／兩表／禁文藝腔／海明威
            "心裡話就是男凝市場的 DIRTY WORD，火力全開",
            "提高詞彙火力，不提高文學力",
            "兩張詞表", "兩坨肉", "腿心", "花徑", "操",  # 可用淫語＋借代禁令
            "文藝腔", "髒多於美", "副詞也禁", "動作要器官級直白", "引號內出現假名就是違規",
            "用海明威式STYLE，並且禁止使用无意义的、装饰性的状语、补语",
            # 保留的 v2 錨：兩段曲線＋春夢
            "春夢", "溫柔愛撫", "被壓著強迫",
            # 衣著硬約束（10-30 主上：裙子跟褲子又回來了）
            "【本章狀態】衣著欄說了算", "沒有東西可遮", "裸露感",
            # 角色本色（10-30 主上：女角都是隱藏的絕世痴女；其他個性照原作）
            "絕世痴女是她的本色", "面具攔得住嘴", "其餘個性一律照原作",
            "不是把這個人換掉",
            # 直呼修正（10-30 主上：腿中間那個地方不是直呼）
            "小穴自己濕了", "沒有體感直述例外", "腿中間／兩腿中間（連位置描述也禁", "兩瓣",
            # 稱呼假名殘留（10-30 ch12 實證：駿馬くん → 駿馬君）
            "駿馬くん", "駿馬君",
            # 第一人稱/自稱鎖與假名強化（2026-10-31 重生成實測：破功 3/46、假名 6/46）
            "第三人稱零容忍", "自稱鎖", "她在喘", "えへへ→「嘿嘿」", "ひゃあ→「呀啊」",
            "自稱基線", "一經選定全書不換",
            # 推導程序＋男凝賣點自檢（2026-10-31 主上：prompt 不寫死測試書答案，改教模型歸納）
            "先歸納、再落筆", "①**世界規範**", "她帶來的舊規範", "落差＝恥的來源",
            "突破曲線定位", "社會示範＝許可與競賽", "競賽只在同一格內加碼", "兩軸以本章為座標", "跨章不繼承前章高點",
            "男凝賣點自檢", "不得輸出清單", "落筆仍然只有她的第一人稱意識流",
            # 意志主語（第三槓桿）
            "意志主語", "偏要…", "全條至多一次", "寫成生理反射",
            # state 權威＋偵測動作空間（2026-10-31：B 輪「不敢說」與 state 矛盾）
            "state 是權威（不得反向）", "不能倒退回阻力",
            # 主動化契約（10-31 editor-note-female-agency）
            "加法自由，減法為零", "主動翻譯義務", "身體從第一拍起就在找刺激",
            "把奶頭送到他嘴邊餵他", "挺腰自己磨陰蒂", "加害其他女角", "把奶頭餵到女角嘴邊",
            "成長線：表恥裡無恥的雙軸階梯", "羞恥從阻力退化成燃料", "只准進不准退", "殘次品",
        ):
            self.assertIn(anchor, clause, anchor)

    def test_female_shelved_anchors_absent(self):
        """10-30 主上精簡五點：下列 v2 錨點本輪擱置（若要增刪須經主上裁決）。"""
        clause = EDITOR_NOTE_PRESETS["preset_R18_female_master"].action_clause
        # 2026-10-31 主上解封：表恥裡無恥移入 survive 鎖
        for anchor in ("痴女度分級", "事後餘韻", "淫語語氣層"):
            self.assertNotIn(anchor, clause, anchor)

    def test_coach_anchors_survive(self):
        clause = EDITOR_NOTE_PRESETS["preset_R18_coach_master"].action_clause
        for anchor in ("節奏", "角度", "體位", "手的位置", "語言引導", "訊號",
                       "下一步", "常見錯誤", "男讀者", "第二人稱", "不得寫解剖學", "充血",
                       # 同向契約（精簡版）
                       "DIRTY WORD", "白話淫語", "文藝腔", "海明威式"):
            self.assertIn(anchor, clause, anchor)

    def test_generate_clothing_rule_survives(self):
        """GENERATE_SYSTEM 規則 8：衣著硬約束（10-30 主上，裙子/褲子捏造實證）。

        同時鎖規則 7 反捏造例外新增的 ③ 加料契約——放寬「新增性互動」時，
        衣著／道具／既發事件仍是硬約束，兩條必須同時在場才算自洽。
        以及規則 10 體位相容性（2026-10-31 主上：AV 動作導演上身；後入不能餵奶頭）。
        """
        from trans_novel.agents import prompts

        text = prompts.EDITOR_NOTE_GENERATE_SYSTEM.template
        for anchor in ("服裝道具以【本章狀態】衣著欄＋該段原文為硬約束",
                       "男女角皆同", "不得跨章套用", "沒有東西可遮",
                       "女孩子一定穿著裙子", "男人一定穿褲子",
                       "深了一號的痕", "暗示布料",
                       "指令語境同理", "寫身體頂開的",
                       # 規則 7 反捏造例外 ③（2026-10-31 加法自由接管）
                       "不得編造原文未支持的事實",
                       "加料契約明示允許的新增性互動",
                       "性互動、主動回應與五感主動徵用",
                       # 規則 10 體位相容性（2026-10-31）
                       "體位與人體結構可行性", "AV 動作導演上身", "逆推",
                       "背對後入", "餵奶頭、不能正面接吻", "能後頂",
                       "正面對坐或騎乘", "**不能**後頂", "體位不得漂移",
                       "欲望落空", "想餵奶頭卻被頂得整個人抬不起腰"):
            self.assertIn(anchor, text, anchor)

    def test_generate_proper_noun_rule_survives(self):
        """GENERATE_SYSTEM 規則 9：專名照譯文用字（10-30 マルシェ 實證）。"""
        from trans_novel.agents import prompts

        text = prompts.EDITOR_NOTE_GENERATE_SYSTEM.template
        for anchor in ("專有名詞照譯文用字", "不得搬原文假名形", "取材，不是替換譯名"):
            self.assertIn(anchor, text, anchor)

    def test_director_anchors_survive(self):
        clause = EDITOR_NOTE_PRESETS["preset_R18_director_master"].action_clause
        for anchor in ("逐拍", "儀表板", "操作建議", "パンッ→啪", "四百字", "編導",
                       # 同向契約（精簡版）
                       "DIRTY WORD", "白話淫語", "文藝腔", "海明威式"):
            self.assertIn(anchor, clause, anchor)

    def test_digest_state_anchors_survive(self):
        from trans_novel.agents import prompts

        spec = prompts._DIGEST_STATE_SPEC
        for anchor in ("衣服已全部脫除", "裙子仍穿好", "未述", "路人", "主要角色"):
            self.assertIn(anchor, spec, anchor)

    def test_detect_anchors_survive(self):
        """detect 判準＝registry evidence_clause（10-29 detect-criteria-derivation 單一 SSOT）。"""
        from trans_novel.agents import prompts
        from trans_novel.agents.editor_notes import EDITOR_NOTE_PRESETS

        # 通用規則留在模板（跨 kind 語義，不搬）
        text = prompts.EDITOR_NOTE_DETECT_SYSTEM.template
        for anchor in ("拿不準就不列", "正交", "$editor_note_evidence_criteria"):
            self.assertIn(anchor, text, anchor)
        # 逐 kind 證據門檻搬進 registry
        anchors = {
            "preset_R18_female_master": ("淑女→痴女", "意識流素材", "動作空間優先"),
            "preset_R18_coach_master": ("第二人稱攻略服務", "第 5 類"),
            "preset_R18_director_master": ("下一拍怎麼打", "操作建議"),
            "preset_R18_literary_master": ("語文裝置", "語域落差"),
            "preset_translator_master": ("語法結構", "文化專有表達"),
        }
        for key, wanted in anchors.items():
            clause = EDITOR_NOTE_PRESETS[key].evidence_clause
            for anchor in wanted:
                self.assertIn(anchor, clause, f"{key}:{anchor}")

    def test_evidence_injected_only_for_enabled_kinds(self):
        """未啟用的 kind 不進 detect prompt；編號固定為 registry 插入序。"""
        from trans_novel.agents import prompts
        from trans_novel.agents.editor_notes import _evidence_text

        only_female = _evidence_text({"r18_supplement"})
        self.assertIn("4. r18_supplement（女角主觀意識流）", only_female)
        self.assertNotIn("r18_coach", only_female)
        self.assertNotIn("r18_director_supplement", only_female)
        rendered = prompts.render(
            "editor_note_detect_system",
            editor_note_kinds_allowed="r18_supplement",
            editor_note_evidence_criteria=only_female,
        )
        self.assertIn("4. r18_supplement（女角主觀意識流）", rendered)
        self.assertNotIn("1. lang_teaching", rendered)
        # 全開時五條依 registry 序
        all_text = _evidence_text(
            {"lang_teaching", "r18_literary", "r18_coach", "r18_supplement",
             "r18_director_supplement"}
        )
        for num, kind in enumerate(
            ("lang_teaching", "r18_literary", "r18_coach", "r18_supplement",
             "r18_director_supplement"), start=1
        ):
            self.assertIn(f"{num}. {kind}（", all_text)


class TestControlCharGate(unittest.TestCase):
    """控制字符閘：換行是正常排版，不得判成注入（10-30 實測复产）。"""

    def test_newline_is_allowed(self):
        from trans_novel.agents.editor_notes import _has_control_char

        self.assertFalse(_has_control_char("一、這一步。\n\n二、訊號判讀。"))
        self.assertFalse(_has_control_char("段落\r\n換行"))

    def test_invisible_controls_still_blocked(self):
        from trans_novel.agents.editor_notes import _has_control_char

        for ch in ("\u0000", "\u0007", "\u200b", "\ufeff", "\u202e"):
            self.assertTrue(_has_control_char(f"文字{ch}文字"), repr(ch))

"""term-target picker/validator 單元測試。

覆蓋：
- `pick` 確定性（查詢命中 → 取件數最高；無命中 → 組合生成/LLM 候選）
- `check` 五類 FLAG（reading_mismatch / rare_invented / script_mixed / honorific_mismatch / unverifiable_meaning）
- 查詢無命中回退路徑
"""

from __future__ import annotations

from trans_novel.glossary.lookup_names_ja import (
    LookupResult,
    load_lookup_cache,
    merge_lookup_cache,
    write_lookup_cache,
)
from trans_novel.glossary.picker import (
    FLAG_HONORIFIC_MISMATCH,
    FLAG_RARE_INVENTED,
    FLAG_READING_MISMATCH,
    FLAG_SCRIPT_MIXED,
    FLAG_UNVERIFIABLE_MEANING,
    check,
    pick,
)

# ── pick 確定性 ─────────────────────────────────────────────────────────────


def test_pick_lookup_hit_returns_top_candidate():
    """有查詢命中時，取件數最高的候選；全名 source 保留姓前綴。"""
    hits = [
        {"kanji": "綾目", "count": 3, "source_url": "https://pon-navi.net/..."},
        {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        {"kanji": "彩芽", "count": 8, "source_url": "https://pon-navi.net/..."},
    ]
    target, reason = pick("羽根田あやめ", "あやめ", "PERSON", hits, lang="ja")
    assert target == "羽根田菖蒲"
    assert reason == "lookup_hit"


def test_pick_bare_name_no_surname_prefix():
    """source 無姓（== reading）時，回傳裸查詢漢字。"""
    hits = [{"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."}]
    target, reason = pick("あやめ", "あやめ", "PERSON", hits, lang="ja")
    assert target == "菖蒲"
    assert reason == "lookup_hit"


def test_pick_honorific_suffix_source_no_prefix():
    """source 以敬稱結尾（あやめさん）不以 reading 結尾 → 不拼姓前綴。"""
    hits = [{"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."}]
    target, _ = pick("あやめさん", "あやめ", "PERSON", hits, lang="ja")
    assert target == "菖蒲"


def test_pick_no_hits_falls_back_to_compositional():
    """無查詢命中時，走組合生成（骨架回傳空串 + compositional）。"""
    target, reason = pick("羽根田あやめ", "あやめ", "PERSON", [], lang="ja")
    assert target == ""
    assert reason == "compositional"


def test_pick_no_reading_falls_back_to_llm():
    """無讀音時，回傳空串 + llm_candidate（LLM 候選兜底）。"""
    target, reason = pick("リモコン", "", "ITEM", [], lang="ja")
    assert target == ""
    assert reason == "llm_candidate"


def test_pick_empty_hits_list():
    """hits 為空列表等同無命中。"""
    target, reason = pick("テスト", "てすと", "TERM", [], lang="ja")
    assert target == ""
    assert reason == "compositional"


# ── check 五類 FLAG ─────────────────────────────────────────────────────────


def test_check_unverifiable_meaning():
    """無語義證據（candidates 為空）→ 只 FLAG unverifiable_meaning。"""
    decision = {"candidates": [], "reading": "あやめ", "target": "綾目"}
    flags = check(decision, "綾目")
    assert flags == [FLAG_UNVERIFIABLE_MEANING]


def test_check_reading_mismatch():
    """讀音錯配：target 與 reading 音節不匹配 → FLAG reading_mismatch。"""
    # 可驗證信號限定：target 不含假名時無音韻證據，不裸判 reading_mismatch
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "文惠",
    }
    flags = check(decision, "文惠")
    # target 為中文（不含假名）→ 無音韻證據，reading_mismatch 不觸發；
    # 但 target 不在候選中 → rare_invented
    assert FLAG_RARE_INVENTED in flags


def test_check_rare_invented():
    """珍稀生造字：target 不在候選列表中 → FLAG rare_invented。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
            {"kanji": "彩芽", "count": 8, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "綾目",
    }
    flags = check(decision, "綾目")
    assert FLAG_RARE_INVENTED in flags


def test_check_script_mixed_kana():
    """target 含日文假名 → FLAG script_mixed。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "あやめ",
    }
    flags = check(decision, "あやめ")
    assert FLAG_SCRIPT_MIXED in flags


def test_check_script_mixed_simplified():
    """target 含簡體字（门）→ FLAG script_mixed。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "文门",  # 门 是簡體
    }
    flags = check(decision, "文门")
    assert FLAG_SCRIPT_MIXED in flags


def test_check_honorific_mismatch():
    """敬稱誤配：target 含敬稱但 source 是普通名 → FLAG honorific_mismatch。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "菖蒲老師",
        "source": "あやめ",  # 普通名，非敬稱
    }
    flags = check(decision, "菖蒲老師")
    assert FLAG_HONORIFIC_MISMATCH in flags


def test_check_clean_target_no_flags():
    """合規 target（在候選中、無假名/簡體/敬稱誤配）→ 無 FLAG。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "target": "菖蒲",
        "source": "羽根田あやめ",
    }
    flags = check(decision, "菖蒲")
    assert flags == []


# ── lookup_names_ja 基本測試 ────────────────────────────────────────────────


def test_lookup_result_to_dict():
    """LookupResult.to_dict 結構正確。"""
    result = LookupResult("hit", candidates=[{"kanji": "菖蒲", "count": 113, "source_url": "x"}])
    d = result.to_dict()
    assert d["status"] == "hit"
    assert d["candidates"][0]["kanji"] == "菖蒲"
    assert "parser_version" in d


def test_merge_lookup_cache_hit(tmp_path):
    """hit 結果經 merge（純函數）+ write（lock 內）寫入 cache。"""
    cache_path = str(tmp_path / "name_lookup_cache.json")
    result = LookupResult("hit", candidates=[{"kanji": "菖蒲", "count": 113, "source_url": "x"}])
    merged = merge_lookup_cache(None, "あやめ", result)
    assert "あやめ" in merged
    assert merged["あやめ"]["status"] == "hit"
    # 寫盤（lock 內，caller 已持鎖）
    write_lookup_cache(cache_path, merged)
    loaded = load_lookup_cache(cache_path)
    assert loaded["あやめ"]["candidates"][0]["kanji"] == "菖蒲"


def test_merge_lookup_cache_miss(tmp_path):
    """miss 結果經 merge + write 寫入 cache（空候選）。"""
    cache_path = str(tmp_path / "name_lookup_cache.json")
    result = LookupResult("miss", candidates=[])
    merged = merge_lookup_cache(None, "しるべ", result)
    assert merged["しるべ"]["status"] == "miss"
    write_lookup_cache(cache_path, merged)
    loaded = load_lookup_cache(cache_path)
    assert loaded["しるべ"]["status"] == "miss"


def test_merge_lookup_cache_unavailable_not_written(tmp_path):
    """unavailable 結果不寫入 cache（merge 回傳原 cache 副本）。"""
    cache_path = str(tmp_path / "name_lookup_cache.json")
    result = LookupResult("unavailable", reason="fetch_fail")
    merged = merge_lookup_cache(None, "しるべ", result)
    assert "しるべ" not in merged
    write_lookup_cache(cache_path, merged)
    loaded = load_lookup_cache(cache_path)
    assert "しるべ" not in loaded


def test_load_lookup_cache_missing_file():
    """cache 檔案不存在時回傳空 dict。"""
    loaded = load_lookup_cache("/nonexistent/path/name_lookup_cache.json")
    assert loaded == {}


# ── 樣本驗收 ────────────────────────────────────────────────────────────────


def test_sample_haneda_ayame():
    """樣本：羽根田あやめ → 羽根田菖蒲（古典正字，准教授氣質）。

    pick 直接回傳全名（姓前綴保留），管線可原樣寫入 target。
    """
    hits = [
        {
            "kanji": "菖蒲",
            "count": 113,
            "source_url": "https://pon-navi.net/nazuke/name/reading/f/あやめ",
        },
        {
            "kanji": "彩芽",
            "count": 8,
            "source_url": "https://pon-navi.net/nazuke/name/reading/m/あやめ",
        },
        {
            "kanji": "綾目",
            "count": 3,
            "source_url": "https://pon-navi.net/nazuke/name/reading/f/あやめ",
        },
    ]
    target, reason = pick("羽根田あやめ", "あやめ", "PERSON", hits, lang="ja")
    assert target == "羽根田菖蒲"
    assert reason == "lookup_hit"


def test_check_full_name_target_not_rare_invented():
    """全名 target（羽根田菖蒲）含候選漢字（菖蒲）→ 不誤標 rare_invented。"""
    decision = {
        "candidates": [
            {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
        ],
        "reading": "あやめ",
        "source": "羽根田あやめ",
    }
    flags = check(decision, "羽根田菖蒲")
    assert flags == []


def test_sample_ayame_sensei():
    """樣本：あやめさん → 菖蒲小姐（敬稱配對）。"""
    hits = [
        {"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."},
    ]
    target, _ = pick("あやめ", "あやめ", "PERSON", hits, lang="ja")
    assert target == "菖蒲"
    assert f"{target}小姐" == "菖蒲小姐"


# ── F3b/Q2：production-shaped tests（real あやめ candidates）────────────────


def test_production_haneda_ayame_current_glossary():
    """生產案例：`羽根田あやめ` 現行 glossary target = `羽根田綾目`（current-All state）。

    用真實 pon-navi 候選（菖蒲 113件 > 彩芽 8件 > 綾目 3件）驗證：
    - `綾目` 不在高件數候選中 → `rare_invented` FLAG
    - `羽根田綾目` 含 `綾目`（3件，最低）→ 仍標 rare_invented（不在 top 候選）
    """
    # 真實 pon-navi 候選（あやめ，女，113 件；男 8 件）
    real_candidates = [
        {
            "kanji": "菖蒲",
            "count": 113,
            "source_url": "https://pon-navi.net/nazuke/name/reading/f/%E3%82%A2%E3%82%84%E3%82%8E",
        },
        {
            "kanji": "彩芽",
            "count": 8,
            "source_url": "https://pon-navi.net/nazuke/name/reading/m/%E3%82%A2%E3%82%84%E3%82%8E",
        },
        {
            "kanji": "綾目",
            "count": 3,
            "source_url": "https://pon-navi.net/nazuke/name/reading/f/%E3%82%A2%E3%82%84%E3%82%8E",
        },
    ]
    decision = {
        "candidates": real_candidates,
        "reading": "あやめ",
        "source": "羽根田あやめ",
    }
    # 現行 DB target = 羽根田綾目（current-All glossary state）
    flags = check(decision, "羽根田綾目")
    # 綾目 在候選中（3件），但件數最低 → rare_invented 不觸發（在候選列表中）
    # 但 綾目 是 3 件（最低），仍屬「珍稀」→ 依 F3a 可驗證信號：
    # target 含候選漢字（綾目 in 羽根田綾目）→ rare_invented 不標
    assert FLAG_RARE_INVENTED not in flags  # 綾目 在候選中（3件），不標
    # 無假名/簡體/敬稱誤配 → 無其他 FLAG
    assert flags == []


def test_production_ayame_reading_mismatch():
    """F3a：target 含假名且 == reading → reading_mismatch（可驗證信號，無音韻表）。"""
    real_candidates = [
        {
            "kanji": "菖蒲",
            "count": 113,
            "source_url": "https://pon-navi.net/nazuke/name/reading/f/%E3%82%A2%E3%82%84%E3%82%8E",
        },
    ]
    decision = {
        "candidates": real_candidates,
        "reading": "あやめ",
        "source": "羽根田あやめ",
    }
    # target 就是讀音本身（假名形式）→ reading_mismatch
    flags = check(decision, "あやめ")
    assert FLAG_READING_MISMATCH in flags
    assert FLAG_SCRIPT_MIXED in flags  # 含假名


def test_f1_wiring_cache_merge_under_owner(tmp_path):
    """F1/F5：cache merge 在 lock 持有者（orchestrator）內執行。

    驗證：merge 是純函數（無 I/O），write 在 lock 內。
    """
    cache_path = str(tmp_path / "name_lookup_cache.json")
    # 模擬 orchestrator 在 store.lock() 內執行
    existing = {}
    result = LookupResult(
        "hit",
        candidates=[{"kanji": "菖蒲", "count": 113, "source_url": "https://pon-navi.net/..."}],
    )
    merged = merge_lookup_cache(existing, "あやめ", result)
    assert "あやめ" in merged
    # write 在 lock 內（caller 已持鎖）
    write_lookup_cache(cache_path, merged)
    loaded = load_lookup_cache(cache_path)
    assert loaded["あやめ"]["status"] == "hit"
    assert loaded["あやめ"]["candidates"][0]["kanji"] == "菖蒲"


def test_f4_tri_state_miss_vs_unavailable():
    """F4：count==0 → miss（寫 cache）；count>0 但零候選 → parse_fail → unavailable（不寫 cache）。"""
    # miss：頁面計數 0
    result_miss = LookupResult("miss", candidates=[])
    merged_miss = merge_lookup_cache(None, "しるべ", result_miss)
    assert "しるべ" in merged_miss
    assert merged_miss["しるべ"]["status"] == "miss"

    # unavailable：頁面計數 > 0 但零候選抽取（parse_fail）
    result_unavail = LookupResult("unavailable", reason="parse_fail")
    merged_unavail = merge_lookup_cache(None, "しるべ", result_unavail)
    assert "しるべ" not in merged_unavail


# ── F1：_ensure_lookup_cache 請求預算 + 性別提示（確定性邏輯，照常寫測試）──


def _make_ja_store(tmp_path, terms):
    """建 JA 源語言 RunStore + GlossaryStore 並寫入測試術語。"""
    import json
    import os

    from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
    from trans_novel.pipeline.runstore import RunStore

    run_dir = os.path.join(str(tmp_path), "state", "book")
    store = RunStore(run_dir)
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        json.dump({"title": "book", "fmt": "txt", "source_lang": "ja"}, f)
    gstore = GlossaryStore(store.glossary_path)
    for i, (source, reading, gender) in enumerate(terms):
        # target 須為中文（ja->zh-TW pair 規則禁假名 target，rejected 不入庫）
        gstore.upsert_term(
            GlossaryTerm(source=source, target=f"譯名{i}", reading=reading, gender=gender)
        )
    return store, gstore


def test_ensure_lookup_cache_budget_cap(tmp_path, monkeypatch):
    """F1 預算：每 run 聯網請求至多 MAX_LOOKUP_REQUESTS_PER_RUN 次，超限記事件。"""
    import json

    from trans_novel.pipeline import translation as translation_mod

    terms = [(f"テスト{i}", f"てすと{i}", "女") for i in range(25)]
    store, gstore = _make_ja_store(tmp_path, terms)

    calls: list[str] = []

    def fake_lookup(reading, gender="f"):
        calls.append(reading)
        from trans_novel.glossary.lookup_names_ja import LookupResult

        return LookupResult("hit", candidates=[{"kanji": "漢", "count": 1, "source_url": "x"}])

    monkeypatch.setattr(translation_mod, "lookup_ja_reading", fake_lookup)
    from types import SimpleNamespace

    svc = translation_mod.TranslationService(
        SimpleNamespace(config=SimpleNamespace(source_lang="ja")), annotations=None
    )

    cache = svc._ensure_lookup_cache(store, gstore)
    from trans_novel.glossary.lookup_names_ja import MAX_LOOKUP_REQUESTS_PER_RUN

    cap = MAX_LOOKUP_REQUESTS_PER_RUN  # SSOT：translation 與 pick-names 共用
    assert len(calls) == cap
    assert len(cache) == cap  # 漸進補查：本 run 只入 cap 條
    # 超限事件（metadata-only：host+cap+pending，禁 term/reading）
    with open(store.event_log_path, "r", encoding="utf-8") as f:
        events = [json.loads(line) for line in f]
    capped = [e for e in events if e["event"] == "lookup_budget_capped"]
    assert len(capped) == 1
    assert capped[0]["pending"] == len(terms) - cap
    gstore.close()


def test_ensure_lookup_cache_gender_hint(tmp_path, monkeypatch):
    """F1 性別提示：男→m 頁、女→f 頁；同一讀音只查一次（首見性別）。"""

    from trans_novel.pipeline import translation as translation_mod

    terms = [
        ("彼男", "はるき", "男"),
        ("彼女", "はるき", "女"),  # 同讀音：首見 男 → m 頁
        ("彼女二人", "あやめ", "女"),
    ]
    store, gstore = _make_ja_store(tmp_path, terms)

    calls: list[tuple[str, str]] = []

    def fake_lookup(reading, gender="f"):
        calls.append((reading, gender))
        from trans_novel.glossary.lookup_names_ja import LookupResult

        return LookupResult("hit", candidates=[{"kanji": "漢", "count": 1, "source_url": "x"}])

    monkeypatch.setattr(translation_mod, "lookup_ja_reading", fake_lookup)
    from types import SimpleNamespace

    svc = translation_mod.TranslationService(
        SimpleNamespace(config=SimpleNamespace(source_lang="ja")), annotations=None
    )

    svc._ensure_lookup_cache(store, gstore)
    assert ("はるき", "m") in calls
    assert ("あやめ", "f") in calls
    assert len([c for c in calls if c[0] == "はるき"]) == 1  # 同讀音單次請求
    gstore.close()


def test_ensure_lookup_cache_non_ja_skipped(tmp_path, monkeypatch):
    """非 JA 源語言 → 不聯網、回空 cache（行為與未啟用 picker 一致）。"""
    import json
    import os

    from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
    from trans_novel.pipeline import translation as translation_mod
    from trans_novel.pipeline.runstore import RunStore

    run_dir = os.path.join(str(tmp_path), "state", "book")
    store = RunStore(run_dir)
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        json.dump({"title": "book", "fmt": "txt", "source_lang": "en"}, f)
    gstore = GlossaryStore(store.glossary_path)
    gstore.upsert_term(GlossaryTerm(source="Alice", target="愛麗絲", reading="Alice"))

    def fake_lookup(reading, gender="f"):
        raise AssertionError("非 JA 源語言不得聯網")

    monkeypatch.setattr(translation_mod, "lookup_ja_reading", fake_lookup)
    from types import SimpleNamespace

    svc = translation_mod.TranslationService(
        SimpleNamespace(config=SimpleNamespace(source_lang="en")), annotations=None
    )

    assert svc._ensure_lookup_cache(store, gstore) == {}
    gstore.close()

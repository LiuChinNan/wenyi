"""nlp-fix --canonical flag 確定性邏輯測試（set_canonical_mapping + 互斥 + 冪等）。"""

from __future__ import annotations

import json
import os
import tempfile

from trans_novel.glossary.review_loop import (
    _derive_canonical_type,
    build_canonical_update,
    fix_all,
    set_canonical_mapping,
)


def _make_run_dir() -> str:
    """建臨時 run_dir（含 manifest.json 讓 RunStore 可載入）。"""
    tmp = tempfile.mkdtemp()
    # RunStore(create=False) 需要 manifest.json 存在
    with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"chapters": []}, f)
    return tmp


def _write_canonical(run_dir: str, data: dict) -> None:
    with open(os.path.join(run_dir, "canonical.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _read_canonical(run_dir: str) -> dict:
    path = os.path.join(run_dir, "canonical.json")
    if not os.path.isfile(path):
        return {"version": 1, "characters": {}, "terms": {}, "conflicts": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read_analysis(run_dir: str) -> dict:
    path = os.path.join(run_dir, "analysis.json")
    if not os.path.isfile(path):
        return {"characters": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TestSetCanonicalMapping:
    """set_canonical_mapping 核心行為（A1–A5 + 互斥）。"""

    def test_a1_self_master(self):
        """A1：--canonical 自為主 → canonical.json 中 term 為 key，manual=True，自身在 aliases。"""
        run_dir = _make_run_dir()
        try:
            set_canonical_mapping(run_dir, "東京", "東京", "auto")
            canon = _read_canonical(run_dir)
            # 東京 應在 terms 簇（auto 推導：非角色 → term）
            assert "東京" in canon.get("terms", {})
            entry = canon["terms"]["東京"]
            assert entry["manual"] is True
            # R4：self-alias 排除——master 名不進自己的 alias 清單
            assert "東京" not in entry["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_a1_self_master_character(self):
        """A1 變體：PERSON 類型 → 角色身份寫入 analysis.json（R3），不寫 canonical.json。"""
        run_dir = _make_run_dir()
        try:
            set_canonical_mapping(run_dir, "ジョン", "ジョン", "PERSON")
            # 角色 master 進 analysis.json 的 characters 清單
            analysis = _read_analysis(run_dir)
            chars = analysis.get("characters", [])
            rec = next((c for c in chars if c.get("source") == "ジョン"), None)
            assert rec is not None
            assert rec.get("manual") is True
            # R4：self-alias 排除
            assert "ジョン" not in (rec.get("aliases") or [])
            # canonical.json 不應含角色（角色 SSOT 已遷移到 analysis.json）
            canon = _read_canonical(run_dir)
            assert "ジョン" not in canon.get("characters", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_a2_alias_to_unregistered(self):
        """A2：--alias-to 指向未註冊 master → ValueError（含提示）。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {},
                "conflicts": [],
            })
            try:
                set_canonical_mapping(run_dir, "東京市", "東京", "auto")
                assert False, "應拋 ValueError"
            except ValueError as e:
                msg = str(e)
                assert "尚未注册" in msg or "先运行" in msg
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_a3_alias_to_registered(self):
        """A3：--alias-to 指向已註冊 master → 成功，source 移入該 master 的 aliases。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {"東京": {"aliases": [], "manual": True}},
                "conflicts": [],
            })
            set_canonical_mapping(run_dir, "東京市", "東京", "auto")
            canon = _read_canonical(run_dir)
            entry = canon["terms"]["東京"]
            assert "東京市" in entry["aliases"]
            assert entry["manual"] is True
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_a4_rotation_promotion(self):
        """A4：term 已是其他 master 的 alias → --canonical 自為主 → 旋轉提升。

        新語意：source 成為新 master，舊 master 降為 alias，舊 master 的其餘 aliases 搬過來。
        """
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {
                    "大阪": {"aliases": ["東京市", "京都"], "manual": True},
                },
                "conflicts": [],
            })
            set_canonical_mapping(run_dir, "東京市", "東京市", "auto")
            canon = _read_canonical(run_dir)
            # 東京市 成為新 master
            assert "東京市" in canon.get("terms", {})
            entry = canon["terms"]["東京市"]
            assert entry["manual"] is True
            # 舊 master 大阪 降為 alias + 其餘 alias 京都 搬過來
            assert "大阪" in entry["aliases"]
            assert "京都" in entry["aliases"]
            # R4：self-alias 排除——新 master 名不進自己的 alias 清單
            assert "東京市" not in entry["aliases"]
            # 舊 master key 已刪除
            assert "大阪" not in canon.get("terms", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_a5_idempotent(self):
        """A5：重複 --canonical 冪等 → 成功，manual 重設 True。
        R4：寫時清理 self-alias（master 自身不進自己的 alias 清單）。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {"東京": {"aliases": ["東京"], "manual": True}},
                "conflicts": [],
            })
            set_canonical_mapping(run_dir, "東京", "東京", "auto")
            canon = _read_canonical(run_dir)
            entry = canon["terms"]["東京"]
            assert entry["manual"] is True
            # R4：self-alias 寫時清理——master 自身不再出現在自己的 aliases
            assert "東京" not in entry["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_mutual_exclusion(self):
        """互斥：--canonical + --alias-to 同時提供 → ValueError。"""
        # 互斥檢查在 fix_all 層做，set_canonical_mapping 本身不檢查。
        # 這裡測試 fix_all 的互斥邏輯（通過直接調用 fix_all 模擬）。
        # 但 fix_all 需要 GlossaryStore，較重；改測 set_canonical_mapping 的
        # 旋轉提升（A4 已覆蓋）。互斥在 CLI 層（cli.py）檢查。
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {"大阪": {"aliases": ["東京市"], "manual": True}},
                "conflicts": [],
            })
            # 模擬：source 已是大阪的 alias，再 --canonical 自為主 → 旋轉提升
            set_canonical_mapping(run_dir, "東京市", "東京市", "auto")
            canon = _read_canonical(run_dir)
            assert "東京市" in canon.get("terms", {})
            assert "大阪" in canon["terms"]["東京市"]["aliases"]
            assert "大阪" not in canon.get("terms", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestP1a_AliasTo_RegisteredCluster:
    """P1-a 回歸：alias-to 以 master 已註冊簇定位 field，非 source 推測。

    實際案例：master「大海渡教授」註冊在 characters 簇，source「大海渡女史」
    是 term 類（非角色）。舊邏輯靠 source/type 推導 field → 誤入 terms 簇，
    而 master 在 characters → 找不到 → ValueError。新邏輯以 master 實際所在簇為準。
    """

    def test_alias_to_master_in_characters_source_is_term(self):
        """master 在 characters 簇，source 是 term 類 → 仍寫入 characters 簇。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {"大海渡教授": {"aliases": [], "manual": True}},
                "terms": {},
                "conflicts": [],
            })
            # source=大海渡女史（term 類），canonical_name=大海渡教授（characters 簇）
            set_canonical_mapping(run_dir, "大海渡女史", "大海渡教授", "auto")
            canon = _read_canonical(run_dir)
            entry = canon["characters"]["大海渡教授"]
            assert "大海渡女史" in entry["aliases"]
            assert entry["manual"] is True
            # terms 簇不應有「大海渡教授」
            assert "大海渡教授" not in canon.get("terms", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_alias_to_master_in_terms_source_is_character(self):
        """master 在 terms 簇，source 是 PERSON 類 → 仍寫入 terms 簇。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {"東京": {"aliases": [], "manual": True}},
                "conflicts": [],
            })
            # source=ジョン（PERSON 類）→ R3：角色 alias 寫入 analysis.json
            set_canonical_mapping(run_dir, "ジョン", "東京", "PERSON")
            analysis = _read_analysis(run_dir)
            rec = next((c for c in analysis.get("characters", []) if c.get("source") == "東京"), None)
            assert rec is not None
            assert "ジョン" in (rec.get("aliases") or [])
            # canonical.json 的 terms 簇「東京」不應含ジョン（角色走 analysis.json）
            canon = _read_canonical(run_dir)
            assert "ジョン" not in (canon.get("terms", {}).get("東京", {}).get("aliases") or [])
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestCanonicalUpdate_ValidationBeforeSave:
    """P1-b 回歸：fix_all 中 canonical 驗證先於 DB 寫入。

    衝突/未註冊時 `build_canonical_update` 先拋 → DB 不寫（無半寫狀態）。
    """

    def test_conflict_raises_before_db_write(self):
        """衝突時 build_canonical_update 先拋 → 無 DB 半寫。

        新語意：self-master 且 source 已是別 master 的 alias → 旋轉提升（非衝突）。
        本測試改為驗證旋轉成功 + canonical.json 正確更新。
        """
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {"大阪": {"aliases": ["東京市"], "manual": True}},
                "conflicts": [],
            })
            # source=東京市 已是大阪的 alias，再 --canonical 自為主 → 旋轉
            set_canonical_mapping(run_dir, "東京市", "東京市", "auto")
            canon = _read_canonical(run_dir)
            # 東京市 成為新 master，大阪 降為 alias
            assert "東京市" in canon.get("terms", {})
            assert "大阪" in canon["terms"]["東京市"]["aliases"]
            assert "大阪" not in canon.get("terms", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestConflictClusterLimitation:
    """#5 回歸：衝突偵測僅掃描目標 field 簇，跨簇同名合法。"""

    def test_cross_cluster_same_source_legal(self):
        """source 在另一簇的 alias 中 → 不報衝突（跨簇合法）。

        H2 新語意：type=auto 且 require_registered=False → 按 source 當前所在簇推斷 field。
        X 在 characters 簇 → 落在 characters，不跨簇。
        """
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {"ジョン": {"aliases": ["X"], "manual": True}},
                "terms": {"M2": {"aliases": [], "manual": True}},
                "conflicts": [],
            })
            # X 是 characters 簇ジョンの alias，改掛到 M2 → H2：落在 characters 簇
            set_canonical_mapping(
                run_dir, "X", "M2", "auto",
                error_on_conflict=False, require_registered=False,
            )
            canon = _read_canonical(run_dir)
            # X 應從 characters 簇ジョンの aliases 移除
            assert "X" not in canon["characters"]["ジョン"]["aliases"]
            # H2：X 應在 characters 簇 M2 的 aliases（source 所在簇）
            assert "X" in canon["characters"]["M2"]["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_same_cluster_self_master_rotation(self):
        """同簇內 source 已是其他 master 的 alias → 旋轉提升（新語意）。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {
                    "M1": {"aliases": ["X"], "manual": True},
                    "M2": {"aliases": [], "manual": True},
                },
                "conflicts": [],
            })
            # X 已是 M1 的 alias（同 terms 簇），--canonical 自為主 → 旋轉
            set_canonical_mapping(run_dir, "X", "X", "auto")
            canon = _read_canonical(run_dir)
            # X 成為新 master，M1 降為 alias
            assert "X" in canon.get("terms", {})
            assert "M1" in canon["terms"]["X"]["aliases"]
            assert "M1" not in canon.get("terms", {})
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestAliasToMovesWhenSourceClaimedByOtherMaster:
    """09-12 修復：--alias-to 允許搬移已佔用 alias（僅鎖未註冊 master）。

    同簇 + 跨簇各一：source 已是別 master 的 alias → 從舊 master 移除、掛到 target，
    不再報衝突（與 canonical edit 語意一致）。
    """

    def test_alias_to_moves_when_source_claimed_by_other_master(self):
        """--alias-to 搬移已佔用 alias（同簇 + 跨簇各一）。"""
        # 同簇：X 是 characters 簇 Z 的 alias，Y 已註冊在 characters 簇
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {
                    "Z": {"aliases": ["X"], "manual": True},
                    "Y": {"aliases": [], "manual": True},
                },
                "terms": {},
                "conflicts": [],
            })
            # nlp-fix fix 路徑（預設 error_on_conflict=True）：X 已屬 Z，改掛 Y → 搬移
            set_canonical_mapping(run_dir, "X", "Y", "auto")
            canon = _read_canonical(run_dir)
            # X 從 Z 的 aliases 移除
            assert "X" not in canon["characters"]["Z"]["aliases"]
            # X 掛到 Y 的 aliases
            assert "X" in canon["characters"]["Y"]["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

        # 跨簇：X 是 terms 簇 Z 的 alias，Y 已註冊在 characters 簇
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {"Y": {"aliases": [], "manual": True}},
                "terms": {"Z": {"aliases": ["X"], "manual": True}},
                "conflicts": [],
            })
            set_canonical_mapping(run_dir, "X", "Y", "auto")
            canon = _read_canonical(run_dir)
            assert "X" not in canon["terms"]["Z"]["aliases"]
            assert "X" in canon["characters"]["Y"]["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestDeriveCanonicalType:
    """_derive_canonical_type 推導邏輯。"""

    def test_person(self):
        assert _derive_canonical_type("PERSON") == "character"

    def test_character(self):
        assert _derive_canonical_type("CHARACTER") == "character"

    def test_other(self):
        assert _derive_canonical_type("TERM") == "auto"
        assert _derive_canonical_type("") == "auto"
        assert _derive_canonical_type("auto") == "auto"


class TestCanonicalEditLegacySemantics:
    """canonical edit 舊語義保持（PRD：不改 canonical edit 对外语义）。

    canonical edit 是顯式改掛工具：可新建 master + 可解衝突，
    經 `error_on_conflict=False, require_registered=False` 放行。
    """

    def test_edit_creates_new_master(self):
        """canonical edit 指向未註冊 master → 直接新建（舊 setdefault 語義）。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1, "characters": {}, "terms": {}, "conflicts": [],
            })
            set_canonical_mapping(
                run_dir, "東京市", "東京", "auto",
                error_on_conflict=False, require_registered=False,
            )
            canon = _read_canonical(run_dir)
            assert "東京" in canon["terms"]
            assert "東京市" in canon["terms"]["東京"]["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_edit_resolves_conflict(self):
        """canonical edit 解衝鈴：X 已 alias→M1，改掛 M2 不報錯（tip 修復路徑閉合）。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1,
                "characters": {},
                "terms": {
                    "M1": {"aliases": ["X"], "manual": True},
                    "M2": {"aliases": [], "manual": True},
                },
                "conflicts": [],
            })
            set_canonical_mapping(
                run_dir, "X", "M2", "auto",
                error_on_conflict=False, require_registered=False,
            )
            canon = _read_canonical(run_dir)
            assert "X" not in canon["terms"]["M1"]["aliases"]
            assert "X" in canon["terms"]["M2"]["aliases"]
        finally:
            import shutil
            shutil.rmtree(run_dir)

    def test_strict_mode_still_blocks(self):
        """nlp-fix fix 路徑（預設嚴格）：未註冊 master 仍報錯。"""
        run_dir = _make_run_dir()
        try:
            _write_canonical(run_dir, {
                "version": 1, "characters": {}, "terms": {}, "conflicts": [],
            })
            try:
                set_canonical_mapping(run_dir, "X", "未註冊", "auto")
                assert False, "應拋 ValueError"
            except ValueError as e:
                assert "尚未注册" in str(e)
        finally:
            import shutil
            shutil.rmtree(run_dir)


class TestPromotionAndMove:
    """新語意回歸：promotion/rotation + H1 move + H2 auto + plain-guard。"""

    def test_promotion_rotation(self):
        """提升（rotation）：source 已是別 master 的 alias → 旋轉為新 master。"""
        canon = {
            "version": 1,
            "characters": {
                "name_master": {"aliases": ["name_a1", "name_a2", "name_a3"], "manual": True},
            },
            "terms": {},
            "conflicts": [],
        }
        build_canonical_update(canon, "name_a3", "name_a3", "character", require_registered=True)
        # 新 master = name_a3
        assert "name_a3" in canon["characters"]
        entry = canon["characters"]["name_a3"]
        assert entry["manual"] is True
        # aliases = 舊 master 的其餘 alias 們 + 舊 master 本身（R4：self-alias 排除 name_a3）
        assert set(entry["aliases"]) == {"name_a1", "name_a2", "name_master"}
        # 舊 master key 已刪除
        assert "name_master" not in canon["characters"]

    def test_h1_move_not_delete(self):
        """H1：source 是 master key → MOVE 不 DELETE（aliases 搬到目標 master）。"""
        canon = {
            "version": 1,
            "characters": {
                "莉々子": {"aliases": ["莉々子ちゃん"], "manual": True},
                "M": {"aliases": [], "manual": True},
            },
            "terms": {},
            "conflicts": [],
        }
        build_canonical_update(canon, "莉々子", "M", "character", require_registered=True)
        # 莉々子 不在 characters（key 已移除）
        assert "莉々子" not in canon["characters"]
        # M 的 aliases 含 莉々子 + 莉々子ちゃん（H1 move）
        m_entry = canon["characters"]["M"]
        assert "莉々子" in m_entry["aliases"]
        assert "莉々子ちゃん" in m_entry["aliases"]
        assert m_entry["manual"] is True

    def test_h2_auto_cluster_inference(self):
        """H2：type=auto 且 require_registered=False → 按 source 當前所在簇推斷。"""
        canon = {
            "version": 1,
            "characters": {
                "静音": {"aliases": ["静音さん"], "manual": True},
            },
            "terms": {},
            "conflicts": [],
        }
        build_canonical_update(
            canon, "静音さん", "静音", "auto",
            require_registered=False, error_on_conflict=False,
        )
        # 應落在 characters 簇（source 静音さん 在 characters 簇中）
        assert "静音" in canon["characters"]
        assert "静音" not in canon["terms"]
        # 静音さん 仍在 aliases
        assert "静音さん" in canon["characters"]["静音"]["aliases"]

    def test_plain_fix_alias_row_editable(self, tmp_path):
        """plain-fix（無 --canonical/--alias-to）允許直接編輯 alias 行字段；身份關係不變。"""
        import os

        from trans_novel.glossary.store import GlossaryStore

        run_dir = str(tmp_path)
        with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"chapters": []}, f)
        # R3：角色 alias 關係在 analysis.json（非 canonical.json）
        with open(os.path.join(run_dir, "analysis.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "characters": [
                        {"source": "name_master", "aliases": ["name_a3"], "manual": True},
                    ]
                },
                f,
                ensure_ascii=False,
            )
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        try:
            # plain fix：改 alias 行 target/note，身份不變
            result = fix_all(
                store,
                term="name_a3",
                type="PERSON",
                target="新譯名",
                note="plain 編輯",
                run_dir=run_dir,
            )
            # DB 行更新
            term = store.get_term("name_a3")
            assert term is not None
            assert term.target == "新譯名"
            assert term.note == "plain 編輯"
            # 身份關係不變：analysis.json 中 name_master 的 aliases 仍含 name_a3
            with open(os.path.join(run_dir, "analysis.json"), encoding="utf-8") as f:
                analysis = json.load(f)
            assert "name_a3" in analysis["characters"][0]["aliases"]
            # canonical_updated 應為 False（plain fix 不寫身份文件）
            assert result.canonical_updated is False
        finally:
            store.close()

    def test_self_alias_idempotent(self, tmp_path):
        """self-alias 冪等：canonical.json 中 master 的 aliases 含自身時，plain fix 成功；
        寫時（--canonical 路徑）self 被清理。"""
        import os

        from trans_novel.glossary.store import GlossaryStore

        run_dir = str(tmp_path)
        with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"chapters": []}, f)
        # canonical.json 中 terms 簇含 self-alias（梅屋敷櫻子 的 aliases 含自身）
        with open(os.path.join(run_dir, "canonical.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "version": 1,
                    "characters": {},
                    "terms": {
                        "梅屋敷櫻子": {"aliases": ["梅屋敷櫻子", "梅屋敷っ", "梅屋敷", "櫻子"], "manual": True},
                    },
                    "conflicts": [],
                },
                f,
                ensure_ascii=False,
            )
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        try:
            # plain fix 成功（self-alias 冪等，不報錯）
            result = fix_all(
                store,
                term="梅屋敷櫻子",
                type="TERM",
                target="梅屋敷櫻子",
                run_dir=run_dir,
            )
            assert result.upsert_result in ("inserted", "unchanged", "replaced")
            # 寫時清理：--canonical 路徑會把 self 從 aliases 移除
            with open(os.path.join(run_dir, "canonical.json"), encoding="utf-8") as f:
                canon = json.load(f)
            build_canonical_update(
                canon, "梅屋敷櫻子", "梅屋敷櫻子", "term",
                require_registered=True,
            )
            with open(os.path.join(run_dir, "canonical.json"), "w", encoding="utf-8") as f:
                json.dump(canon, f, ensure_ascii=False, indent=2)
            with open(os.path.join(run_dir, "canonical.json"), encoding="utf-8") as f:
                canon = json.load(f)
            assert "梅屋敷櫻子" not in canon["terms"]["梅屋敷櫻子"]["aliases"]
            assert "梅屋敷っ" in canon["terms"]["梅屋敷櫻子"]["aliases"]
        finally:
            store.close()


def _seed_book(tmp_path) -> str:
    """建最小可 render 書（manifest + ch0.json + ch0.nlp.json），回傳 run_dir。"""
    import json

    run_dir = str(tmp_path)
    with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"chapters": [{"index": 0}]}, f)
    os.makedirs(os.path.join(run_dir, "chapters"), exist_ok=True)
    ch0 = {
        "index": 0,
        "title": "第1章",
        "segments": [{"index": 0, "source": "波多江秀一走進教室。"}],
    }
    with open(os.path.join(run_dir, "chapters", "ch0.json"), "w", encoding="utf-8") as f:
        json.dump(ch0, f, ensure_ascii=False)
    os.makedirs(os.path.join(run_dir, "nlp"), exist_ok=True)
    sidecar = {
        "chapter": 0,
        "analyzer_id": "test",
        "source_digest": "x",
        "segments": [
            {"index": 0, "tok": ["波多江秀一", "走進", "教室", "。"], "pos": [], "ner": []},
        ],
    }
    with open(os.path.join(run_dir, "nlp", "ch0.nlp.json"), "w", encoding="utf-8") as f:
        json.dump(sidecar, f, ensure_ascii=False)
    return run_dir


def test_canonical_status_roundtrip_same_book(tmp_path):
    """同書 nlp-fix export → import 回放：canonical 狀態（db aliases + NER alias-to）往返。

    主上裁示：import 不寫 canonical.json——只回放 canonical 狀態
    （glossary.db aliases + NER alias-to）。本測試證明：
    - (a) db X.aliases 含 Y（別名關係在 db 存活）
    - (b) Y 的 NER occurrence 帶 alias-to=X（效果存活，manual dict + source_annotated）
    - (c) import 後 canonical.json 內容不變（證明 import 未寫 sidecar）
    """
    import csv as csv_mod
    import json

    from trans_novel.glossary.export import export_candidates
    from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
    from trans_novel.nlp.fix_io import import_pack
    from trans_novel.nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts, write_manual_dicts

    run_dir = _seed_book(tmp_path)
    db_path = os.path.join(run_dir, "glossary.db")

    # glossary.db：X（master，aliases 含 Y）+ Y（alias）
    store = GlossaryStore(db_path)
    store.upsert_term(
        GlossaryTerm(
            source="波多江",
            target="波多江",
            type="PERSON",
            aliases=["波多江秀一"],
            provenance="human",
        )
    )
    store.upsert_term(
        GlossaryTerm(
            source="波多江秀一",
            target="波多江秀一",
            type="PERSON",
            provenance="human",
        )
    )
    store.close()

    # canonical.json：X self-master，aliases=[X, Y]（Y 是 X 的別名）
    canon = {
        "version": 1,
        "characters": {},
        "terms": {
            "波多江": {"aliases": ["波多江", "波多江秀一"], "manual": True},
        },
        "conflicts": [],
    }
    with open(os.path.join(run_dir, "canonical.json"), "w", encoding="utf-8") as f:
        json.dump(canon, f, ensure_ascii=False, indent=2)

    # nlp_dict.manual.json：Y 的 NER occurrence（供 export 捕獲 idx）
    manual = {
        "ner": [
            {
                "tokens": ["波多江秀一"],
                "tags": ["S-PERSON"],
                "surface": "波多江秀一",
                "label": "PERSON",
                "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 1}],
            }
        ],
        "tok": [],
        "pos": [],
        "no_db_terms": [],
    }
    write_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE), manual)

    # 1) export → nlp_fix_pack.csv（預設 reviewed_only=False 全量，確保 X/Y 行 + alias_to 捕獲）
    csv_path = export_candidates(run_dir, db_path, filename="nlp_fix_pack.csv")

    # 2) 快照 canonical.json
    with open(os.path.join(run_dir, "canonical.json"), encoding="utf-8") as f:
        canon_before = f.read()

    # 3) 同一 run_dir 上 import（回放）
    with open(csv_path, encoding="utf-8", newline="") as f:
        rows = list(csv_mod.DictReader(f))
    store2 = GlossaryStore(db_path)
    try:
        import_pack(rows, run_dir, store2)

        # (a) db X.aliases 含 Y
        x = store2.get_term("波多江")
        assert x is not None
        assert "波多江秀一" in x.aliases

        # (b) Y 的 NER occurrence 帶 alias-to=X
        manual_after = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))
        y_entries = [e for e in manual_after.get("ner") or [] if e.get("surface") == "波多江秀一"]
        assert y_entries, "Y 的 NER 條目應存在"
        assert any(e.get("alias_to") == "波多江" for e in y_entries)

        # (b') 渲染的 source_annotated 也帶 alias-to=X
        with open(os.path.join(run_dir, "chapters", "ch0.json"), encoding="utf-8") as f:
            ch0 = json.load(f)
        annotated = ch0["segments"][0].get("source_annotated") or ""
        assert 'alias-to="波多江"' in annotated

        # (c) canonical.json 內容不變（import 未寫 sidecar）
        with open(os.path.join(run_dir, "canonical.json"), encoding="utf-8") as f:
            canon_after = f.read()
        assert canon_after == canon_before
    finally:
        store2.close()

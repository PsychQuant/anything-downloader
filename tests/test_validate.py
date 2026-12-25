"""validate.py 的 lint 規則測試。

每條規則對應 spec §9，且每條都對應一個【真實會發生的錯誤】——
不是為了湊覆蓋率。註解裡寫的是「不擋會怎樣」，不是「這條在測什麼」。
"""
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import validate  # noqa: E402
from validate import (  # noqa: E402
    lint_record,
    check_collisions,
    schema_errors,
    portability_errors,
    scan_portability,
)


def base_record(**overrides):
    """一筆通過所有規則的 active 記錄。各測試只覆寫要弄壞的欄位。"""
    rec = {
        "schema_version": 1,
        "id": "example.com/thing",
        "status": "active",
        "access_basis": "owner",
        "match": {
            "url_patterns": [r"^https://example\.com/rec/"],
            "examples": ["https://example.com/rec/abc123"],
        },
        "auth": {"tier": "http", "http_viable": True},
        "artifacts": [{"id": "video", "kind": "video", "optional": False}],
        "validity": {"must_produce": "ISO Media", "min_bytes": 1000},
        "snapshot": {
            "first_recorded_at": "2026-08-04",
            "last_verified_at": "2026-08-04",
            "verified_by": "manual",
        },
    }
    rec.update(overrides)
    return rec


def errs(rec):
    return lint_record(rec, "sites/example.com/thing/record.yaml")


# ---------------------------------------------------------------- 基準

def test_valid_record_has_no_errors():
    assert errs(base_record()) == []


def test_valid_record_passes_schema():
    assert schema_errors(base_record()) == []


# ---------------------------------------------- access_basis 必填（spec §5）

def test_missing_access_basis_is_error():
    # 不擋會怎樣：收錄標準（§5）就只能靠感覺審，PR 上無法問「憑什麼你有權存取」。
    rec = base_record()
    del rec["access_basis"]
    assert any("access_basis" in e for e in errs(rec))


# ------------------------------------- status 非 active 需 access.checked（§4.2）

def test_not_available_without_checked_is_error():
    # 不擋會怎樣：後人分不出「查過，站方不開放」與「還沒查」，於是重查一次不存在的東西。
    rec = {
        "schema_version": 1,
        "id": "example.com/drm",
        "status": "not_available",
        "access_basis": "subscriber",
        "match": {
            "url_patterns": [r"^https://example\.com/drm/"],
            "examples": ["https://example.com/drm/x"],
        },
        "access": {"status": "not_available", "note": "Widevine"},
    }
    assert any("access.checked" in e for e in errs(rec))


def test_not_available_with_checked_is_ok():
    rec = {
        "schema_version": 1,
        "id": "example.com/drm",
        "status": "not_available",
        "access_basis": "subscriber",
        "match": {
            "url_patterns": [r"^https://example\.com/drm/"],
            "examples": ["https://example.com/drm/x"],
        },
        "access": {
            "status": "not_available",
            "checked": "2026-08-04",
            "note": "Widevine DRM，依收錄標準不收繞過方式。",
        },
    }
    assert errs(rec) == []


def test_not_available_does_not_require_recipe_fields():
    # not_available 沒有配方，強制 auth/validity/artifacts 只會逼人填假資料。
    rec = {
        "schema_version": 1,
        "id": "example.com/drm",
        "status": "not_available",
        "access_basis": "public",
        "match": {
            "url_patterns": [r"^https://example\.com/drm/"],
            "examples": ["https://example.com/drm/x"],
        },
        "access": {"status": "not_available", "checked": "2026-08-04"},
    }
    assert schema_errors(rec) == []


# ------------------------------------------- superseded 需 superseded_by（§4.1.1）

def test_superseded_without_target_is_error():
    # 不擋會怎樣：download-from 知道「這筆作廢了」卻不知道該轉向誰，等於死路。
    rec = base_record(status="superseded")
    rec["access"] = {"status": "not_applicable", "checked": "2026-08-04"}
    assert any("superseded_by" in e for e in errs(rec))


# ------------------------------------------ validity 兩欄位皆必填（§4.1.2）

def test_validity_needs_min_bytes_too():
    # 不擋會怎樣：型別對但截斷的半截檔案會過關——4 KB 的 MP4 表頭仍被 file 認成 ISO Media。
    rec = base_record(validity={"must_produce": "ISO Media"})
    assert any("min_bytes" in e for e in errs(rec))


def test_validity_needs_must_produce_too():
    # 不擋會怎樣：擋不住「夠大的錯誤頁」。實測 404 頁可達 28 KB，比真實頁面還大。
    rec = base_record(validity={"min_bytes": 1000})
    assert any("must_produce" in e for e in errs(rec))


# --------------------------------------------------- url_patterns（§8, §9）

def test_invalid_regex_is_error():
    # 不擋會怎樣：download-from 掃 corpus 時整個炸掉，而且錯誤指向掃描器不是壞掉的那筆記錄。
    rec = base_record()
    rec["match"]["url_patterns"] = ["^https://example.com/(unclosed"]
    assert any("正則" in e or "regex" in e.lower() for e in errs(rec))


def test_examples_required():
    # 不擋會怎樣：沒有正例就無法測 pattern 是否真的能命中，§9 的比對測試失去依據。
    rec = base_record()
    rec["match"]["examples"] = []
    assert errs(rec) != []


def test_example_not_matching_own_pattern_is_error():
    # 不擋會怎樣：pattern 寫錯（例如漏跳脫、寫太窄）不會被發現，直到真的有人貼網址才失敗。
    rec = base_record()
    rec["match"]["examples"] = ["https://other.example.org/nope"]
    assert any("examples" in e for e in errs(rec))


# ------------------------------------------------ 跨記錄碰撞（§8「命中多筆」）

def test_two_records_matching_same_url_collide():
    # 不擋會怎樣：download-from 命中兩筆時只能任選一筆，行為不可預測且會安靜地用錯配方。
    a = base_record(id="a.com/x")
    a["match"] = {
        "url_patterns": [r"^https://shared\.example\.com/"],
        "examples": ["https://shared.example.com/1"],
    }
    b = base_record(id="b.com/y")
    b["match"] = {
        "url_patterns": [r"^https://shared\.example\.com/\d+"],
        "examples": ["https://shared.example.com/2"],
    }
    collisions = check_collisions([(a, "a.yaml"), (b, "b.yaml")])
    assert collisions != []


def test_disjoint_records_do_not_collide():
    a = base_record(id="a.com/x")
    b = base_record(id="b.com/y")
    b["match"] = {
        "url_patterns": [r"^https://other\.example\.org/"],
        "examples": ["https://other.example.org/1"],
    }
    assert check_collisions([(a, "a.yaml"), (b, "b.yaml")]) == []


def test_collision_check_uses_examples_not_pattern_algebra():
    """碰撞偵測靠「別人的 examples 是否被我的 pattern 命中」，不做正則交集運算。

    正則交集是不可判定的難題；用實際樣本檢查是可行且夠用的近似。這個測試把該取捨
    釘住——若日後有人改成 pattern 代數，這個測試會提醒他為什麼當初不那樣做。
    """
    a = base_record(id="a.com/x")
    a["match"] = {
        "url_patterns": [r"^https://example\.com/"],
        "examples": ["https://example.com/1"],
    }
    b = base_record(id="b.com/y")
    b["match"] = {
        # 理論上與 a 有交集，但沒有任何 example 落在交集內 → 偵測不到，這是已知且接受的限制。
        "url_patterns": [r"^https://example\.com/deep/"],
        "examples": ["https://example.com/deep/1"],
    }
    # b 的 example 會被 a 的 pattern 命中 → 應該偵測得到
    assert check_collisions([(a, "a.yaml"), (b, "b.yaml")]) != []


# ------------------------------------------------------------ schema 層

def test_unknown_field_rejected():
    # additionalProperties: false。不擋會怎樣：拼錯的欄位名安靜地被忽略，記錄看起來有填其實沒有。
    rec = base_record(acess_basis="owner")  # 故意拼錯
    assert schema_errors(rec) != []


def test_bad_status_value_rejected():
    assert schema_errors(base_record(status="totally-fine")) != []


def test_bad_auth_tier_rejected():
    rec = base_record(auth={"tier": "magic", "http_viable": False})
    assert schema_errors(rec) != []


# ---------------------------------------------------------------------------
# 可攜性檢查：記錄目錄裡的檔案不得寫死作者本機的路徑。
#
# 這條規則來自一個真實缺陷：語料庫從 ~/.claude/skills/ 搬過來時，檔案內容搬了、
# 指令裡的路徑沒改，10 處仍指回原目錄。schema 與 lint_record 只看 record.yaml，
# 完全看不見旁邊的 SKILL.md —— CI 全綠，配方卻在作者本機以外一律失效。
# 而且失效得很安靜：`No such file or directory` 看起來像使用者的環境問題。
#
# 對公開語料庫還有第二層意義：/Users/<name> 會把貢獻者的帳號名帶進 PR。
# ---------------------------------------------------------------------------


def test_hardcoded_home_path_rejected():
    """不擋會怎樣：配方只在作者本機能跑，別人 clone 下來全斷。"""
    text = 'bash "/Users/alice/Developer/corpus/scripts/dl.sh"'
    errs = portability_errors(text, "sites/x.com/y/SKILL.md")
    assert errs, "寫死 /Users/<name> 的路徑必須被擋下"
    assert "/Users/alice" in errs[0]


def test_hardcoded_linux_home_rejected():
    """不擋會怎樣：同上，只是換成 Linux 貢獻者。"""
    assert portability_errors("cd /home/bob/corpus", "p")


def test_placeholder_home_path_allowed():
    """<...> 顯然是佔位符不是真路徑，擋它只會逼作者改寫成更差的說明。"""
    assert not portability_errors("cd /Users/<you>/Downloads", "p")


def test_reference_to_claude_skills_tree_rejected():
    """不擋會怎樣：正是搬遷時留下的那 10 處 —— 指回一個即將被刪的目錄。"""
    errs = portability_errors('"~/.claude/skills/mwtm-download/scripts/dl.sh"', "p")
    assert errs
    assert ".claude/skills" in errs[0]


def test_rec_convention_allowed():
    """$REC 是本語料庫的約定寫法，必須通過，否則規則本身沒有出路。"""
    assert not portability_errors('"$REC/scripts/download_part.sh"', "p")


def test_error_message_names_the_file_and_line():
    """錯誤訊息要能直接跳到現場。只說「有硬編路徑」等於要人重新找一次。"""
    text = "line one\nbash /Users/carol/x.sh\n"
    errs = portability_errors(text, "sites/x.com/y/SKILL.md")
    assert "sites/x.com/y/SKILL.md" in errs[0]
    assert ":2" in errs[0], f"應標出行號 2，實際：{errs[0]}"


def test_scan_walks_record_directory(tmp_path):
    """整合：真的會走訪記錄目錄底下的 .md/.sh/.py，而不只是 record.yaml。"""
    rec = tmp_path / "sites" / "x.com" / "y"
    (rec / "scripts").mkdir(parents=True)
    (rec / "record.yaml").write_text("id: x.com/y\n")
    (rec / "SKILL.md").write_text("run /Users/dave/x.sh\n")
    (rec / "scripts" / "dl.sh").write_text("#!/bin/sh\ncd ~/.claude/skills/old\n")
    (rec / "note.bin").write_bytes(b"\x00/Users/eve/x")  # 非文字檔不掃

    errs = scan_portability(tmp_path)
    joined = "\n".join(errs)
    assert "SKILL.md" in joined
    assert "dl.sh" in joined
    assert "note.bin" not in joined


# ---------------------------------------------------------------- 命令列


def test_main_accepts_relative_subtree(tmp_path, monkeypatch, capsys):
    """不擋會怎樣：用法說明裡的 `validate.py sites/zoom.us` 直接拋 ValueError，
    退出碼又剛好是 1，看起來像配方有錯。CI 只跑不帶引數的版本，不會發現。
    """
    root = tmp_path.resolve()
    for site in ("x.com", "y.com"):
        rec = root / "sites" / site / "thing"
        rec.mkdir(parents=True)
        (rec / "record.yaml").write_text(
            yaml.safe_dump(base_record(auth={"tier": "browser", "http_viable": False})),
            encoding="utf-8",
        )
    monkeypatch.setattr(validate, "ROOT", root)
    monkeypatch.chdir(root)

    assert validate.main(["validate.py", "sites/x.com"]) == 0

    out = capsys.readouterr().out
    assert "1 筆記錄，0 個錯誤" in out                # 只驗指定的子樹
    assert "sites/x.com/thing/record.yaml" in out    # 路徑仍以 repo 根為基準

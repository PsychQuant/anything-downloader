"""網址 → 記錄的比對測試（spec §6.1 Step 1、§8「命中多筆」）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from match import match_url  # noqa: E402


def rec(rid, patterns, examples=None):
    return {
        "id": rid,
        "status": "active",
        "match": {"url_patterns": patterns, "examples": examples or []},
    }


RECORDS = [
    (rec("zoom.us/cloud-recording", [r"^https://[a-z0-9-]+\.zoom\.us/rec/(play|share)/"]),
     "sites/zoom.us/cloud-recording/record.yaml"),
    (rec("youtube.com/subtitles", [r"^https://(www\.)?youtube\.com/watch\?v=", r"^https://youtu\.be/"]),
     "sites/youtube.com/subtitles/record.yaml"),
]


def test_matches_correct_record():
    hits = match_url("https://us06web.zoom.us/rec/play/abc", RECORDS)
    assert [r["id"] for r, _ in hits] == ["zoom.us/cloud-recording"]


def test_second_pattern_of_same_record_also_matches():
    # 一筆記錄可有多條 pattern（youtu.be 短網址）。漏掉會讓短網址永遠走探測階梯。
    hits = match_url("https://youtu.be/abc123", RECORDS)
    assert [r["id"] for r, _ in hits] == ["youtube.com/subtitles"]


def test_unknown_url_matches_nothing():
    assert match_url("https://example.org/video/1", RECORDS) == []


def test_returns_all_hits_not_just_first():
    """命中多筆時必須全數回傳，讓呼叫端能報錯。

    只回第一筆會讓「pattern 寫太寬」這個 bug 變成安靜地用錯配方 —— 那是最難查的
    失效，因為下載會「成功」只是用了錯的方法。
    """
    overlapping = RECORDS + [
        (rec("zoom.us/everything", [r"^https://.*\.zoom\.us/"]), "sites/zoom.us/everything/record.yaml")
    ]
    hits = match_url("https://us06web.zoom.us/rec/play/abc", overlapping)
    assert len(hits) == 2


def test_non_active_records_still_match():
    """not_available 的記錄一樣要被比對到 —— 那正是它存在的意義。

    若跳過非 active 記錄，download-from 就會對已知拿不到的站台重跑一次完整探測，
    等於那筆調查白做。
    """
    records = [(
        {"id": "example.com/drm", "status": "not_available",
         "match": {"url_patterns": [r"^https://example\.com/"], "examples": []}},
        "sites/example.com/drm/record.yaml",
    )]
    hits = match_url("https://example.com/x", records)
    assert len(hits) == 1
    assert hits[0][0]["status"] == "not_available"


def test_bad_regex_does_not_crash_matching():
    """壞正則不能讓整個比對炸掉。

    一筆壞記錄（可能來自外部 PR）不該讓所有其他站台都不能用。壞正則由 validate.py
    回報，比對時跳過即可。
    """
    records = RECORDS + [
        (rec("broken.com/x", ["^https://broken.com/(unclosed"]), "sites/broken.com/x/record.yaml")
    ]
    hits = match_url("https://us06web.zoom.us/rec/play/abc", records)
    assert [r["id"] for r, _ in hits] == ["zoom.us/cloud-recording"]

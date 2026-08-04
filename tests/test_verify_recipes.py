"""配方新鮮度盤點測試（spec §6 verify-recipes）。"""
import sys
import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from verify_recipes import add_duration, classify  # noqa: E402

TODAY = datetime.date(2026, 8, 4)


def active(last_verified, check_every="P6M"):
    return {
        "id": "x.com/y",
        "status": "active",
        "snapshot": {"last_verified_at": last_verified, "verified_by": "manual",
                     "first_recorded_at": last_verified},
        "refresh": {"check_every": check_every},
    }


# ------------------------------------------------- ISO 8601 duration

@pytest.mark.parametrize("start,dur,expected", [
    ("2026-01-31", "P1M", datetime.date(2026, 2, 28)),   # 月底進位不可溢出到 3 月
    ("2026-08-04", "P6M", datetime.date(2027, 2, 4)),
    ("2026-08-04", "P1Y", datetime.date(2027, 8, 4)),
    ("2026-08-04", "P30D", datetime.date(2026, 9, 3)),
    ("2026-12-04", "P2M", datetime.date(2027, 2, 4)),    # 跨年
])
def test_add_duration(start, dur, expected):
    assert add_duration(datetime.date.fromisoformat(start), dur) == expected


def test_month_end_clamps_rather_than_overflowing():
    """1/31 + 1 月 = 2/28，不是 3/3。

    天真的「加 30 天」實作會讓到期日隨月份漂移，累積後點名時機整個歪掉。
    """
    assert add_duration(datetime.date(2026, 1, 31), "P1M").month == 2


# ------------------------------------------------------------ 分類

def test_recent_verification_is_fresh():
    assert classify(active("2026-07-01"), TODAY)[0] == "FRESH"


def test_old_verification_is_stale():
    assert classify(active("2025-01-01"), TODAY)[0] == "STALE"


def test_exactly_at_boundary_is_still_fresh():
    # 邊界日當天不算過期 —— 差一天就報過期會造成無謂的維護噪音。
    assert classify(active("2026-02-04"), TODAY)[0] == "FRESH"


def test_broken_reported_as_broken_not_stale():
    """broken 與 stale 不可混報：前者是已知失效待修，後者只是沒人最近確認過。"""
    rec = {"id": "x.com/y", "status": "broken",
           "access": {"status": "not_available", "checked": "2026-01-01"}}
    assert classify(rec, TODAY)[0] == "BROKEN"


def test_not_available_reported_as_unavailable():
    """not_available 是已完成的調查結果，不是待辦 —— 不可歸進 STALE 讓人去重試。"""
    rec = {"id": "x.com/y", "status": "not_available",
           "access": {"status": "not_available", "checked": "2020-01-01"}}
    status, _ = classify(rec, TODAY)
    assert status == "UNAVAILABLE"


def test_unavailable_ignores_age():
    # 即使 checked 是六年前，站方不開放就是不開放，不該因為「舊」而被催去重試。
    old = {"id": "x.com/y", "status": "not_available",
           "access": {"status": "not_available", "checked": "2020-01-01"}}
    assert classify(old, TODAY)[0] == "UNAVAILABLE"


def test_missing_refresh_defaults_to_six_months():
    # refresh 是選配欄位。沒填時不能當成「永不過期」，否則漏填就等於關掉點名。
    rec = active("2025-01-01")
    del rec["refresh"]
    assert classify(rec, TODAY)[0] == "STALE"

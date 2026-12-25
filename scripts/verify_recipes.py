#!/usr/bin/env python3
"""盤點下載配方的新鮮度。點名，不重跑下載。

用法:
    python3 scripts/verify_recipes.py            # 全部
    python3 scripts/verify_recipes.py --stale    # 只列需要注意的

退出碼永遠 0 —— 這是報告不是守門員。「哪筆該重驗」需要人判斷（冷門配方可能完全
正常，只是沒人用）。

設計約束:
  * 不自動重跑下載。驗證一筆配方的唯一方法是真的下載一次；對整個語料庫跑自動驗證
    等於每次把所有站台的大檔重抓一遍，既不合理也會讓站方看到莫名流量。
  * BROKEN 與 UNAVAILABLE 不可歸進 STALE。前者是已知失效待修，後者是已完成的調查
    結果 —— 把 not_available 當待辦去重試，既浪費也對站方無禮。
  * 月份加法要夾住月底（1/31 + 1M = 2/28）。天真的「加 30 天」會讓到期日隨月份漂移。
"""
import re
import sys
import calendar
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate import ROOT, load_records  # noqa: E402

DEFAULT_CHECK_EVERY = "P6M"   # refresh 沒填時的預設。漏填不等於永不過期。

_DUR = re.compile(r"^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?$")


def add_duration(start, duration):
    """ISO 8601 duration 加法（只支援 Y/M/D，這個語料庫用不到更細）。"""
    m = _DUR.match(duration or "")
    if not m:
        raise ValueError(f"無法解析的 duration: {duration!r}")
    years, months, days = (int(g) if g else 0 for g in m.groups())

    total = start.month - 1 + months + years * 12
    year = start.year + total // 12
    month = total % 12 + 1
    # 夾住月底：1/31 + 1M 應為 2/28，不是溢出到 3/3。
    day = min(start.day, calendar.monthrange(year, month)[1])
    return datetime.date(year, month, day) + datetime.timedelta(days=days)


def classify(record, today=None):
    """回傳 (狀態, 說明)。狀態為 FRESH / STALE / BROKEN / UNAVAILABLE。"""
    today = today or datetime.date.today()
    status = record.get("status")

    if status == "not_available":
        acc = record.get("access") or {}
        return "UNAVAILABLE", f"{acc.get('checked', '?')} 查過，站方不開放 — 不要重試"
    if status == "broken":
        acc = record.get("access") or {}
        return "BROKEN", f"{acc.get('checked', '?')} 標記失效 — 跑 add-download-recipe 重新探測"
    if status == "superseded":
        return "UNAVAILABLE", f"已由 {record.get('superseded_by', '?')} 取代"

    snap = record.get("snapshot") or {}
    last = snap.get("last_verified_at")
    if not last:
        return "STALE", "沒有 last_verified_at"

    check_every = (record.get("refresh") or {}).get("check_every") or DEFAULT_CHECK_EVERY
    due = add_duration(datetime.date.fromisoformat(str(last)), check_every)
    if today <= due:                       # 邊界當天仍算新鮮，避免差一天的噪音
        return "FRESH", f"{last} 驗過，{due} 到期"
    overdue = (today - due).days
    return "STALE", f"{last} 驗過，已逾期 {overdue} 天（{check_every}）"


def main(argv):
    only_stale = "--stale" in argv
    # 安裝版與 checkout 各有一份語料庫，不印出來就看不出這份報告講的是哪一份。
    print(f"語料庫：{ROOT / 'sites'}\n")
    records = load_records(ROOT / "sites")
    if not records:
        print("語料庫是空的。")
        return 0

    today = datetime.date.today()
    rows = []
    for rec, path in records:
        if "__parse_error__" in rec:
            rows.append(("BROKEN", rec.get("id", path), "YAML 解析失敗"))
            continue
        status, detail = classify(rec, today)
        rows.append((status, rec.get("id", path), detail))

    order = {"BROKEN": 0, "STALE": 1, "UNAVAILABLE": 2, "FRESH": 3}
    rows.sort(key=lambda r: (order.get(r[0], 9), r[1]))

    for status, rid, detail in rows:
        if only_stale and status == "FRESH":
            continue
        print(f"{status:<12} {rid:<36} {detail}")

    counts = {}
    for status, _, _ in rows:
        counts[status] = counts.get(status, 0) + 1
    summary = "、".join(f"{k} {v}" for k, v in sorted(counts.items()))
    print(f"\n共 {len(rows)} 筆：{summary}")

    if counts.get("STALE"):
        print("\nSTALE 不等於壞掉 —— 只代表沒人最近確認過。不要因此重寫配方；"
              "下次用到那一站時留意驗證結果即可。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

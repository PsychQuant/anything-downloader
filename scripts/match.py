#!/usr/bin/env python3
"""把一個網址對應到語料庫裡的下載配方。

用法:
    python3 scripts/match.py "https://us06web.zoom.us/rec/play/..."

退出碼 0 = 命中一筆；1 = 未命中；2 = 命中多筆（語料庫有 bug）。

設計約束:
  * 命中多筆必須全數回傳，不可只取第一筆。只回第一筆會讓「url_patterns 寫太寬」
    這個 bug 變成安靜地用錯配方 —— 下載會「成功」只是用了錯的方法，最難查。
  * 非 active 的記錄一樣要比對到。not_available 被命中正是它存在的意義：讓
    download-from 立刻回報拿不到，而不是重跑一次完整探測。
  * 壞正則跳過而非拋錯。一筆壞記錄（可能來自外部 PR）不該讓其他站台全部不能用；
    壞正則由 validate.py 負責回報。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate import ROOT, load_records  # noqa: E402


def match_url(url, records):
    """回傳所有 url_patterns 命中該網址的記錄。

    records: [(record, path), ...]
    return:  [(record, path), ...]  —— 可能 0、1 或多筆
    """
    hits = []
    for rec, path in records:
        patterns = (rec.get("match") or {}).get("url_patterns") or []
        for pat in patterns:
            try:
                if re.search(pat, url):
                    hits.append((rec, path))
                    break          # 同一筆記錄只算一次
            except re.error:
                continue           # 壞正則由 validate.py 回報
    return hits


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    url = argv[1]
    hits = match_url(url, load_records(ROOT / "sites"))

    if not hits:
        print(f"未命中 — {url}")
        print("走探測階梯（見 download-from 的 Step 2），成功後用 add-download-recipe 收錄。")
        return 1

    if len(hits) > 1:
        print(f"命中 {len(hits)} 筆 — 這是語料庫的 bug，url_patterns 寫太寬：")
        for rec, path in hits:
            print(f"  {rec.get('id')}  ({path})")
        print("不要任選一筆。請縮窄 pattern 後重跑 validate.py。")
        return 2

    rec, path = hits[0]
    # 絕對路徑：呼叫端通常不在語料庫目錄裡，印相對路徑會讓它照著讀卻找不到檔案。
    skill = (ROOT / path).parent / "SKILL.md"
    print(f"命中  {rec.get('id')}")
    print(f"  status       {rec.get('status')}")
    print(f"  auth.tier    {(rec.get('auth') or {}).get('tier', '—')}")
    print(f"  last_verified {(rec.get('snapshot') or {}).get('last_verified_at', '—')}")
    print(f"  步驟         {skill}")
    if rec.get("status") == "not_available":
        acc = rec.get("access") or {}
        print(f"\n  這站拿不到（{acc.get('checked')} 查過）：{acc.get('note', '')}")
        print("  不要跑探測階梯 —— 已經查過了。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

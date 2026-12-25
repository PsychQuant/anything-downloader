#!/usr/bin/env python3
"""驗證 sites/ 底下的下載配方記錄：schema + lint + 跨記錄碰撞。

用法:
    python3 scripts/validate.py                 # 驗證全部
    python3 scripts/validate.py sites/zoom.us   # 只驗某個子樹

退出碼 0 = 全過；1 = 有錯。

設計約束（見 docs/superpowers/specs/2026-08-04-...-design.md）:
  * validity 的 must_produce 與 min_bytes 兩者皆必填。各自擋不同的失效：
    只有長度擋不住「夠大的錯誤頁」，只有型別擋不住「截斷的半截檔案」。
  * 碰撞偵測靠「別人的 examples 是否被我的 pattern 命中」，不做正則交集運算。
    正則交集不可判定；用實際樣本是可行且夠用的近似。已知限制：兩筆 pattern
    有交集但沒有 example 落在交集內時偵測不到。
  * 拿不到的站台也要入庫（status: not_available + access.checked），否則後人
    分不出「查過，站方不開放」與「還沒查」，於是重查一次不存在的東西。
"""
import re
import sys
import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schema" / "recipe.schema.json"

_validator = None


def _get_validator():
    global _validator
    if _validator is None:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        _validator = Draft202012Validator(schema)
    return _validator


def schema_errors(record):
    """回傳 schema 違規清單（字串）。空 list = 通過。"""
    out = []
    for err in sorted(_get_validator().iter_errors(record), key=lambda e: list(e.absolute_path)):
        loc = ".".join(str(p) for p in err.absolute_path)
        out.append(f"{loc}: {err.message}" if loc else err.message)
    return out


def lint_record(record, path):
    """Schema 違規 + 語意 lint。每條規則都對應一個真實會發生的錯誤。"""
    errors = [f"{path}: {e}" for e in schema_errors(record)]

    status = record.get("status")
    access = record.get("access") or {}

    # 「查過，拿不到」必須帶日期，否則跟「還沒查」無法區分。
    if status and status != "active" and not access.get("checked"):
        errors.append(f"{path}: status={status} 時 access.checked 必填（否則無法與「還沒查」區分）")

    # 只知道作廢卻不知道轉向誰，等於死路。
    if status == "superseded" and not record.get("superseded_by"):
        errors.append(f"{path}: status=superseded 時 superseded_by 必填")

    match = record.get("match") or {}
    patterns = match.get("url_patterns") or []
    examples = match.get("examples") or []

    compiled = []
    for pat in patterns:
        try:
            compiled.append(re.compile(pat))
        except re.error as exc:
            errors.append(f"{path}: url_patterns 不是合法正則 {pat!r} — {exc}")

    # Pattern 寫錯（漏跳脫、寫太窄）若不在此攔下，要等真的有人貼網址才會發現。
    if compiled and examples:
        for ex in examples:
            if not any(c.search(ex) for c in compiled):
                errors.append(f"{path}: match.examples 的 {ex!r} 不被自己的 url_patterns 命中")

    return errors


def check_collisions(records):
    """偵測兩筆記錄搶同一個網址。

    records: [(record, path), ...]

    命中多筆時 download-from 只能任選一筆，行為不可預測且會安靜地用錯配方，
    所以視為錯誤而非警告。
    """
    collisions = []
    for i, (rec_a, path_a) in enumerate(records):
        for rec_b, path_b in records[i + 1:]:
            for (owner, owner_path), (other, other_path) in (
                ((rec_a, path_a), (rec_b, path_b)),
                ((rec_b, path_b), (rec_a, path_a)),
            ):
                pats = (owner.get("match") or {}).get("url_patterns") or []
                exs = (other.get("match") or {}).get("examples") or []
                for pat in pats:
                    try:
                        rx = re.compile(pat)
                    except re.error:
                        continue  # 壞正則由 lint_record 回報，這裡不重複
                    for ex in exs:
                        if rx.search(ex):
                            collisions.append(
                                f"{owner_path} 的 pattern {pat!r} 命中 {other_path} 的範例 {ex!r}"
                                " — 兩筆記錄搶同一個網址"
                            )
    return collisions


def load_records(root):
    """讀取 root 底下所有 record.yaml，回傳 [(record, 相對路徑), ...]。"""
    out = []
    for p in sorted(Path(root).rglob("record.yaml")):
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            out.append(({"__parse_error__": str(exc)}, str(p.relative_to(ROOT))))
            continue
        out.append((data, str(p.relative_to(ROOT))))
    return out


# 記錄目錄裡可能寫指令的檔案。副檔名白名單而非黑名單：漏掃一種格式只是少擋一次，
# 誤把二進位檔當文字讀則會噴一堆假警報。
_TEXT_SUFFIXES = {".md", ".sh", ".py", ".yaml", ".yml", ".txt", ".json"}

# /Users/<name> 或 /home/<name>。`(?!<)` 放行 `/Users/<you>/Downloads` 這種佔位符——
# 那顯然不是真路徑，擋它只會逼作者把說明改得更難讀。
_HOME_PATH_RE = re.compile(r"(?:/Users/|/home/)(?!<)[A-Za-z0-9._-]+")

# 語料庫刻意不是 registered-skill tree。指回 ~/.claude/skills/ 的路徑在別人機器上
# 一定是空的，而且錯得很安靜。
_SKILL_TREE_RE = re.compile(r"~?/?\.claude/skills/")


def portability_errors(text: str, path: str) -> list[str]:
    """找出寫死作者本機路徑的行。

    只有 record.yaml 走 schema 與 lint_record，旁邊的 SKILL.md 與 scripts 沒人看——
    語料庫從 ~/.claude/skills/ 搬過來時，就是這樣留下 10 處指回舊目錄的路徑而 CI 全綠。

    對公開語料庫還有第二層意義：/Users/<name> 會把貢獻者的帳號名一起帶進 PR。
    """
    errors: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in _HOME_PATH_RE.finditer(line):
            errors.append(
                f"{path}:{lineno}: 寫死本機路徑 {m.group(0)}——"
                f"改用相對路徑或本記錄的 $REC 變數"
            )
        if _SKILL_TREE_RE.search(line):
            errors.append(
                f"{path}:{lineno}: 指向 .claude/skills/——"
                f"語料庫不是 registered-skill tree，改用 $REC"
            )
    return errors


def scan_portability(root: Path) -> list[str]:
    """走訪 root 底下所有文字檔做可攜性檢查。"""
    errors: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix not in _TEXT_SUFFIXES:
            continue
        if any(part.startswith(".") for part in p.relative_to(root).parts):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # 讀不動就不是我們該檢查的東西
        errors.extend(portability_errors(text, str(p.relative_to(root))))
    return errors


def main(argv):
    target = Path(argv[1]) if len(argv) > 1 else ROOT / "sites"
    if not target.exists():
        print(f"找不到 {target}", file=sys.stderr)
        return 1

    # load_records 以 ROOT（絕對路徑）為基準算相對路徑，命令列給的相對路徑要先轉成絕對。
    records = load_records(target.resolve())
    if not records:
        print(f"{target} 底下沒有 record.yaml")
        return 0

    errors = []
    needs_agent = []
    for rec, path in records:
        if "__parse_error__" in rec:
            errors.append(f"{path}: YAML 解析失敗 — {rec['__parse_error__']}")
            continue
        errors.extend(lint_record(rec, path))
        if (rec.get("auth") or {}).get("tier") == "browser":
            needs_agent.append(path)

    errors.extend(check_collisions([(r, p) for r, p in records if "__parse_error__" not in r]))
    errors.extend(scan_portability(target))

    for e in errors:
        print(f"ERROR  {e}")

    # 靜默略過等於謊報。browser tier 無法自動驗，明講而非假裝通過。
    for p in needs_agent:
        print(f"NEEDS_AGENT  {p}  （auth.tier=browser，需真實瀏覽器，CI 無法自動驗證配方）")

    print(f"\n{len(records)} 筆記錄，{len(errors)} 個錯誤，{len(needs_agent)} 筆需人工驗證。")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

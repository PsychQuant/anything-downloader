"""goldcast-dl.sh 的行為測試（#2）。

用假的 yt-dlp 與 curl 實際執行腳本，不碰網路。macOS 內建的 bash 是 3.2，CI 的 ubuntu
是 5.x，所以 PATH 上的 bash 與 /bin/bash 若是不同的執行檔，兩個都會跑。
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "sites/goldcast.io/on-demand/scripts/goldcast-dl.sh"
PAGE = "https://acme.ondemand.goldcast.io/on-demand/00000000-0000-0000-0000-000000000000"
PAYLOAD = bytes(range(256)) * 41 + b"tail"  # 長度不是分段數的倍數，最後一段會比較短

BASHES = sorted({os.path.realpath(p) for p in (shutil.which("bash"), "/bin/bash")
                 if p and os.path.exists(p)})

FAKE_YTDLP = """\
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if "--print" in sys.argv:
    print("Demo")
    print(os.environ["FAKE_MEDIA_URL"])
"""

FAKE_CURL = """\
import os, sys
payload = open(os.environ["FAKE_PAYLOAD"], "rb").read()
args = sys.argv[1:]
if "-I" in args:
    print("HTTP/2 200")
    print(f"content-length: {len(payload)}")
    if os.environ["FAKE_RANGE"] == "yes":
        print("accept-ranges: bytes")
else:
    start, end = map(int, args[args.index("-r") + 1].split("-"))
    with open(args[args.index("-o") + 1], "wb") as out:
        out.write(payload[start:end + 1])
"""


@pytest.fixture(params=BASHES)
def run(request, tmp_path):
    """執行腳本，回傳 (行程結果, 每次呼叫 yt-dlp 的參數, 工作目錄)。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("yt-dlp", FAKE_YTDLP), ("curl", FAKE_CURL)):
        tool = bin_dir / name
        tool.write_text(f"#!{sys.executable}\n{body}")
        tool.chmod(0o755)
    payload = tmp_path / "payload"
    payload.write_bytes(PAYLOAD)
    log = tmp_path / "yt-dlp.log"
    cwd = tmp_path / "out"
    cwd.mkdir()

    def _run(media_url, cookies=None, accept_ranges="yes"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GOLDCAST_DL_")}
        env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", FAKE_LOG=str(log),
                   FAKE_PAYLOAD=str(payload), FAKE_MEDIA_URL=media_url,
                   FAKE_RANGE=accept_ranges)
        if cookies is not None:
            env["GOLDCAST_DL_COOKIES"] = cookies
        proc = subprocess.run([request.param, str(SCRIPT), PAGE, "video"], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=60)
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return proc, calls, cwd

    return _run


# 有無 cookies 各跑一次。值含空白是真實用法（chrome:Profile 1），不可被拆成兩個參數。
COOKIES = pytest.mark.parametrize("cookies,cookie_args", [
    (None, []),
    ("chrome:Profile 1", ["--cookies-from-browser", "chrome:Profile 1"]),
], ids=["no-cookies", "cookies"])


def resolve_call(cookie_args):
    return ["--no-warnings", *cookie_args, "--print", "title", "--print", "urls", PAGE]


@COOKIES
def test_range_download(run, cookies, cookie_args):
    proc, calls, cwd = run("https://cdn.example/v.mp4", cookies)
    assert proc.returncode == 0, proc.stderr
    assert calls == [resolve_call(cookie_args)]
    assert (cwd / "video.mp4").read_bytes() == PAYLOAD


@COOKIES
def test_adaptive_stream(run, cookies, cookie_args):
    proc, calls, _ = run("https://cdn.example/v.m3u8", cookies)
    assert proc.returncode == 0, proc.stderr
    assert calls == [
        resolve_call(cookie_args),
        ["--no-warnings", *cookie_args, "-N", "8", "-o", "video.%(ext)s", PAGE],
    ]


@COOKIES
def test_no_range_support_falls_back(run, cookies, cookie_args):
    proc, calls, _ = run("https://cdn.example/v.mp4", cookies, accept_ranges="no")
    assert proc.returncode == 0, proc.stderr
    assert calls == [
        resolve_call(cookie_args),
        ["--no-warnings", *cookie_args, "-o", "video.%(ext)s", PAGE],
    ]


SHELL_SCRIPTS = sorted([*ROOT.glob("lib/**/*.sh"), *ROOT.glob("sites/**/*.sh")])


@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_possibly_empty_arrays_are_expanded_guarded(path):
    """以 NAME=() 初始化的陣列，展開時要寫成 ${NAME[@]+"${NAME[@]}"}。

    bash 4.4 之前，set -u 底下展開空陣列會中止整支腳本。CI 只有 bash 5，上面的行為
    測試在那裡看不出差別，所以這條規則要用靜態檢查守住。
    """
    text = path.read_text()
    unguarded = []
    for name in re.findall(r"^\s*(?:local\s+|declare\s+-a\s+)?(\w+)=\(\)", text, re.M):
        guarded = f'${{{name}[@]+"${{{name}[@]}}"}}'
        unguarded += re.findall(rf"\$\{{{name}\[[@*]\]\}}", text.replace(guarded, ""))
    assert unguarded == []

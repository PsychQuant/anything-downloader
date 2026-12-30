"""安裝出來的 plugin 必須自己帶齊 skill 會用到的東西（#5）。

從 GitHub 安裝時，Claude Code 只複製 marketplace.json 的 source 指的那個目錄。語料庫與
腳本在 repo 根目錄，skill 一旦往 plugin 目錄外面找，checkout 裡照樣全綠，裝出來卻什麼
都查不到 —— 0.2.0 就是這樣發出去的。

所以這裡的檢查都跑兩遍：一遍對「照安裝程式的規則複製出來的副本」，一遍對 checkout 原地
載入（本機路徑的 marketplace、--plugin-dir），兩種都要能用。
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
MARKETPLACE = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
PLUGIN = REPO / MARKETPLACE["plugins"][0]["source"]

CORPUS_DIRS = ("scripts", "lib", "schema", "sites")
SKILLS = sorted(p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md"))

# `}` 後面可以先關引號："${CLAUDE_PLUGIN_ROOT}"/scripts/... 也是合法寫法。
_ROOT_REF = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}[\"']?/([^\s\"'`)）]+)")
_UNQUOTED_ROOT = re.compile(r"(?<!\")\$\{CLAUDE_PLUGIN_ROOT\}\S*")
_FENCED_BASH = re.compile(r"^```bash\n(.*?)^```", re.S | re.M)
# 前面不是路徑的一部分，也就是相對於「目前目錄」的寫法。
_CWD_RELATIVE = re.compile(rf"(?<![\w/.$}}-])(?:\./)?(?:{'|'.join(CORPUS_DIRS)})/\S+")


@pytest.fixture(params=["installed", "in-place"])
def plugin_root(request, tmp_path):
    """plugin 載入後的根目錄。

    installed: 只複製 plugin 目錄；指到同一個 repo 其他位置的 symlink 換成實際內容。
               指到 repo 外面的 symlink 安裝程式會略過，見 test_symlinks_stay_inside_repo。
    in-place:  直接用 checkout 裡的目錄。
    """
    if request.param == "in-place":
        return PLUGIN
    dest = tmp_path / "cache" / "anything-downloader"
    shutil.copytree(PLUGIN, dest, symlinks=False, ignore=shutil.ignore_patterns("__pycache__"))
    return dest


def run(script, *args, cwd):
    # -B：in-place 那一輪跑的是 checkout 裡的腳本，不要留下 __pycache__。
    return subprocess.run([sys.executable, "-B", str(script), *args],
                          cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def corpus_files(root):
    return {str(p.relative_to(root)) for p in (root / "sites").rglob("*")
            if p.is_file() and "__pycache__" not in p.parts}


def test_symlinks_stay_inside_repo():
    # 不擋會怎樣：指到 repo 外的 symlink 在作者本機一切正常，安裝時被安靜地略過。
    # rglob 不會走進 symlink 指到的目錄，所以四個資料夾的本體要另外掃。
    links = [p for root in (PLUGIN, *(REPO / d for d in CORPUS_DIRS))
             for p in root.rglob("*") if p.is_symlink()]
    assert links
    for p in links:
        assert REPO in p.resolve(strict=True).parents, f"{p} 指到 repo 外面"


def test_whole_corpus_is_present(plugin_root):
    expected = corpus_files(REPO)
    assert expected, "repo 裡沒有掃到任何記錄，這個測試等於沒跑"
    assert corpus_files(plugin_root) == expected


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_only_names_paths_inside_plugin(plugin_root, skill):
    text = (plugin_root / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "../" not in text, f"{skill} 往上層目錄找檔案，安裝後那裡是空的"
    for ref in _ROOT_REF.findall(text):
        assert ".." not in Path(ref).parts, f"{skill} 指到 plugin 目錄外面：{ref}"
        assert list(plugin_root.glob(ref)), f"{skill} 提到的 {ref} 不在 plugin 裡"


@pytest.mark.parametrize("skill", SKILLS)
def test_plugin_root_is_quoted_in_commands(skill):
    """路徑會以純文字代進指令；目錄名稱有空格時，沒加引號就會被 shell 切成兩段。"""
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    for block in _FENCED_BASH.findall(text):
        assert _UNQUOTED_ROOT.findall(block) == [], f"{skill} 的路徑沒有加雙引號"


@pytest.mark.parametrize("skill", ["download-from", "verify-recipes"])
def test_lookup_commands_do_not_depend_on_cwd(skill):
    """使用者下載東西時不會站在語料庫目錄裡，相對路徑的指令一定找不到檔案。

    add-download-recipe 不在此列：它的步驟本來就在 checkout 裡執行。
    """
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert _ROOT_REF.search(text), f"{skill} 沒有任何指向 plugin 的路徑"
    for block in _FENCED_BASH.findall(text):
        assert _CWD_RELATIVE.findall(block) == [], f"{skill} 的指令相對於目前目錄"


def test_match_finds_every_record_from_unrelated_cwd(plugin_root, tmp_path):
    """查得到還不夠，印出的步驟檔要能直接打開。"""
    records = sorted(REPO.glob("sites/*/*/record.yaml"))
    assert records
    for path in records:
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        r = run(plugin_root / "scripts" / "match.py", rec["match"]["examples"][0], cwd=tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert rec["id"] in r.stdout

        steps = Path(re.search(r"^\s*步驟\s+(.+)$", r.stdout, re.M).group(1))
        assert steps.is_absolute(), f"印出相對路徑，換個目錄就打不開：{steps}"
        assert steps.parent.samefile(plugin_root / path.parent.relative_to(REPO))
        # 拿不到的站台（status: not_available）可以只有 record.yaml。
        assert steps.is_file() or not (path.parent / "SKILL.md").exists()


def test_validate_and_verify_run_from_unrelated_cwd(plugin_root, tmp_path):
    count = len(list(REPO.glob("sites/*/*/record.yaml")))

    r = run(plugin_root / "scripts" / "validate.py", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"{count} 筆記錄，0 個錯誤" in r.stdout

    r = run(plugin_root / "scripts" / "verify_recipes.py", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"共 {count} 筆" in r.stdout
    # 安裝版與 checkout 各有一份語料庫，報告不講是哪一份就會被當成另一份來讀。
    location = Path(re.search(r"^語料庫：(.+)$", r.stdout, re.M).group(1))
    assert location.is_absolute() and location.samefile(plugin_root / "sites")

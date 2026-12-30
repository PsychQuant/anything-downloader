"""plugin manifest 的位置與格式測試。

`claude plugin validate` 只讀 `<plugin>/.claude-plugin/plugin.json`。放在別處時它不報錯，
只是不檢查；安裝程式卻會退回去讀 plugin 根目錄的那份。所以位置錯了的時候，驗證與安裝
都是綠的，直到 manifest 真的壞掉才在使用者的機器上爆開。
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MARKETPLACE = json.loads(
    (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("entry", MARKETPLACE["plugins"], ids=lambda e: e["name"])
def test_plugin_manifest_is_where_validate_reads_it(entry):
    # 不擋會怎樣：manifest 改壞了，`claude plugin validate` 與 CI 照樣通過，安裝時才失敗。
    manifest = ROOT / entry["source"] / ".claude-plugin" / "plugin.json"
    assert manifest.is_file(), f"找不到 {manifest.relative_to(ROOT)}"
    assert json.loads(manifest.read_text(encoding="utf-8"))["name"] == entry["name"]

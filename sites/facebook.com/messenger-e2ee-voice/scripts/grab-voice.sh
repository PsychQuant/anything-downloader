#!/usr/bin/env bash
# 從 Messenger 端對端加密對話取回語音訊息。
#
# 用法:
#   grab-voice.sh <分頁定位子字串> [輸出檔名(不含副檔名)] [輸出目錄]
#
# 分頁定位子字串通常用 thread id（`--url` 需唯一命中；只給 "facebook.com"
# 在同時開著其他 FB 分頁時會因多重命中而失敗）。
#
# 執行前請先讓語音訊息進入可視範圍 —— Messenger 不會為視窗外的訊息解密。
set -euo pipefail

REC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

TAB="${1:-}"
OUT_BASE="${2:-messenger_voice}"
OUT_DIR="${3:-$PWD}"

if [ -z "$TAB" ]; then
    echo "用法: $(basename "$0") <分頁定位子字串> [輸出檔名] [輸出目錄]" >&2
    exit 2
fi

for cmd in safari-browser python3; do
    command -v "$cmd" >/dev/null 2>&1 || { echo "缺少必要工具: $cmd" >&2; exit 3; }
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "→ 於父頁安裝攔截器"
safari-browser js --url "$TAB" --file "$REC/scripts/hook-parent.js"

echo "→ 等待解密後的 Blob（請讓語音訊息在可視範圍內並按下播放；最多等 240 秒）"
FOUND=false
for _ in $(seq 1 120); do
    if [ "$(safari-browser js --url "$TAB" "String(!!window.__adBig)")" = "true" ]; then
        FOUND=true
        break
    fi
    sleep 2
done

if [ "$FOUND" != "true" ]; then
    echo "逾時：沒有攔截到音訊 Blob。" >&2
    echo "  檢查 1：訊息是否已在可視範圍（視窗外不會解密，UI 會停在「載入中……」）" >&2
    echo "  檢查 2：是否真的按下播放" >&2
    echo "  診斷：safari-browser js --url '$TAB' \"JSON.stringify(window.__adLog)\"" >&2
    exit 4
fi

echo "→ 攔截到 $(safari-browser js --url "$TAB" \
    "JSON.stringify({size: window.__adBig.size, type: window.__adBig.type})")"

echo "→ 轉 base64 帶出"
safari-browser js --url "$TAB" "
(() => {
  window.__adB64 = null;
  const fr = new FileReader();
  fr.onload = () => { window.__adB64 = fr.result; };
  fr.readAsDataURL(window.__adBig);
  return 'started';
})()" >/dev/null

READY=false
for _ in $(seq 1 60); do
    if [ "$(safari-browser js --url "$TAB" "String(!!window.__adB64)")" = "true" ]; then
        READY=true
        break
    fi
    sleep 1
done
[ "$READY" = "true" ] || { echo "FileReader 逾時" >&2; exit 5; }

safari-browser js --url "$TAB" --output "$TMP/b64.txt" "window.__adB64"

python3 - "$TMP/b64.txt" "$TMP/out.bin" <<'PY'
import base64, sys

raw = open(sys.argv[1]).read().strip()
payload = raw.split(',', 1)[1] if raw.startswith('data:') else raw
data = base64.b64decode(payload)
open(sys.argv[2], 'wb').write(data)
print(f'  解出 {len(data)} bytes')
PY

# 副檔名依實際內容決定。blob.type 不可信：實測標為 audio/wav，內容其實是 MP3。
case "$(file -b "$TMP/out.bin")" in
    *"layer III"*)  EXT=mp3 ;;
    *"ISO Media"*)  EXT=m4a ;;
    *Ogg*)          EXT=ogg ;;
    *WAVE*)         EXT=wav ;;
    *)              EXT=bin ;;
esac

DEST="$OUT_DIR/$OUT_BASE.$EXT"
mv "$TMP/out.bin" "$DEST"

echo "→ 產出 $DEST"
file "$DEST"
if command -v ffprobe >/dev/null 2>&1; then
    ffprobe -v error -show_entries format=duration,size \
        -of default=noprint_wrappers=1 "$DEST"
fi

echo
echo "→ 完成。請重新載入該分頁以移除攔截器（它會持續累積資料，不該留在活躍 session 上）。"

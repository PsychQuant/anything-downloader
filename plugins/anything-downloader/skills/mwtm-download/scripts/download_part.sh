#!/usr/bin/env bash
# download_part.sh [--lang LANG] [--quality 1080|720|576] [--dest DIR] [--tab URL_SUBSTR]
#
# Grab the currently-playing Mix with the Masters video + subtitles from Safari.
# Defaults: lang=en, quality=1080, dest=references/mix-with-masters/<slug>/,
# tab=mixwiththemasters.
#
# Output files: <dest>/part<N>.mp4 + <dest>/part<N>.srt
#
# Prereqs the user must have set up:
#   - Safari is on a MwtM video page, logged in, and the video is playing
#     (so `document.querySelector("video").src` returns a signed URL).
#   - `safari-browser`, `yt-dlp`, `ffmpeg`, `jq`, `python3` in PATH.
#
# Why "playing"? Only once the player starts loading HLS does <video>.src
# point at the signed master m3u8 URL we need.

set -euo pipefail

LANG_CODE="en"
QUALITY="1080"
DEST=""
TAB="mixwiththemasters"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --lang) LANG_CODE="$2"; shift 2 ;;
    --quality) QUALITY="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    --tab) TAB="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,20p' "$0"; exit 0 ;;
    *)
      echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
FETCH="$SCRIPT_DIR/fetch_via_safari.sh"

# --- 1. Grab the master m3u8 URL from the playing <video> element -----------
MASTER_URL=$(safari-browser js --url "$TAB" 'document.querySelector("video") && (document.querySelector("video").src || document.querySelector("video").currentSrc) || ""')

if [[ -z "$MASTER_URL" || "$MASTER_URL" != *"Index.m3u8"* ]]; then
  echo "No HLS master URL found in Safari tab matching '$TAB'." >&2
  echo "Make sure the video is playing so the <video> element has a src." >&2
  exit 1
fi

echo "Master: $MASTER_URL"

# --- 2. Parse course slug and part number from URL --------------------------
# URL pattern: .../playlist/<slug>/part/<N>/Index.m3u8?...
SLUG=$(printf '%s' "$MASTER_URL" | sed -n 's|.*/playlist/\([^/]*\)/part/.*|\1|p')
PART=$(printf '%s' "$MASTER_URL" | sed -n 's|.*/part/\([0-9][0-9]*\)/.*|\1|p')

if [[ -z "$SLUG" || -z "$PART" ]]; then
  echo "Could not parse slug/part from URL: $MASTER_URL" >&2
  exit 1
fi

if [[ -z "$DEST" ]]; then
  DEST="references/mix-with-masters/$SLUG"
fi
mkdir -p "$DEST"

echo "Course: $SLUG  Part: $PART  Dest: $DEST"

# --- 3. Fetch master m3u8 through Safari session ----------------------------
MASTER_BODY=$("$FETCH" "$TAB" "$MASTER_URL")

# --- 4. Find the subtitle m3u8 for LANG_CODE --------------------------------
SUB_M3U8=$(printf '%s\n' "$MASTER_BODY" \
  | awk -v lang="$LANG_CODE" '
      /^#EXT-X-MEDIA:TYPE=SUBTITLES/ {
        if (match($0, /LANGUAGE="[^"]*"/)) {
          l = substr($0, RSTART+10, RLENGTH-11);
          if (l == lang && match($0, /URI="[^"]*"/)) {
            print substr($0, RSTART+5, RLENGTH-6);
            exit;
          }
        }
      }')

if [[ -z "$SUB_M3U8" ]]; then
  echo "No subtitle track for lang='$LANG_CODE'. Available languages:" >&2
  printf '%s\n' "$MASTER_BODY" | grep '^#EXT-X-MEDIA:TYPE=SUBTITLES' | \
    sed -E 's/.*LANGUAGE="([^"]+)".*NAME="([^"]+)".*/  \1 = \2/' >&2
  exit 1
fi

# --- 5. Find the variant playlist for QUALITY -------------------------------
VARIANT_URL=$(printf '%s\n' "$MASTER_BODY" | grep -m1 "hls_${QUALITY}_.m3u8" || true)

if [[ -z "$VARIANT_URL" ]]; then
  echo "No variant for quality='${QUALITY}'. Available:" >&2
  printf '%s\n' "$MASTER_BODY" | grep -oE 'hls_[0-9]+_.m3u8' | sort -u >&2
  exit 1
fi

# --- 6. Fetch subtitle: playlist → vtt URL → vtt body -----------------------
SUB_PLAYLIST=$("$FETCH" "$TAB" "$SUB_M3U8")
VTT_URL=$(printf '%s\n' "$SUB_PLAYLIST" | grep -m1 '\.vtt' || true)

if [[ -z "$VTT_URL" ]]; then
  echo "No .vtt URL in subtitle playlist:" >&2
  printf '%s\n' "$SUB_PLAYLIST" >&2
  exit 1
fi

VTT_BODY=$("$FETCH" "$TAB" "$VTT_URL")
VTT_TMP=$(mktemp -t mwtm_vtt.XXXXXX.vtt)
trap 'rm -f "$VTT_TMP"' EXIT
printf '%s' "$VTT_BODY" > "$VTT_TMP"

# --- 7. Convert VTT → SRT ---------------------------------------------------
SRT_OUT="$DEST/part${PART}.srt"
ffmpeg -y -loglevel error -i "$VTT_TMP" "$SRT_OUT"
echo "SRT: $SRT_OUT"

# --- 8. Download video with yt-dlp (no cookies needed for variant URL) ------
MP4_OUT="$DEST/part${PART}.mp4"
yt-dlp -q --no-warnings --hls-prefer-native \
  -f b \
  -o "$MP4_OUT" \
  "$VARIANT_URL"
echo "MP4: $MP4_OUT ($(du -h "$MP4_OUT" | cut -f1))"

echo "Done. Part $PART of '$SLUG' at $QUALITY."

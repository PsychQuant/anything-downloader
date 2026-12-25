#!/usr/bin/env bash
# goldcast-dl.sh — Download a video from a Goldcast on-demand page.
#
# Goldcast on-demand pages (*.ondemand.goldcast.io/on-demand/<uuid>) embed the
# recording as a single MP4 served from a CloudFront distribution. yt-dlp's
# generic extractor resolves that direct URL for us. The catch is that CloudFront
# throttles each individual connection hard (~300 KiB/s here), so a plain
# single-stream download of a ~300 MB webinar crawls. CloudFront *does* honour
# HTTP Range requests, so we pull the file in parallel byte-range chunks with
# curl and stitch them back together — an order of magnitude faster.
#
# Usage:
#   goldcast-dl.sh <goldcast-on-demand-url> [output-basename]
#
# Env vars:
#   GOLDCAST_DL_CONNECTIONS   parallel chunks (default 8)
#   GOLDCAST_DL_COOKIES       browser name for gated events, e.g. "safari"
#                             (passed to yt-dlp --cookies-from-browser)
#
# Output: writes <output-basename>.mp4 (or .<ext>) into the current directory.
set -euo pipefail

URL="${1:-}"
OUT="${2:-}"
N="${GOLDCAST_DL_CONNECTIONS:-8}"

if [ -z "$URL" ]; then
  echo "usage: goldcast-dl.sh <goldcast-on-demand-url> [output-basename]" >&2
  exit 2
fi

# Expand as ${A[@]+"${A[@]}"}: bash < 4.4 (macOS ships 3.2) treats a plain
# "${A[@]}" on an empty array as an unbound variable under `set -u`.
YTDLP_COOKIE_ARGS=()
if [ -n "${GOLDCAST_DL_COOKIES:-}" ]; then
  YTDLP_COOKIE_ARGS=(--cookies-from-browser "$GOLDCAST_DL_COOKIES")
fi

# 1. Resolve title + direct media URL in a single extraction pass.
#    --print emits title on the first line, then one URL per selected format.
INFO="$(yt-dlp --no-warnings ${YTDLP_COOKIE_ARGS[@]+"${YTDLP_COOKIE_ARGS[@]}"} \
          --print title --print urls "$URL" 2>/dev/null || true)"
TITLE="$(printf '%s\n' "$INFO" | sed -n '1p')"
MEDIA_URL="$(printf '%s\n' "$INFO" | tail -n1)"

if [ -z "$MEDIA_URL" ] || [ "$MEDIA_URL" = "$TITLE" ]; then
  echo "ERROR: could not resolve a media URL from $URL" >&2
  echo "       The page may require login — retry with GOLDCAST_DL_COOKIES=safari" >&2
  exit 1
fi

# 2. Decide the output basename (sanitise filesystem-hostile characters, keep CJK).
if [ -z "$OUT" ]; then
  OUT="$(printf '%s' "${TITLE:-goldcast-video}" | tr '/:\\' '---')"
  [ -z "$OUT" ] && OUT="goldcast-video"
fi

# 3. HLS/DASH manifests can't be range-chunked — let yt-dlp fetch fragments
#    concurrently (-N), which is already fast for segmented streams.
case "$MEDIA_URL" in
  *.m3u8*|*.mpd*|*manifest*)
    echo "Detected adaptive stream — downloading with yt-dlp (-N $N)…" >&2
    yt-dlp --no-warnings ${YTDLP_COOKIE_ARGS[@]+"${YTDLP_COOKIE_ARGS[@]}"} -N "$N" \
           -o "${OUT}.%(ext)s" "$URL"
    exit $?
    ;;
esac

# 4. Direct file: derive extension, then probe size + Range support.
EXT="$(printf '%s' "${MEDIA_URL%%\?*}" | sed -n 's/.*\.\([A-Za-z0-9]\{2,4\}\)$/\1/p')"
[ -z "$EXT" ] && EXT="mp4"
DEST="${OUT}.${EXT}"

HDRS="$(curl -fsSL -I "$MEDIA_URL" 2>/dev/null || true)"
TOTAL="$(printf '%s' "$HDRS" | awk 'BEGIN{IGNORECASE=1} /^content-length:/{print $2}' | tr -d '\r' | tail -n1)"
HAS_RANGE="$(printf '%s' "$HDRS" | grep -iq '^accept-ranges:[[:space:]]*bytes' && echo yes || echo no)"

# 5a. No Range support (or unknown size) → single-stream yt-dlp fallback.
if [ "$HAS_RANGE" != "yes" ] || ! [[ "$TOTAL" =~ ^[0-9]+$ ]]; then
  echo "Server has no Range support — falling back to yt-dlp single stream…" >&2
  yt-dlp --no-warnings ${YTDLP_COOKIE_ARGS[@]+"${YTDLP_COOKIE_ARGS[@]}"} -o "${OUT}.%(ext)s" "$URL"
  exit $?
fi

# 5b. Parallel byte-range download.
echo "Downloading \"$TITLE\"" >&2
echo "  → $DEST  (${TOTAL} bytes, ${N} parallel connections)" >&2

TMP="$(mktemp -d "${TMPDIR:-/tmp}/goldcast-dl.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

CHUNK=$(( (TOTAL + N - 1) / N ))
for i in $(seq 0 $((N - 1))); do
  s=$(( i * CHUNK ))
  [ "$s" -gt $(( TOTAL - 1 )) ] && break
  e=$(( s + CHUNK - 1 ))
  [ "$e" -gt $(( TOTAL - 1 )) ] && e=$(( TOTAL - 1 ))
  curl -fsS --retry 5 --retry-delay 2 -r "${s}-${e}" \
       -o "$TMP/p$(printf '%04d' "$i")" "$MEDIA_URL" &
done
wait

# 6. Verify total bytes before committing — a short chunk means a corrupt file.
GOT="$(cat "$TMP"/p* | wc -c | tr -d ' ')"
if [ "$GOT" != "$TOTAL" ]; then
  echo "ERROR: assembled $GOT bytes but expected $TOTAL — aborting" >&2
  exit 1
fi

cat "$TMP"/p* > "$DEST"
echo "Saved: $DEST ($GOT bytes)" >&2

#!/usr/bin/env bash
# fetch_via_safari.sh <tab-url-substring> <url-to-fetch>
#
# Fetch a URL through Safari's logged-in session and print the response body.
# Works around two things:
#   1. `safari-browser js` does not await Promises — we stash the result in
#      window.__sb_fetch_body and poll for it.
#   2. Signed URLs (like MwtM master m3u8) only work from within the Safari
#      session — curl won't carry the cookies/hash binding.
#
# Exits non-zero on timeout or fetch error; prints error to stderr.

set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <tab-url-substring> <url-to-fetch>" >&2
  exit 2
fi

TAB="$1"
URL="$2"

# Build the "start fetch" JS file via Python to avoid shell heredoc pitfalls
# (e.g. $sb_fetch_body being treated as a bash variable, URL special chars).
START_JS=$(mktemp -t mwtm_fetch_start.XXXXXX.js)
trap 'rm -f "$START_JS"' EXIT

python3 - "$URL" "$START_JS" <<'PY'
import sys, json, pathlib
url, path = sys.argv[1], sys.argv[2]
js = f"""(function () {{
  window.__sb_fetch_body = null;
  window.__sb_fetch_error = null;
  fetch({json.dumps(url)})
    .then(function (r) {{ return r.text(); }})
    .then(function (t) {{ window.__sb_fetch_body = t; }})
    .catch(function (e) {{ window.__sb_fetch_error = String(e); }});
  return "started";
}})();
"""
pathlib.Path(path).write_text(js)
PY

safari-browser js --url "$TAB" --file "$START_JS" >/dev/null

# Poll up to 60s at 0.5s interval.
for _ in $(seq 1 120); do
  sleep 0.5
  STATE=$(safari-browser js --url "$TAB" '
    window.__sb_fetch_error
      ? "ERROR:" + window.__sb_fetch_error
      : (window.__sb_fetch_body === null ? "PENDING" : "DONE")
  ' 2>/dev/null || echo "PENDING")

  case "$STATE" in
    DONE)
      safari-browser js --url "$TAB" 'window.__sb_fetch_body'
      exit 0
      ;;
    ERROR:*)
      echo "$STATE" >&2
      exit 1
      ;;
  esac
done

echo "Timeout fetching $URL" >&2
exit 1

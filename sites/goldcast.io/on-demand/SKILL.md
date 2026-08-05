---
name: goldcast-video-download
description: >-
  Download a video recording from a Goldcast on-demand page to a local MP4 file.
  Use this whenever the user wants to download, save, archive, or grab a video /
  webinar / event recording from a URL containing "goldcast.io" (e.g.
  https://<customer>.ondemand.goldcast.io/on-demand/<uuid>) — including GitHub,
  vendor, and conference webinars hosted on Goldcast. Trigger even if the user
  just pastes a goldcast.io link and says "can you download this" without naming
  the format. Handles CloudFront single-connection throttling by downloading in
  parallel byte-range chunks, and falls back gracefully for HLS streams or
  login-gated events.
compatibility: macOS/Linux; requires yt-dlp and curl on PATH (ffmpeg recommended for HLS).
---

# Goldcast On-Demand Video Download

Goldcast hosts webinar/event recordings at pages like
`https://<customer>.ondemand.goldcast.io/on-demand/<uuid>`. The page embeds the
recording as a **single MP4 on a CloudFront CDN**, which `yt-dlp`'s generic
extractor can resolve automatically. The only real obstacle is that CloudFront
throttles each connection hard (≈300 KiB/s observed), so a naive single-stream
download of a ~300 MB recording crawls and can time out. CloudFront honours HTTP
Range requests, so the fast path is **parallel byte-range chunks stitched back
together** — typically an order of magnitude faster.

The bundled script encapsulates the whole flow. Prefer it over reinventing the
steps.

## Task tracking (create before starting)

Use `TaskCreate` before running anything, then `TaskUpdate` as you go. The parallel
chunked download makes progress hard to read from the terminal — without task state,
"still stitching chunks" and "died halfway" look identical.

1. Resolve the media URL (`yt-dlp` metadata probe)
2. Decide the download path — ranged chunks vs `yt-dlp` fragments (adaptive streams
   cannot be range-chunked)
3. Download
4. Verify output against `record.yaml`'s `validity` (`file` + `ffprobe`)
5. Update `snapshot.last_verified_at` in `record.yaml` (`verified_by: download`)

## Quick start

`$REC` points at this record's own directory. Set it once — never hard-code an
absolute path, since the corpus may be cloned anywhere or installed as a plugin.

```bash
REC="<corpus-root>/sites/goldcast.io/on-demand"

cd ~/Downloads        # or wherever the file should land
"$REC/scripts/goldcast-dl.sh" \
  "https://github.ondemand.goldcast.io/on-demand/<uuid>"
```

The script auto-names the output from the page title (sanitising `/` and `:`),
so the example above yields e.g.
`GitHub Copilot 線上研討會：Agent 品質與 Token 最佳化.mp4` →
`GitHub Copilot 線上研討會-Agent 品質與 Token 最佳化.mp4`.

Pass a second argument to override the basename:

```bash
goldcast-dl.sh "<url>" "my-webinar"      # → my-webinar.mp4
```

## What the script does

1. `yt-dlp --print title --print urls` — one extraction pass returns both the
   page title and the resolved direct media URL.
2. **HLS/DASH** (`.m3u8` / `.mpd`) → delegates to `yt-dlp -N` (concurrent
   fragments); range-chunking doesn't apply to segmented streams.
3. **Direct file** → `curl -I` to read `Content-Length` + `Accept-Ranges`.
   - Range supported → download in `N` parallel chunks (default 8), verify the
     assembled byte count equals `Content-Length`, then concatenate. The byte
     check matters: a short chunk would otherwise yield a silently corrupt MP4.
   - No Range support → single-stream `yt-dlp` fallback.

## Tuning & edge cases

- **More/fewer connections:** `GOLDCAST_DL_CONNECTIONS=16 goldcast-dl.sh "<url>"`.
- **Login-gated events:** if resolution fails with "could not resolve a media
  URL", the event likely requires registration. Re-run with the user's logged-in
  Safari session's cookies:
  `GOLDCAST_DL_COOKIES=safari goldcast-dl.sh "<url>"`.
- **Verify the result:** `ffprobe -v error -show_entries format=duration,size
  -of default=noprint_wrappers=1 <file>.mp4` — a sane duration and a size equal
  to the server's `Content-Length` confirm a complete download.

## Manual fallback (if the script is unavailable)

The whole thing is just yt-dlp plus parallel curl. To do it by hand:

```bash
URL="https://<customer>.ondemand.goldcast.io/on-demand/<uuid>"
MEDIA="$(yt-dlp -g --no-warnings "$URL")"          # direct CloudFront MP4 URL
yt-dlp -o "out.%(ext)s" "$URL"                      # simplest, but throttled
```

For speed, fetch `MEDIA` in parallel `curl -r <start>-<end>` ranges and `cat`
them in order — exactly what the script automates.

## Optional: companion notes file

If the user wants the event metadata recorded alongside the video, write a
sibling `<basename>.md` capturing the title, the on-demand page URL, the
resolved media URL, and the download date. Pull any human-readable event blurb
from the page (`yt-dlp --print description "<url>"`) when available, or from text
the user provides.

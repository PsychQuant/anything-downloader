#!/usr/bin/env python3
"""Build course.md from a MwtM course directory.

Looks for `part*.srt` files in the course directory, scrapes the course's
overview page metadata from Safari (the tab whose URL ends with
`/videos/{slug}`), and writes a markdown document with:

  - Course title, instructor, duration, subtitle languages, description
  - Parts overview table (duration, topics, mixes referenced)
  - Per-part transcripts, segmented into paragraphs on pauses ≥ 3 s
    (these correspond to listening moments and end-of-discussion beats —
    the natural semantic breaks in MwtM workshops)

Run from the course directory:

    cd references/mix-with-masters/<slug>
    python3 "$REC/scripts/build_course_md.py"

where REC is this record's directory in the corpus
(<corpus-root>/sites/mixwiththemasters.com/course).

Or pass --dir explicitly. The Safari overview tab must be open for metadata
scraping; the script will print clear errors if it can't find what it needs.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path


# --- SRT parsing & semantic segmentation -----------------------------------

def parse_srt(path: Path):
    """Return list of (start_sec, end_sec, text) tuples from an SRT file."""
    cues = []
    blocks = re.split(r"\n\s*\n", path.read_text().strip())
    ts_re = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
    )
    for block in blocks:
        lines = [ln for ln in block.strip().split("\n") if ln.strip()]
        ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if ts_idx is None:
            continue
        m = ts_re.search(lines[ts_idx])
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        text = " ".join(ln.strip() for ln in lines[ts_idx + 1:]).strip()
        if text:
            cues.append((start, end, text))
    return cues


def srt_to_paragraphs(path: Path, gap_threshold: float = 3.0):
    """Split SRT into paragraphs at gaps >= gap_threshold seconds.

    The default 3 s threshold is tuned to the MwtM teaching format:
    Jaycen's inter-clause pauses run 0.5–2 s while music-listening
    moments and end-of-discussion beats are always ≥ 3 s. The result
    matches the semantic structure (intro → mix A discussion → mix B
    discussion → ...) without slicing mid-thought.
    """
    cues = parse_srt(path)
    if not cues:
        return []

    def flush(start, texts, acc):
        acc.append((start, re.sub(r"\s{2,}", " ", " ".join(texts)).strip()))

    paragraphs = []
    current_texts = [cues[0][2]]
    current_start = cues[0][0]
    for i in range(1, len(cues)):
        prev_end = cues[i - 1][1]
        curr_start, _, curr_text = cues[i]
        if curr_start - prev_end > gap_threshold:
            flush(current_start, current_texts, paragraphs)
            current_texts = [curr_text]
            current_start = curr_start
        else:
            current_texts.append(curr_text)
    if current_texts:
        flush(current_start, current_texts, paragraphs)
    return paragraphs


def fmt_ts(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


# --- Safari scraping --------------------------------------------------------

CANONICAL_URL_TEMPLATE = "https://mixwiththemasters.com/videos/{slug}"


def safari_overview_innertext(slug: str):
    """Read innerText of the canonical-URL Safari tab for this course.

    Uses the locale-less canonical URL (`https://mixwiththemasters.com/videos/{slug}`)
    rather than `/en/` or `/zh/`. The locale-less form is resolved server-side
    based on the logged-in user's account language; for an English-set
    account this returns the English overview page (which has the per-part
    `PART N` structure that the parser expects). The `/en/` form actually
    404s for course pages — only the canonical and the user-locale forms
    serve content.

    Auto-opens the page in Safari if no matching tab exists, and waits up
    to 5 s for the body to populate.
    """
    overview_url = CANONICAL_URL_TEMPLATE.format(slug=slug)
    # Anchor the regex to the END so it doesn't also match /part/N subpages.
    url_regex = f"^{re.escape(overview_url)}$"

    def read_body():
        return subprocess.run(
            ["safari-browser", "js", "--url-regex", url_regex,
             "document.body.innerText"],
            capture_output=True, text=True,
        )

    r = read_body()
    if r.returncode != 0:
        # No matching tab — open one.
        print(f"Opening {overview_url} in Safari to read course metadata...")
        subprocess.run(["safari-browser", "open", overview_url],
                       capture_output=True, text=True, check=True)
        # Poll for the tab to settle (up to 10 s).
        import time
        for _ in range(20):
            time.sleep(0.5)
            r = read_body()
            if r.returncode == 0 and len(r.stdout) > 1000:
                break
        else:
            sys.exit(
                f"Couldn't read overview tab even after opening {overview_url}.\n"
                f"Make sure you're logged in to mixwiththemasters.com in Safari."
            )

    text = r.stdout
    # Detect the "Page not found" template — the canonical URL serves it
    # when not logged in or for invalid slugs.
    if "Page not found" in text and len(text) < 1000:
        sys.exit(
            f"Canonical URL returned 'Page not found': {overview_url}\n"
            "Check that you're logged in to mixwiththemasters.com in Safari "
            "and that the slug matches the directory name."
        )
    if "PART 1" not in text and "Description" not in text:
        sys.exit(
            f"Overview page loaded but doesn't contain expected English markers "
            f"(PART/Description). Likely the user's MwtM account locale isn't "
            f"set to English. Switch to English in Safari and retry."
        )
    return text, overview_url


# --- Overview-page metadata parsing ----------------------------------------

DESC_END_ANCHORS = (
    "Show less", "Show more",
    "Comments", "About", "Resources", "Reviews",
)


def parse_overview(text: str) -> dict:
    """Extract course-level + per-part metadata from canonical English innerText.

    Parses line-by-line because the overview innerText has a stable layout:

        Mixing<title>           # genre tag concatenates with title in flat text
        <subtitle>
          <INSTRUCTOR_UPPER>
        <view count>
        ...
        Song : <song title>
        Duration:<HhMM> Subtitles: <lang list>
        Description
        <para 1>
        <blank>
        <para 2>
        ...
        Show less
        ...
        <NN> min
        PART <N>
        <topics line, often trailing-comma>
        [<artists line>]
        0           # watch/bookmark counter
        ...

    Returns a dict with title, subtitle, instructor, duration_total,
    subtitle_langs, description, and parts (a list of part dicts).
    """
    # Strip leading/trailing whitespace per line; preserve blank lines as
    # markers (paragraph breaks in the description).
    raw_lines = [ln.rstrip() for ln in text.split("\n")]
    lines = [ln.strip() for ln in raw_lines]

    # ---- Header: title / subtitle / instructor ----
    title = subtitle = instructor = None
    for i, ln in enumerate(lines):
        m = re.match(r"^(Mixing|Mastering|Production|Songwriting)(.+)$", ln)
        if m and m.group(2).strip():
            title = m.group(2).strip()
            # Walk forward over blank lines to find subtitle, then instructor.
            j = i + 1
            while j < len(lines) and not lines[j]:
                j += 1
            if j < len(lines):
                subtitle = lines[j]
                k = j + 1
                while k < len(lines) and not lines[k]:
                    k += 1
                if k < len(lines) and lines[k].isupper() and len(lines[k]) > 2:
                    instructor = lines[k].title()
            break

    # ---- Duration / subtitle languages ----
    duration_total = subtitle_langs = None
    for ln in lines:
        m = re.search(r"Duration\s*[:：]\s*([0-9hHmM:'\s]+?)(?:\s+Subtitles?|$)", ln)
        if m:
            duration_total = m.group(1).strip()
        m = re.search(r"Subtitles?\s*[:：]\s*([A-Za-z, ]+)", ln)
        if m:
            subtitle_langs = m.group(1).strip().rstrip(",").strip()

    # ---- Description: between "Description" and any DESC_END_ANCHORS ----
    description = ""
    try:
        desc_idx = lines.index("Description")
    except ValueError:
        desc_idx = -1
    if desc_idx >= 0:
        end_idx = len(lines)
        for j in range(desc_idx + 1, len(lines)):
            if lines[j] in DESC_END_ANCHORS:
                end_idx = j
                break
        # Reconstruct paragraphs: blank-line groups become paragraph breaks.
        paras, buf = [], []
        for ln in lines[desc_idx + 1:end_idx]:
            if ln:
                buf.append(ln)
            elif buf:
                paras.append(" ".join(buf))
                buf = []
        if buf:
            paras.append(" ".join(buf))
        description = "\n\n".join(paras).strip()

    # ---- Per-part blocks ----
    parts = []
    seen_nums = set()
    i = 0
    while i < len(lines):
        m = re.match(r"^(\d+)\s*min$", lines[i])
        if not m:
            i += 1
            continue
        dur = int(m.group(1))
        # Walk to PART label, allowing blank lines between.
        j = i + 1
        while j < len(lines) and not lines[j]:
            j += 1
        if j >= len(lines):
            break
        part_match = re.match(r"^PART\s+(\d+)$", lines[j])
        if not part_match:
            i += 1
            continue
        num = int(part_match.group(1))
        # Topics line: next non-blank.
        k = j + 1
        while k < len(lines) and not lines[k]:
            k += 1
        if k >= len(lines):
            break
        topics = lines[k].rstrip(",").strip()
        # Optional artists line: between topics and the watch-counter "0".
        artists = None
        k2 = k + 1
        while k2 < len(lines) and not lines[k2]:
            k2 += 1
        if k2 < len(lines) and not re.match(r"^\d+\s*$", lines[k2]) \
                and not re.match(r"^\d+\s*min$", lines[k2]) \
                and not re.match(r"^TRAILER\b", lines[k2], re.I):
            artists = lines[k2].strip()
            k2 += 1
        # Skip duplicates (parts are listed twice — main grid + sidebar).
        if num not in seen_nums:
            parts.append({
                "n": num,
                "duration": f"{dur} min",
                "topics": topics,
                "artists": artists,
            })
            seen_nums.add(num)
        i = k2
    parts.sort(key=lambda p: p["n"])

    return {
        "title": title,
        "subtitle": subtitle,
        "instructor": instructor,
        "duration_total": duration_total,
        "subtitle_langs": subtitle_langs,
        "description": description,
        "parts": parts,
    }


# --- Markdown assembly ------------------------------------------------------

PAGE_HEADER_TEMPLATE = """\
# {title}{instructor_section}

> {subtitle_line}
> Source: <{url}>{instructor_line}{duration_line}{subs_line}
> Archived: {date}
"""


def build_course_md(course_dir: Path, gap_threshold: float = 3.0) -> str:
    slug = course_dir.name
    overview_text, url = safari_overview_innertext(slug)
    meta = parse_overview(overview_text)

    # Find available SRT files
    srt_paths = {}
    for srt in sorted(course_dir.glob("part*.srt")):
        m = re.search(r"part(\d+)", srt.stem)
        if m:
            srt_paths[int(m.group(1))] = srt
    if not srt_paths:
        sys.exit(f"No part*.srt found in {course_dir}")

    from datetime import date
    today = date.today().isoformat()

    lines = []
    title = meta.get("title") or slug.replace("-", " ").title()
    instr_inline = f" — {meta['instructor']}" if meta.get("instructor") else ""
    lines.append(f"# {title}{instr_inline}")
    lines.append("")
    if meta.get("subtitle"):
        lines.append(f"> **{meta['subtitle']}** · Mix with the Masters  ")
    else:
        lines.append("> Mix with the Masters  ")
    if url:
        lines.append(f"> Source: <{url}>  ")
    if meta.get("instructor"):
        lines.append(f"> Instructor: **{meta['instructor']}**  ")
    if meta.get("duration_total"):
        lines.append(f"> Total duration: {meta['duration_total']}  ")
    if meta.get("subtitle_langs"):
        lines.append(f"> Subtitles available: {meta['subtitle_langs']}  ")
    lines.append(f"> Archived: {today}")
    lines.append("")

    if meta.get("description"):
        lines.append("## Description")
        lines.append("")
        lines.append(meta["description"])
        lines.append("")

    lines.append("## Parts overview")
    lines.append("")
    lines.append("| # | Duration | Topics | Mixes referenced |")
    lines.append("|---|----------|--------|------------------|")
    parts_by_num = {p["n"]: p for p in meta.get("parts", [])}
    for n in sorted(srt_paths):
        p = parts_by_num.get(n, {})
        dur = p.get("duration", "—")
        topics = p.get("topics") or "—"
        artists = p.get("artists") or "—"
        lines.append(f"| [{n}](#part-{n}) | {dur} | {topics} | {artists} |")
    lines.append("")

    lines.append("## Transcripts")
    lines.append("")
    lines.append(
        f"*Transcripts converted from official English WebVTT subtitles. "
        f"Paragraph breaks fall on pauses ≥ {gap_threshold:g} s — these "
        f"correspond to music-listening moments and end-of-discussion "
        f"beats, giving semantically coherent sections. `**[MM:SS]**` at "
        f"each paragraph shows the start time within that part's video. "
        f"Some phrasing artefacts from live speech remain.*"
    )
    lines.append("")

    for n in sorted(srt_paths):
        p = parts_by_num.get(n, {})
        topics = p.get("topics") or ""
        artists = p.get("artists") or ""
        title_line = f"### Part {n}" + (f" — {topics}" if topics else "")
        lines.append(title_line)
        lines.append("")
        meta_bits = []
        if p.get("duration"):
            meta_bits.append(f"**{p['duration']}**")
        if artists:
            meta_bits.append(f"Mixes: {artists}")
        meta_bits.append(f"[▶ video](part{n}.mp4) · [srt](part{n}.srt)")
        lines.append("> " + " · ".join(meta_bits))
        lines.append("")
        for start, text in srt_to_paragraphs(srt_paths[n], gap_threshold):
            lines.append(f"**[{fmt_ts(start)}]** {text}")
            lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "Generated by the `mwtm-download` skill "
        "(`build_course_md.py`)."
    )
    return "\n".join(lines)


# --- CLI --------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", help="Course directory (default: cwd)")
    ap.add_argument("--gap", type=float, default=3.0,
                    help="Paragraph break threshold in seconds (default: 3.0)")
    ap.add_argument("--out", default="course.md",
                    help="Output filename within the course dir (default: course.md)")
    args = ap.parse_args()

    course_dir = Path(args.dir) if args.dir else Path.cwd()
    if not course_dir.is_dir():
        sys.exit(f"Not a directory: {course_dir}")

    md = build_course_md(course_dir, gap_threshold=args.gap)
    out_path = course_dir / args.out
    out_path.write_text(md)
    print(f"Wrote {out_path} ({len(md)} bytes, {len(md.split())} words)")


if __name__ == "__main__":
    main()

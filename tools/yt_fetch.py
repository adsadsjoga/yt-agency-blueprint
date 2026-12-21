#!/usr/bin/env python3
"""yt_fetch: pull what a teardown needs from a YouTube video, without downloading media.

Usage:
  yt_fetch.py URL                    metadata + transcript + heatmap peaks
  yt_fetch.py URL --outlier          also compute views / channel median (recent uploads)
  yt_fetch.py URL --out bank/_raw    choose the output folder (default .creator/research/raw)
  yt_fetch.py URL --lang es          caption language (default en)

Writes <out>/<video_id>/meta.json and transcript.txt, then prints a summary.
Raw captions are copyrighted: keep the output folder out of git and quote briefly.

Needs yt-dlp on PATH (brew install yt-dlp, or pip install yt-dlp). Python 3.9+ stdlib otherwise.
"""
import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path


def run(cmd, strict=True, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        sys.exit(f"error: timed out: {' '.join(cmd[:3])}...")
    if p.returncode != 0 and (strict or not p.stdout.strip()):
        tail = (p.stderr or "").strip().splitlines()[-3:]
        sys.exit("error: yt-dlp failed:\n  " + "\n  ".join(tail) + "\n  Try updating yt-dlp.")
    return p.stdout


def ts(seconds):
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_vtt(text):
    """Timestamped lines from a VTT file, with rolling auto-caption repeats removed."""
    out, last = [], ""
    cue_start = None
    for line in text.splitlines():
        m = re.match(r"(\d+):(\d+):(\d+)[.,]\d+\s+-->", line) or re.match(r"(\d+):(\d+)[.,]\d+\s+-->", line)
        if m:
            parts = [int(x) for x in m.groups()]
            cue_start = parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
            continue
        if not line.strip() or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or cue_start is None:
            continue
        clean = re.sub(r"<[^>]+>", "", line).strip()
        clean = re.sub(r"\s+", " ", clean)
        if not clean or clean == last:
            continue
        if last and clean.startswith(last):     # rolling caption grew; keep only the new tail
            clean = clean[len(last):].strip()
            if not clean:
                continue
        out.append((cue_start, clean))
        last = re.sub(r"<[^>]+>", "", line).strip()
    merged = []
    for start, text_ in out:
        if merged and start - merged[-1][0] < 4 and len(merged[-1][1]) < 120:
            merged[-1] = (merged[-1][0], merged[-1][1] + " " + text_)
        else:
            merged.append((start, text_))
    return merged


def heatmap_peaks(heatmap, n=5):
    if not heatmap:
        return []
    ranked = sorted(heatmap, key=lambda h: h.get("value", 0), reverse=True)
    peaks = []
    for h in ranked:
        if all(abs(h["start_time"] - p["start_time"]) > 15 for p in peaks):
            peaks.append(h)
        if len(peaks) == n:
            break
    return sorted(peaks, key=lambda h: h["start_time"])


def channel_median(channel_url, exclude_id, limit=10):
    """Median views of the channel's recent uploads (long-form tab)."""
    url = channel_url.rstrip("/") + "/videos"
    data = json.loads(run(["yt-dlp", "--flat-playlist", "-J", "--playlist-end", str(limit), url]))
    entries = [e for e in data.get("entries", []) if e.get("id") and e.get("id") != exclude_id]
    views = [e["view_count"] for e in entries if e.get("view_count")]
    if not views and entries:
        # Flat listings sometimes omit view counts; fetch each video's metadata in one yt-dlp call.
        urls = [f"https://www.youtube.com/watch?v={e['id']}" for e in entries]
        print(f"  (fetching {len(urls)} recent uploads for the outlier score; this can take a minute)", file=sys.stderr)
        lines = run(["yt-dlp", "-j", "--skip-download", "--no-warnings", "--ignore-errors", *urls],
                    strict=False, timeout=600).splitlines()
        views = [json.loads(l).get("view_count") for l in lines if l.strip().startswith("{")]
        views = [v for v in views if v]
    return (statistics.median(views), len(views)) if views else (None, 0)


def main():
    ap = argparse.ArgumentParser(description="Fetch metadata, transcript and heatmap for a teardown.")
    ap.add_argument("url")
    ap.add_argument("--out", default=".creator/research/raw")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--outlier", action="store_true", help="compare views with the channel's recent median")
    a = ap.parse_args()

    if not shutil.which("yt-dlp"):
        sys.exit("error: yt-dlp not found. Install with `brew install yt-dlp` or `pip install yt-dlp`.")

    info = json.loads(run(["yt-dlp", "-J", "--skip-download", "--no-playlist", a.url]))
    vid = info.get("id", "unknown")
    out = Path(a.out) / vid
    out.mkdir(parents=True, exist_ok=True)

    transcript = []
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            ["yt-dlp", "--skip-download", "--no-playlist", "--write-subs", "--write-auto-subs",
             "--sub-langs", f"{a.lang}.*,{a.lang}", "--sub-format", "vtt", "-o", str(Path(tmp) / "%(id)s"), a.url],
            capture_output=True, text=True, timeout=180,
        )
        vtts = sorted(Path(tmp).glob("*.vtt"), key=lambda p: ("orig" not in p.name, len(p.name)))
        if vtts:
            transcript = parse_vtt(vtts[0].read_text(encoding="utf-8", errors="replace"))

    meta = {
        "id": vid,
        "url": info.get("webpage_url"),
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "channel_url": info.get("channel_url"),
        "channel_followers": info.get("channel_follower_count"),
        "upload_date": info.get("upload_date"),
        "duration": info.get("duration"),
        "views": info.get("view_count"),
        "likes": info.get("like_count"),
        "comments": info.get("comment_count"),
        "chapters": [{"start": c.get("start_time"), "title": c.get("title")} for c in (info.get("chapters") or [])],
        "heatmap_peaks": [{"start": h["start_time"], "end": h["end_time"], "value": round(h.get("value", 0), 3)}
                          for h in heatmap_peaks(info.get("heatmap"))],
        "thumbnail": info.get("thumbnail"),
        "description": (info.get("description") or "")[:1500],
        "tags": info.get("tags") or [],
    }
    if a.outlier and meta["channel_url"]:
        try:
            med, n = channel_median(meta["channel_url"], vid)
        except SystemExit as e:  # outlier score is optional; keep the rest of the fetch
            print(f"  outlier score skipped: {str(e).splitlines()[0]}", file=sys.stderr)
            med, n = None, 0
        meta["channel_median_views"] = med
        meta["channel_sample"] = n
        meta["outlier_score"] = round(meta["views"] / med, 2) if med and meta["views"] else None

    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (out / "transcript.txt").write_text("\n".join(f"[{ts(s)}] {t}" for s, t in transcript), encoding="utf-8")

    print(f"{meta['title']}")
    print(f"  {meta['channel']} · {meta['upload_date']} · {ts(meta['duration'])} · {meta['views']:,} views" if meta["views"] else "")
    if "outlier_score" in meta:
        print(f"  outlier score: {meta['outlier_score']} (median {meta.get('channel_median_views')} over {meta.get('channel_sample')} recent uploads)")
    if meta["chapters"]:
        print("  chapters: " + " | ".join(f"{ts(c['start'])} {c['title']}" for c in meta["chapters"][:12]))
    if meta["heatmap_peaks"]:
        print("  most replayed: " + ", ".join(f"{ts(p['start'])}" for p in meta["heatmap_peaks"]))
    else:
        print("  most replayed: not available")
    if transcript:
        opening = " ".join(t for s, t in transcript if s < 30)
        print(f"  first 30s ({len(opening.split())} words): {opening[:300]}")
    else:
        print("  transcript: none found (try --lang, or the video has no captions)")
    print(f"  saved: {out}/meta.json, transcript.txt  (raw, keep out of git)")


if __name__ == "__main__":
    main()

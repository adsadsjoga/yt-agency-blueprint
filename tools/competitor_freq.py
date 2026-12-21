#!/usr/bin/env python3
"""competitor_freq.py — Fetch live upload frequencies and avg durations for My YouTube Channel competitors.

Usage:
  python tools/competitor_freq.py
  python tools/competitor_freq.py --limit 10 --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "research"))
from fetch_competitors import load_competitors  # noqa: E402


def fetch_tab_freq(handle_url: str, tab: str, limit: int) -> dict:
    url = f"{handle_url.rstrip('/')}/{tab}"
    p = subprocess.run(
        ["yt-dlp", "--flat-playlist", "--extractor-args", "youtubetab:approximate_date", "-J", "--playlist-end", str(limit), url],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if p.returncode != 0 or not p.stdout.strip():
        return {"error": (p.stderr or p.stdout)[-200:]}
    data = json.loads(p.stdout) or {}
    entries = [e for e in data.get("entries", []) if e and e.get("id")]
    if not entries:
        return {"count": 0}
    dates = [e.get("timestamp") or e.get("release_timestamp") for e in entries if e.get("timestamp") or e.get("release_timestamp")]
    durs = [e["duration"] for e in entries if e.get("duration")]
    res: dict[str, object] = {
        "count": len(entries),
        "avg_dur_min": round(sum(durs) / len(durs) / 60.0, 1) if durs else None,
        "has_dates": len(dates),
    }
    if len(dates) >= 2:
        newest = max(dates)
        oldest = min(dates)
        days = max((newest - oldest) / 86400.0, 1.0)
        res["newest"] = datetime.fromtimestamp(newest, timezone.utc).strftime("%Y-%m-%d")
        res["oldest"] = datetime.fromtimestamp(oldest, timezone.utc).strftime("%Y-%m-%d")
        res["per_month"] = round((len(dates) - 1) / (days / 30.0), 2)
        res["per_week"] = round((len(dates) - 1) / (days / 7.0), 2)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect competitor upload frequency and durations.")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out = {}
    channels = load_competitors("core")
    if not channels:
        print("warn: no channels configured in research/competitors.json", file=sys.stderr)
    for slug, url in channels:
        v = fetch_tab_freq(url, "videos", args.limit)
        out[slug] = {"url": url, "videos": v}
        if not args.json:
            print(f"{slug:22s} | {v.get('per_month', '-')} /mo | avg {v.get('avg_dur_min', '-')} min | newest {v.get('newest', '-')}", flush=True)

    if args.json:
        print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

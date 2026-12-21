#!/usr/bin/env python3
"""nasa_fetch.py — Search and download public-domain NASA images via images-api.nasa.gov."""
from __future__ import annotations

import argparse
import json
import pathlib
import urllib.parse
import urllib.request


def download_queries(out_dir: pathlib.Path, queries: list[tuple[str, int]], credits_path: pathlib.Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    credits = ["PUBLIC DOMAIN / NASA ARCHIVE IMAGES\n\n"]

    for q, take in queries:
        u = "https://images-api.nasa.gov/search?media_type=image&q=" + urllib.parse.quote(q)
        d = json.loads(urllib.request.urlopen(u, timeout=20).read().decode("utf-8"))
        cnt = 0
        for it in d.get("collection", {}).get("items", []):
            dt = it.get("data", [{}])[0]
            nid = dt.get("nasa_id", "")
            if not nid or nid in seen:
                continue
            href = it.get("href", "")
            try:
                assets = json.loads(urllib.request.urlopen(href, timeout=20).read().decode("utf-8"))
                jpgs = [a for a in assets if a.lower().endswith(".jpg")]
                if not jpgs:
                    continue
                pick = next(
                    (a for a in jpgs if "~large" in a.lower()),
                    next((a for a in jpgs if "~medium" in a.lower()), jpgs[0]),
                )
                fname = nid.replace("/", "_") + ".jpg"
                dest = out_dir / fname
                urllib.request.urlretrieve(pick, str(dest))
                if dest.stat().st_size > 15000:
                    seen.add(nid)
                    cnt += 1
                    title = dt.get("title", "").replace("\n", " ").strip()
                    credits.append(
                        f"- {fname} | {title} | NASA ID: {nid} | Source: https://images.nasa.gov/details/{nid} | License: NASA Public Domain\n"
                    )
                    print(f"downloaded {fname} ({dest.stat().st_size} bytes) [{q}]", flush=True)
            except Exception as exc:
                print(f"skip {nid}: {exc}", flush=True)
            if cnt >= take:
                break

    credits_path.write_text("".join(credits), encoding="utf-8")
    return len(seen)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, type=pathlib.Path)
    ap.add_argument("--credits", required=True, type=pathlib.Path)
    ap.add_argument("--query", action="append", required=True, help="Format: 'query|count'")
    args = ap.parse_args()
    queries = []
    for item in args.query:
        q, _, n = item.partition("|")
        queries.append((q.strip(), int(n) if n.strip() else 1))
    total = download_queries(args.out_dir, queries, args.credits)
    print(f"TOTAL_IMAGES={total}")


if __name__ == "__main__":
    main()

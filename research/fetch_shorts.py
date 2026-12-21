#!/usr/bin/env python3
"""fetch_shorts.py — Coleta real de Shorts (views, outliers, capas verticais 9:16 e comentários).

Uso:
  python research/fetch_shorts.py
  python research/fetch_shorts.py --limit 10 --top-shorts 2 --comments 15
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
THUMBS_DIR = ROOT / "thumbs"
COMMENTS_DIR = ROOT / "comments"
COMPETITORS_FILE = ROOT / "competitors.json"


def load_shorts_channels() -> list[tuple[str, str]]:
    if not COMPETITORS_FILE.is_file():
        return []
    data = json.loads(COMPETITORS_FILE.read_text(encoding="utf-8"))
    rows = data.get("shorts") or data.get("core") or []
    return [(r[0], r[1]) for r in rows if isinstance(r, list) and len(r) >= 2]


SHORTS_CHANNELS = load_shorts_channels()


def run_ytdlp(args: list[str], timeout: int = 120) -> str:
    p = subprocess.run(["yt-dlp", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 and not p.stdout.strip():
        raise RuntimeError(p.stderr.strip()[-300:])
    return p.stdout


def fetch_short_ids(handle_url: str, limit: int) -> list[dict]:
    url = f"{handle_url.rstrip('/')}/shorts"
    raw = run_ytdlp(["--flat-playlist", "-J", "--playlist-end", str(limit), url], timeout=90)
    data = json.loads(raw)
    out = []
    for e in data.get("entries", []):
        if e and e.get("id"):
            thumbs = e.get("thumbnails") or []
            thumb_url = thumbs[0]["url"] if thumbs else ""
            out.append({
                "id": e["id"],
                "title": e.get("title", ""),
                "thumb_url": thumb_url,
                "url": f"https://www.youtube.com/shorts/{e['id']}",
            })
    return out


def fetch_short_meta(video_id: str) -> dict:
    url = f"https://www.youtube.com/shorts/{video_id}"
    raw = run_ytdlp(["-J", "--skip-download", "--no-warnings", url], timeout=90)
    d = json.loads(raw)
    return {
        "id": video_id,
        "title": d.get("title", ""),
        "views": d.get("view_count") or 0,
        "duration": d.get("duration") or 0,
        "likes": d.get("like_count") or 0,
    }


def download_short_thumb(video_id: str, playlist_thumb_url: str, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    candidates = []
    if playlist_thumb_url:
        candidates.append(playlist_thumb_url)
    candidates.extend([
        f"https://i.ytimg.com/vi/{video_id}/oardefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
    ])
    for url in candidates:
        try:
            urllib.request.urlretrieve(url, str(out_path))
            if out_path.stat().st_size > 3000:
                return
        except Exception:
            continue


def fetch_short_comments(video_id: str, max_comments: int) -> dict:
    url = f"https://www.youtube.com/shorts/{video_id}"
    raw = run_ytdlp([
        "-J", "--skip-download", "--no-warnings",
        "--write-comments",
        "--extractor-args", f"youtube:comment_sort=top;max_comments={max_comments},all,0,0",
        url,
    ], timeout=120)
    return json.loads(raw)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10, help="Shorts por canal")
    ap.add_argument("--top-shorts", type=int, default=2, help="Top outliers por canal")
    ap.add_argument("--comments", type=int, default=15, help="Max comentarios por Short")
    args = ap.parse_args()

    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    COMMENTS_DIR.mkdir(parents=True, exist_ok=True)

    lines = [
        "# Relatório Real de Shorts — Outliers, Capas Verticais & Comentários\n",
        f"> Coletado com `yt-dlp` (`limit={args.limit}` Shorts/canal, top `{args.top_shorts}` outliers, `{args.comments}` comentários).\n\n",
    ]

    for slug, base_url in SHORTS_CHANNELS:
        print(f"==> Coletando Shorts de {slug}...", flush=True)
        lines.append(f"## {slug} ({base_url}/shorts)\n")
        try:
            stubs = fetch_short_ids(base_url, args.limit)
        except Exception as exc:
            lines.append(f"- Erro ao listar Shorts: `{exc}`\n\n")
            continue

        if not stubs:
            lines.append("- Nenhum Short encontrado.\n\n")
            continue

        enriched = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(fetch_short_meta, s["id"]): s for s in stubs}
            for fut in as_completed(futs):
                s = futs[fut]
                try:
                    meta = fut.result()
                    enriched.append({**s, **meta})
                except Exception as exc:
                    print(f"  aviso meta {s['id']}: {exc}", file=sys.stderr)

        valid_views = [x["views"] for x in enriched if x["views"] > 0]
        if not valid_views:
            lines.append("- Sem contagem de views disponível.\n\n")
            continue

        med = statistics.median(valid_views)
        for x in enriched:
            x["mult"] = round(x["views"] / med, 2) if med else 0.0
        ranked = sorted(enriched, key=lambda x: x["mult"], reverse=True)

        lines.append(f"Mediana recente (`{len(valid_views)}` Shorts): **`{int(med):,}` views**\n\n")
        lines.append("| Mult | Views | Dur(s) | Título | ID |\n|---:|---:|---:|---|---|\n")
        for x in ranked[:6]:
            lines.append(f"| **{x['mult']}x** | {x['views']:,} | {x['duration']} | {x['title']} | `{x['id']}` |\n")
        lines.append("\n")

        for x in ranked[:args.top_shorts]:
            thumb_file = THUMBS_DIR / slug / f"shorts_{x['mult']}x_{x['id']}.jpg"
            download_short_thumb(x["id"], x.get("thumb_url", ""), thumb_file)
            try:
                detail = fetch_short_comments(x["id"], args.comments)
                comments = detail.get("comments") or []
                c_lines = [
                    f"# {x['title']}\n",
                    f"- Canal: `{slug}` | Formato: `shorts` | Views: `{x['views']:,}` (`{x['mult']}x` mediana) | Dur: `{x['duration']}s`\n",
                    f"- URL: {x['url']}\n",
                    f"- Capa local: `thumbs/{slug}/{thumb_file.name}`\n\n",
                    "## Top Comentários Reais\n\n",
                ]
                for idx, c in enumerate(comments[:args.comments], 1):
                    likes = c.get("like_count") or 0
                    author = c.get("author", "user")
                    text = (c.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
                    c_lines.append(f"{idx}. **[{likes} likes] {author}:** {text}\n")
                (COMMENTS_DIR / f"{slug}_shorts_{x['id']}.md").write_text("".join(c_lines), encoding="utf-8")
            except Exception as exc:
                print(f"  aviso comentarios short {x['id']}: {exc}", file=sys.stderr)

    out = ROOT / "SHORTS_OUTLIERS_REPORT.md"
    out.write_text("".join(lines), encoding="utf-8")
    print(f"Concluido! Salvo em: {out}")


if __name__ == "__main__":
    main()

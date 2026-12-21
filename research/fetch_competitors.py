#!/usr/bin/env python3
"""fetch_competitors.py — Coleta real de concorrentes (Longs + Shorts), outliers, capas e comentários.

Uso:
  python research/fetch_competitors.py
  python research/fetch_competitors.py --limit 15 --comments 35
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
THUMBS_DIR = ROOT / "thumbs"
COMMENTS_DIR = ROOT / "comments"
COMPETITORS_FILE = ROOT / "competitors.json"


def load_competitors(group: str | None = None) -> list[tuple[str, str]]:
    """Load competitor (slug, url) pairs from research/competitors.json."""
    if not COMPETITORS_FILE.is_file():
        return []
    data = json.loads(COMPETITORS_FILE.read_text(encoding="utf-8"))
    if group == "all":
        keys = ("core", "extra", "extra2")
    elif group:
        keys = (group,)
    else:
        keys = ("core",)
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for k in keys:
        for item in data.get(k, []):
            if isinstance(item, list) and len(item) >= 2 and item[0] not in seen:
                seen.add(item[0])
                out.append((item[0], item[1]))
    return out


CORE_CHANNELS = load_competitors("core")
EXTRA_CHANNELS = load_competitors("extra")
EXTRA2_CHANNELS = load_competitors("extra2")


def run_ytdlp(args: list[str], timeout: int = 180) -> str:
    p = subprocess.run(["yt-dlp", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 and not p.stdout.strip():
        raise RuntimeError(p.stderr.strip()[-400:])
    return p.stdout


def fetch_tab(handle_url: str, tab: str, limit: int) -> list[dict]:
    url = f"{handle_url.rstrip('/')}/{tab}"
    raw = run_ytdlp(["--flat-playlist", "-J", "--playlist-end", str(limit), url], timeout=120)
    data = json.loads(raw)
    entries = []
    for e in data.get("entries", []):
        if e and e.get("id"):
            entries.append({
                "id": e["id"],
                "title": e.get("title", ""),
                "views": e.get("view_count") or 0,
                "duration": e.get("duration") or 0,
                "url": f"https://www.youtube.com/watch?v={e['id']}",
            })
    return entries


def download_thumb(video_id: str, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for variant in ("maxresdefault.jpg", "hqdefault.jpg"):
        url = f"https://i.ytimg.com/vi/{video_id}/{variant}"
        try:
            urllib.request.urlretrieve(url, str(out_path))
            if out_path.stat().st_size > 4000:
                return
        except Exception:
            continue


def fetch_video_details_and_comments(video_id: str, max_comments: int) -> dict:
    url = f"https://www.youtube.com/watch?v={video_id}"
    raw = run_ytdlp([
        "-J", "--skip-download", "--no-warnings",
        "--write-comments",
        "--extractor-args", f"youtube:comment_sort=top;max_comments={max_comments},all,0,0",
        url,
    ], timeout=180)
    return json.loads(raw)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=15, help="Videos por aba (videos/shorts)")
    ap.add_argument("--top-videos", type=int, default=2, help="Top outliers por canal para baixar comentarios")
    ap.add_argument("--comments", type=int, default=35, help="Maximo de comentarios por video")
    ap.add_argument("--pack", choices=("core", "extra", "extra2", "all"), default="core", help="Grupo de canais")
    ap.add_argument("--report", default="OUTLIERS_REPORT.md", help="Nome do arquivo de relatorio em research/")
    args = ap.parse_args()

    pack_map = {
        "core": CORE_CHANNELS,
        "extra": EXTRA_CHANNELS,
        "extra2": EXTRA2_CHANNELS,
        "all": CORE_CHANNELS + EXTRA_CHANNELS + EXTRA2_CHANNELS,
    }
    channels = pack_map[args.pack]

    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    COMMENTS_DIR.mkdir(parents=True, exist_ok=True)

    report_lines = [
        "# Relatório Real de Concorrentes, Outliers, Capas & Comentários\n",
        f"> Coletado com `yt-dlp` (`pack={args.pack}`, `limit={args.limit}` por aba, top `{args.top_videos}` outliers por canal, `{args.comments}` comentários).\n\n",
    ]

    for slug, base_url in channels:
        print(f"==> Coletando {slug} ({base_url})...", flush=True)
        report_lines.append(f"## {slug} ({base_url})\n")

        for tab in ("videos", "shorts"):
            try:
                items = fetch_tab(base_url, tab, args.limit)
            except Exception as exc:
                report_lines.append(f"- **{tab}:** erro ao coletar ({exc})\n")
                continue

            valid_views = [x["views"] for x in items if x["views"] > 0]
            if not valid_views:
                report_lines.append(f"- **{tab}:** sem contagem de views disponível.\n")
                continue

            med = statistics.median(valid_views)
            for x in items:
                x["mult"] = round(x["views"] / med, 2) if med else 0.0
            ranked = sorted(items, key=lambda x: x["mult"], reverse=True)

            report_lines.append(f"### Aba `{tab}` (mediana recente: `{int(med):,}` views)\n")
            report_lines.append("| Mult | Views | Dur(s) | Título | ID |\n|---:|---:|---:|---|---|\n")
            for x in ranked[:6]:
                report_lines.append(f"| **{x['mult']}x** | {x['views']:,} | {x['duration']} | {x['title']} | `{x['id']}` |\n")

            # Baixar capas e comentários dos top outliers
            for x in ranked[:args.top_videos]:
                thumb_file = THUMBS_DIR / slug / f"{tab}_{x['mult']}x_{x['id']}.jpg"
                download_thumb(x["id"], thumb_file)

                try:
                    detail = fetch_video_details_and_comments(x["id"], args.comments)
                    comments = detail.get("comments") or []
                    heatmap = detail.get("heatmap") or []
                    peaks = sorted(heatmap, key=lambda h: h.get("value", 0), reverse=True)[:3]

                    c_lines = [
                        f"# {detail.get('title', x['title'])}\n",
                        f"- Canal: `{slug}` | Aba: `{tab}` | Views: `{x['views']:,}` (`{x['mult']}x` mediana)\n",
                        f"- URL: {x['url']}\n",
                        f"- Capa local: `thumbs/{slug}/{thumb_file.name}`\n",
                    ]
                    if peaks:
                        c_lines.append("- Picos Most Replayed (s): " + ", ".join(f"{int(p['start_time'])}s" for p in peaks) + "\n")
                    c_lines.append("\n## Top Comentários Reais\n\n")
                    for idx, c in enumerate(comments[:args.comments], 1):
                        likes = c.get("like_count") or 0
                        author = c.get("author", "user")
                        text = (c.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
                        c_lines.append(f"{idx}. **[{likes} likes] {author}:** {text}\n")

                    c_file = COMMENTS_DIR / f"{slug}_{tab}_{x['id']}.md"
                    c_file.write_text("".join(c_lines), encoding="utf-8")
                except Exception as exc:
                    print(f"  aviso comentarios {x['id']}: {exc}", file=sys.stderr)

            report_lines.append("\n")

    out_report = ROOT / args.report
    out_report.write_text("".join(report_lines), encoding="utf-8")
    print(f"\nConcluido! Relatorio salvo em: {out_report}")


if __name__ == "__main__":
    main()

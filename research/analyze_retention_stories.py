#!/usr/bin/env python3
"""analyze_retention_stories.py — Extrai hook (0-60s), capítulos, arco narrativo
e transcrição exata nos picos de 'Most Replayed' de 12 outliers reais.

Uso:
  python research/analyze_retention_stories.py
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_FILE = ROOT / "RETENTION_HOOKS_AND_STORIES.md"

TARGETS = [
    ("astraveo", "S1umCJfbJ0w", "900x (1.8M)", "SpaceX's $2 Trillion Bet Has a Physics Problem"),
    ("hazegrayart", "ORZB0-xW8uM", "84.38x (2.7M)", "Super Nexus: Nuclear Powered Rocket"),
    ("curious-droid", "Q77sBy-RmbI", "13.27x (2.8M)", "What Happens to You 6ft from an Exploding Atomic Bomb?"),
    ("animagraffs", "gkyVZxtsubM", "8.46x (11M)", "How the Lockheed SR-71 Blackbird Works"),
    ("practical-engineering", "-17mPnFxi30", "4.38x (5.7M)", "Stopping the Unstoppable"),
    ("mustard", "8AbtCE-sePc", "3.33x (20M)", "What Happened To The Nautilus?"),
    ("real-engineering", "6B96xetwrqI", "3.03x (2.7M)", "The Plane That's 38% Nose"),
    ("real-engineering", "n7Q1vubN4w8", "2.13x (1.9M)", "Why America's Tank Failed in Ukraine"),
    ("jared-owen", "VRpHuznm0j0", "2.96x (7.4M)", "How does a Spacesuit work? (NASA)"),
    ("veritasium", "JsBZOcqZerk", "2.37x (22M)", "The Insane Real Engineering of the Nazi Enigma Machine"),
    ("astrum-short", "fsYQ3cubV6o", "33.55x (3.89M)", "[SHORT] The Most Detailed Image Ever Taken of the Sun"),
    ("real-eng-short", "rW_tgmNIh9Y", "14.89x (4.19M)", "[SHORT] The Forbidden Alloy of WW2"),
    ("astrokobi-short", "ZIr1CqGxHOQ", "3.36x (1.36M)", "[SHORT] SpaceX Was Just Approved To Put 1,000,000 AI Data Centers In Space"),
]


def parse_json3_sub(url: str) -> list[tuple[float, float, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", errors="ignore")
    data = json.loads(raw)
    segs = []
    for ev in data.get("events", []):
        t_ms = ev.get("tStartMs")
        d_ms = ev.get("dDurationMs", 0)
        parts = [s.get("utf8", "") for s in ev.get("segs", [])]
        txt = "".join(parts).replace("\n", " ").strip()
        txt = re.sub(r"\s+", " ", txt)
        if t_ms is not None and txt:
            segs.append((t_ms / 1000.0, (t_ms + d_ms) / 1000.0, txt))
    return segs


def pick_en_sub_url(data: dict) -> str | None:
    for source in (data.get("subtitles") or {}, data.get("automatic_captions") or {}):
        for lang in ("en", "en-US", "en-GB", "en-orig"):
            if lang in source:
                for fmt in source[lang]:
                    if fmt.get("ext") == "json3":
                        return fmt.get("url")
    return None


def window_text(segs: list[tuple[float, float, str]], start_s: float, end_s: float) -> str:
    chosen = [txt for s, e, txt in segs if e >= start_s and s <= end_s]
    return " ".join(chosen).strip()


def inspect_video(item: tuple[str, str, str, str]) -> dict:
    slug, vid, mult, fallback_title = item
    url = f"https://www.youtube.com/watch?v={vid}"
    p = subprocess.run(
        ["yt-dlp", "-J", "--skip-download", "--no-warnings", url],
        capture_output=True, text=True, timeout=90,
    )
    if p.returncode != 0 or not p.stdout.strip():
        return {"slug": slug, "vid": vid, "mult": mult, "title": fallback_title, "error": p.stderr.strip()[-200:]}
    d = json.loads(p.stdout)
    title = d.get("title") or fallback_title
    dur = d.get("duration") or 0
    chapters = d.get("chapters") or []
    heatmap = d.get("heatmap") or []
    # Top 3 non-overlapping Most Replayed peaks (skip 0s intro artifact if other peaks exist, or keep all top 3)
    sorted_hm = sorted(heatmap, key=lambda h: h.get("value", 0), reverse=True)
    peaks = []
    for h in sorted_hm:
        st = h.get("start_time", 0)
        if all(abs(st - p_st) > 45 for p_st, _ in peaks):
            peaks.append((st, h.get("value", 0)))
        if len(peaks) >= 3:
            break

    sub_url = pick_en_sub_url(d)
    segs = []
    if sub_url:
        try:
            segs = parse_json3_sub(sub_url)
        except Exception:
            segs = []

    hook_0_45 = window_text(segs, 0, 45) if segs else ""
    hook_45_90 = window_text(segs, 45, 95) if segs else ""
    ending = window_text(segs, max(0, dur - 55), dur) if segs and dur else ""

    peak_snippets = []
    for st, val in peaks:
        snip = window_text(segs, max(0, st - 10), st + 25) if segs else ""
        peak_snippets.append((st, val, snip))

    return {
        "slug": slug,
        "vid": vid,
        "url": url,
        "mult": mult,
        "title": title,
        "dur": dur,
        "chapters": chapters,
        "hook_0_45": hook_0_45,
        "hook_45_90": hook_45_90,
        "peak_snippets": peak_snippets,
        "ending": ending,
        "has_subs": bool(segs),
    }


def fmt_time(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    return f"{m}:{s:02d}"


def main() -> None:
    print(f"Extraindo hooks, capítulos e picos de retenção de {len(TARGETS)} vídeos...", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(inspect_video, t): t for t in TARGETS}
        for fut in as_completed(futs):
            res = fut.result()
            results.append(res)
            print(f"  ok {res['slug']} ({res['vid']}) subs={res.get('has_subs')} chap={len(res.get('chapters', []))}", flush=True)

    order = {t[1]: idx for idx, t in enumerate(TARGETS)}
    results.sort(key=lambda r: order.get(r["vid"], 999))

    lines = [
        "# Raio-X de Retenção, Hooks & Arco Narrativo (13 Outliers Reais)\n\n",
        "> Extraído diretamente das legendas reais (`json3`), capítulos oficiais e picos de `Most Replayed` via `yt-dlp`.\n\n",
    ]
    for r in results:
        lines.append(f"## `{r['slug']}` — [{r['title']}]({r.get('url', '')}) (`{r['mult']}` | `{fmt_time(r.get('dur', 0))}`)\n")
        if r.get("error"):
            lines.append(f"- Erro: `{r['error']}`\n\n")
            continue
        if r["chapters"]:
            chap_str = " → ".join(f"`{fmt_time(c['start_time'])}` {c['title']}" for c in r["chapters"])
            lines.append(f"- **Arco / Capítulos:** {chap_str}\n")
        if r["hook_0_45"]:
            lines.append(f"- **Hook (`0:00–0:45`):** \"{r['hook_0_45'][:650]}\"\n")
        if r["hook_45_90"] and r.get("dur", 0) > 120:
            lines.append(f"- **Transição da Tese (`0:45–1:35`):** \"{r['hook_45_90'][:450]}\"\n")
        if r["peak_snippets"]:
            lines.append("- **O que acontece nos Picos de `Most Replayed`:**\n")
            for st, val, snip in r["peak_snippets"]:
                lines.append(f"  - **`{fmt_time(st)}` (score `{val:.2f}`):** \"{snip[:320]}\"\n")
        if r["ending"] and r.get("dur", 0) > 120:
            lines.append(f"- **Fechamento (últimos `~55s`):** \"{r['ending'][:360]}\"\n")
        lines.append("\n")

    OUT_FILE.write_text("".join(lines), encoding="utf-8")
    print(f"Salvo em: {OUT_FILE}")


if __name__ == "__main__":
    main()

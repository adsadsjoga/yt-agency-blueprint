#!/usr/bin/env python3
"""preflight.py — Channel-agnostic preflight gate for My YouTube Channel.

Supports both flat episode folders (episodes/test-01-short/assets/)
and nested long/short folders (episodes/ep-001/long/assets/).

Usage:
  python tools/preflight.py test-01-short
  python tools/preflight.py test-02-mini-long --final
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BANNED_SFX = {"stamp.wav", "phone-face-down.wav"}

WORD_NUMS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}

def _load_series_dirs() -> dict[str, str]:
    """Build display-name -> playlist-slug mapping dynamically from channel.json & episodes/."""
    mapping: dict[str, str] = {}
    cfg_path = ROOT / "channel.json"
    slugs: list[str] = []
    if cfg_path.is_file():
        try:
            slugs.extend(json.loads(cfg_path.read_text(encoding="utf-8")).get("playlists", []))
        except Exception:
            pass
    ep_root = ROOT / "episodes"
    if ep_root.is_dir():
        for d in ep_root.iterdir():
            if d.is_dir() and not d.name.startswith((".", "_")):
                slugs.append(d.name)
    for slug in dict.fromkeys(slugs):
        if slug in ("shorts", "standalone"):
            continue
        display = slug.replace("-", " ").strip().lower()
        mapping[display] = slug
    return mapping


SERIES_DIRS = _load_series_dirs()


def _find_episode_dir(series_slug: str, ep_num: int) -> Path | None:
    series_dir = ROOT / "episodes" / series_slug
    if not series_dir.is_dir():
        return None
    for pat in (f"ep{ep_num:02d}", f"ep-{ep_num:02d}*"):
        matches = sorted(p for p in series_dir.glob(pat) if p.is_dir())
        if matches:
            return matches[0]
    return None


def _long_is_live_or_queued(ep_dir: Path) -> bool:
    """Return True if the target Long has a final render or an active scheduled/published YouTube slot."""
    renders = ep_dir / "renders"
    if renders.is_dir() and any(renders.glob("*_final.mp4")):
        return True
    rel = ep_dir.relative_to(ROOT).as_posix()
    cal = ROOT / "ops" / "CALENDAR.md"
    if cal.is_file():
        for line in cal.read_text(encoding="utf-8", errors="ignore").splitlines():
            if rel in line and any(tag in line for tag in ("PUBLICADO", "AGENDADO", "PRONTO", "RENDERIZANDO")):
                return True
    return False


def check_short_bridge(target_dir: Path, label: str, text_target: Path | None) -> list[str]:
    """Prevent Shorts Tipo 3 from promising a Long episode that is not live, rendered, or actively queued."""
    norm_lbl = label.replace("\\", "/").lower()
    if "shorts/" not in norm_lbl and not norm_lbl.endswith("/short"):
        return []
    if text_target is None or not text_target.is_file():
        return []

    if not SERIES_DIRS:
        return []
    raw = text_target.read_text(encoding="utf-8", errors="ignore")
    issues: list[str] = []
    seen: set[tuple[str, int]] = set()
    series_pat = "|".join(re.escape(k) for k in sorted(SERIES_DIRS.keys(), key=len, reverse=True))
    ep_re = re.compile(
        rf"\b({series_pat})\s+Episode\s+([a-z0-9-]+)\b",
        re.IGNORECASE,
    )
    for m in ep_re.finditer(raw):
        series_name = m.group(1).lower()
        tok = m.group(2).lower()
        ep_num = int(tok) if tok.isdigit() else WORD_NUMS.get(tok)
        if ep_num is None:
            continue
        series_slug = SERIES_DIRS[series_name]
        if (series_slug, ep_num) in seen:
            continue
        seen.add((series_slug, ep_num))
        ep_dir = _find_episode_dir(series_slug, ep_num)
        if ep_dir is None or not _long_is_live_or_queued(ep_dir):
            issues.append(
                f"[{label}] Bridge CTA promises '{m.group(0)}' ({series_slug}/ep{ep_num:02d}), "
                "which has no final render or active scheduled/published slot yet"
            )
    return issues


def check_target(target_dir: Path, label: str, final: bool, max_slop: int) -> list[str]:
    issues: list[str] = []
    assets = target_dir / "assets"
    if not assets.is_dir():
        return [f"[{label}] Missing assets/ directory at {assets}"]

    # 1. Script check (script.txt or parent EPISODE_BRIEF.md)
    script_txt = assets / "script.txt"
    brief_md = target_dir / "EPISODE_BRIEF.md"
    if not brief_md.is_file():
        brief_md = target_dir.parent / "EPISODE_BRIEF.md"

    text_target = script_txt if script_txt.is_file() else (brief_md if brief_md.is_file() else None)
    if text_target is None:
        issues.append(f"[{label}] Missing script.txt or EPISODE_BRIEF.md")
    else:
        slop_cmd = [sys.executable, str(ROOT / "tools" / "slop_check.py")]
        if text_target.suffix == ".md":
            slop_cmd.append("--spoken")
        slop_cmd.extend(["--max-score", str(max_slop), str(text_target)])
        res = subprocess.run(slop_cmd, capture_output=True, text=True)
        if res.returncode != 0:
            issues.append(f"[{label}] slop_check failed: {res.stdout.strip()} {res.stderr.strip()}")
        else:
            print(f"OK   [{label}] slop_check passed ({text_target.name})")

        fact_res = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "fact_check.py"), str(text_target)],
            capture_output=True,
            text=True,
        )
        if fact_res.stdout.strip():
            print(fact_res.stdout.strip())
        if fact_res.returncode != 0:
            issues.append(f"[{label}] fact_check failed on {text_target.name}")

    issues.extend(check_short_bridge(target_dir, label, text_target))

    # 2. Images
    images_dir = assets / "images"
    imgs = [p for p in images_dir.glob("*") if p.is_file()] if images_dir.is_dir() else []
    if not imgs:
        issues.append(f"[{label}] No images in {images_dir}")
    else:
        print(f"OK   [{label}] {len(imgs)} image(s) staged")

    # 3. Voice + words.json (supports assets/narration.wav or assets/voice/narration.wav)
    voice_candidates = [
        assets / "narration.wav",
        assets / "narration.mp3",
        assets / "voice" / "narration.wav",
        assets / "voice" / "narration.mp3",
        assets / "voice" / "hook.wav",
    ]
    words_candidates = [
        assets / "words.json",
        assets / "script-words.json",
        assets / "voice" / "words.json",
        assets / "voice" / "hook-words.json",
    ]
    if not any(p.is_file() for p in voice_candidates):
        issues.append(f"[{label}] Missing narration audio in {assets} or {assets / 'voice'}")
    if not any(p.is_file() for p in words_candidates):
        issues.append(f"[{label}] Missing words.json / script-words.json")

    # 4. SFX ban check
    sfx_dir = assets / "sfx"
    if sfx_dir.is_dir():
        for p in sfx_dir.iterdir():
            if p.is_file() and p.name.lower() in BANNED_SFX:
                issues.append(f"[{label}] Banned SFX file present: {p.name}")

    # 5. Final assembly checks
    if final:
        bgm_candidates = list((assets / "bgm").glob("*")) if (assets / "bgm").is_dir() else []
        media_bgm = list((target_dir / ".media" / "audio" / "bgm").glob("*")) if (target_dir / ".media" / "audio" / "bgm").is_dir() else []
        if not [p for p in bgm_candidates + media_bgm if p.is_file() and p.name != "CREDITS.md"]:
            issues.append(f"[{label}] Final check requires BGM in assets/bgm/ or .media/audio/bgm/")

        idx = target_dir / "index.html"
        if not idx.is_file():
            issues.append(f"[{label}] Final check requires {idx}")
        else:
            html = idx.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'data-width="(\d+)"[^>]*data-height="(\d+)"|data-height="(\d+)"[^>]*data-width="(\d+)"', html)
            if not m:
                issues.append(f"[{label}] Missing data-width / data-height attributes in index.html")
            else:
                w = int(m.group(1) or m.group(4))
                h = int(m.group(2) or m.group(3))
                if w % 2 or h % 2:
                    issues.append(f"[{label}] Odd dimensions {w}x{h} in index.html (FFmpeg needs even)")

    return issues


def _resolve_episode_path(raw_slug: str) -> tuple[Path, str]:
    p_arg = Path(raw_slug)
    if p_arg.is_absolute():
        ep_root = (ROOT / "episodes").resolve()
        resolved = p_arg.resolve()
        lbl = resolved.relative_to(ep_root).as_posix() if ep_root in resolved.parents else resolved.name
        return resolved, lbl
    clean = raw_slug.strip().strip("/\\").replace("\\", "/")
    if clean.startswith("episodes/"):
        clean = clean[len("episodes/"):]
    return ROOT / "episodes" / clean, clean


def main() -> int:
    ap = argparse.ArgumentParser(description="Channel-agnostic preflight check.")
    ap.add_argument("slug", help="Episode folder path under episodes/ (e.g. main-series/ep01)")
    ap.add_argument("--final", action="store_true", help="Also verify index.html and BGM")
    ap.add_argument("--max-slop", type=int, default=6)
    args = ap.parse_args()

    ep_dir, clean_lbl = _resolve_episode_path(args.slug)
    if not ep_dir.is_dir():
        print(f"FAIL: Episode folder not found: {ep_dir}")
        return 1

    targets: list[tuple[Path, str]] = []
    if (ep_dir / "assets").is_dir():
        targets.append((ep_dir, clean_lbl))
    else:
        for sub in ("long", "short"):
            if (ep_dir / sub / "assets").is_dir():
                targets.append((ep_dir / sub, f"{clean_lbl}/{sub}"))

    if not targets:
        print(f"FAIL: No assets/ folder found inside {ep_dir}")
        return 1

    failures: list[str] = []
    for tdir, lbl in targets:
        failures.extend(check_target(tdir, lbl, final=args.final, max_slop=args.max_slop))

    if failures:
        print("\nPREFLIGHT FAILED:")
        for f in failures:
            print(f" - {f}")
        return 1

    print(f"\nPREFLIGHT PASSED: {args.slug}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

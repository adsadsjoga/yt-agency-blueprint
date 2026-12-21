#!/usr/bin/env python3
"""render_thumb.py — Render 1920x1080 thumbnails using channel.json theme tokens.

Usage:
  python tools/render_thumb.py --tag "1,650 C" --line1 "90% AIR" --accent "SAVED IT" --image episodes/test-01-short/assets/images/KSC-03pd2539.jpg --out episodes/test-01-short/thumb-a.png
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "channel.json"
TEMPLATE_LONG = ROOT / "templates" / "thumbnail-template.html"
TEMPLATE_FULLBLEED = ROOT / "templates" / "thumbnail-fullbleed.html"
TEMPLATE_SHORT = ROOT / "templates" / "short-thumbnail-template.html"

BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser() -> str:
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for path in BROWSER_CANDIDATES:
        if os.path.exists(path):
            return path
    sys.exit("error: Chrome or Edge not found. Install Chrome/Edge or pass --browser.")


def load_theme() -> dict:
    if CONFIG_PATH.is_file():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def render(tag: str, line1: str, accent: str, subline: str, image: str, out_path: str, browser: str | None = None, short: bool = False, layout: str = "card") -> None:
    if short:
        tpl = TEMPLATE_SHORT
    elif layout == "fullbleed":
        tpl = TEMPLATE_FULLBLEED
    else:
        tpl = TEMPLATE_LONG
    if not tpl.is_file():
        sys.exit(f"error: template not found at {tpl}")

    cfg = load_theme()
    colors = cfg.get("theme", {}).get("colors", {})
    fonts = cfg.get("theme", {}).get("fonts", {})

    img_path = Path(image)
    if not img_path.is_absolute():
        img_path = (ROOT / image).resolve()
    if not img_path.is_file():
        sys.exit(f"error: image not found at {img_path}")

    tag_block = f'<div class="tag">{html.escape(tag)}</div>' if tag.strip() else ""
    accent_block = f'<span class="accent">{html.escape(accent)}</span>' if accent.strip() else ""
    bar_block = '<div class="accent-bar"></div>' if (line1.strip() or accent.strip()) else ""
    subline_block = f'<p class="subline">{html.escape(subline)}</p>' if subline.strip() else ""
    raw = tpl.read_text(encoding="utf-8")
    replacements = {
        "{{CHANNEL_NAME}}": html.escape(cfg.get("name", "My YouTube Channel")),
        "{{BG}}": colors.get("bg", "#07090D"),
        "{{SURFACE}}": colors.get("surface", "#0F172A"),
        "{{TEXT_PRIMARY}}": colors.get("textPrimary", "#F1F5F9"),
        "{{ACCENT_PRIMARY}}": colors.get("accentPrimary", "#38BDF8"),
        "{{ACCENT_SECONDARY}}": colors.get("accentSecondary", "#F97316"),
        "{{FONT_DISPLAY}}": fonts.get("display", "Space Grotesk"),
        "{{FONT_MONO}}": fonts.get("mono", "JetBrains Mono"),
        "{{FONT_BODY}}": fonts.get("body", "Inter"),
        "{{TAG}}": html.escape(tag),
        "{{TAG_BLOCK}}": tag_block,
        "{{LINE1}}": html.escape(line1),
        "{{ACCENT}}": html.escape(accent),
        "{{ACCENT_BLOCK}}": accent_block,
        "{{BAR_BLOCK}}": bar_block,
        "{{SUBLINE_BLOCK}}": subline_block,
        "{{IMAGE_URI}}": img_path.as_uri(),
    }
    for key, val in replacements.items():
        raw = raw.replace(key, val)

    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    exe = browser or find_browser()

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)

    win_size = "1080,1920" if short else "1920,1080"
    try:
        res = subprocess.run(
            [
                exe,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--window-size={win_size}",
                f"--screenshot={out}",
                tmp_path.as_uri(),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0 or not out.is_file():
            sys.exit(f"error: browser screenshot failed ({res.returncode}):\n{res.stderr}")
    finally:
        tmp_path.unlink(missing_ok=True)

    print(f"rendered: {out}")


def main() -> None:
    p = argparse.ArgumentParser(description="Render 1920x1080 thumbnail from channel.json tokens.")
    p.add_argument("--tag", default="")
    p.add_argument("--line1", default="")
    p.add_argument("--accent", default="")
    p.add_argument("--subline", default="")
    p.add_argument("--image", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--browser", default=None)
    p.add_argument("--short", action="store_true", help="Render 1080x1920 vertical Short cover")
    p.add_argument("--layout", choices=("card", "fullbleed"), default="card", help="16:9 thumbnail layout")
    args = p.parse_args()
    render(args.tag, args.line1, args.accent, args.subline, args.image, args.out, args.browser, args.short, args.layout)


if __name__ == "__main__":
    main()

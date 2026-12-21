"""Crop 16:9 episode plates to 9:16 (1080x1920). Usage: python make_plates.py  (table below)."""
import pathlib, subprocess, json
E = pathlib.Path(__file__).resolve().parents[2]  # episodes/
P, R = E / "main-series", E / "shorts"
JOBS = [
    # ("ep01/s1", "reel-01-slug/hero", 0.5),
]
import sys
only = sys.argv[1:]
for src, dst, xc in JOBS:
    if only and dst not in only: continue
    ep, s = src.split("/")
    sp = P / ep / "assets" / "images" / f"{s}.jpg"
    r, name = dst.split("/")
    dp = R / r / "assets" / "images" / f"{name}.jpg"; dp.parent.mkdir(parents=True, exist_ok=True)
    w, h = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(sp)]))["streams"][0].values()
    cw = h * 9 // 16; x = max(0, min(w - cw, int(w * xc - cw / 2)))
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(sp), "-vf", f"crop={cw}:{h}:{x}:0,scale=1080:1920:flags=lanczos", "-q:v", "3", str(dp)], check=True)
    print(dst)

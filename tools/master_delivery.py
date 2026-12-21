#!/usr/bin/env python3
"""master_delivery.py — Two-pass EBU R128 loudnorm on a rendered MP4 (video copied untouched).

Reads defaults from channel.json (`audio.targetLufs`, `audio.truePeakCeiling`).

Usage:
  python tools/master_delivery.py IN.mp4 OUT.mp4
  python tools/master_delivery.py IN.mp4 OUT.mp4 -14.5 -1.0
  python tools/master_delivery.py IN.mp4 OUT.mp4 --lufs -14.5 --tp -1.0
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _channel_audio_defaults() -> tuple[float, float]:
    cfg_path = ROOT / "channel.json"
    if cfg_path.is_file():
        try:
            audio = json.loads(cfg_path.read_text(encoding="utf-8")).get("audio", {})
            return float(audio.get("targetLufs", -14.5)), float(audio.get("truePeakCeiling", -1.0))
        except Exception:
            pass
    return -14.5, -1.0


def measure(path: Path, target_lufs: float, target_tp: float) -> dict:
    tp_lim = target_tp - 0.3
    proc = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path),
            "-af", f"loudnorm=I={target_lufs}:TP={tp_lim}:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    blocks = re.findall(r"\{[^{}]+\}", proc.stderr)
    if proc.returncode != 0 or not blocks:
        sys.exit(f"error: could not measure {path}\n{proc.stderr[-800:]}")
    return json.loads(blocks[-1])


def master_video(src: Path, dst: Path, target_lufs: float, target_tp: float, overwrite: bool = True) -> dict:
    if not src.is_file():
        sys.exit(f"error: source not found: {src}")
    if dst.exists() and not overwrite:
        sys.exit(f"error: destination already exists: {dst}")

    m = measure(src, target_lufs, target_tp)
    tp_lim = target_tp - 0.3
    af = (
        f"loudnorm=I={target_lufs}:TP={tp_lim}:LRA=11:"
        f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
        f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
        f"offset={m['target_offset']}:linear=true,aresample=48000"
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
            ("-y" if overwrite else "-n"),
            "-i", str(src), "-map", "0:v", "-map", "0:a", "-c:v", "copy",
            "-af", af, "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(dst),
        ],
        check=True,
    )
    verify = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(dst), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stderr
    stats = " ".join(re.findall(r"(I:\s+-?[\d.]+ LUFS|Peak:\s+-?[\d.]+ dBFS)", verify)[-2:])
    return {"measured_in": float(m["input_i"]), "stats": stats}


def main() -> int:
    def_lufs, def_tp = _channel_audio_defaults()

    # Support both positional legacy syntax (`IN OUT [LUFS] [TP]`) and `--lufs/--tp` flags
    ap = argparse.ArgumentParser(description="Master rendered MP4 audio to channel LUFS.")
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("pos_lufs", nargs="?", type=float, default=None)
    ap.add_argument("pos_tp", nargs="?", type=float, default=None)
    ap.add_argument("--lufs", type=float, default=None)
    ap.add_argument("--tp", type=float, default=None)
    ap.add_argument("--no-overwrite", action="store_true")
    args = ap.parse_args()

    lufs = args.lufs if args.lufs is not None else (args.pos_lufs if args.pos_lufs is not None else def_lufs)
    tp = args.tp if args.tp is not None else (args.pos_tp if args.pos_tp is not None else def_tp)
    res = master_video(args.src, args.dst, lufs, tp, overwrite=not args.no_overwrite)
    print(f"{args.dst} | {res['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

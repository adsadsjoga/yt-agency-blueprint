#!/usr/bin/env python3
"""master_audio.py — Compatibility wrapper around tools/master_delivery.py.

Usage:
  python tools/master_audio.py in.mp4 out.mp4 [--lufs -14.5]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import master_delivery  # noqa: E402


def main() -> int:
    def_lufs, def_tp = master_delivery._channel_audio_defaults()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    p.add_argument("--lufs", type=float, default=def_lufs)
    a = p.parse_args()

    res = master_delivery.master_video(a.src, a.dst, a.lufs, def_tp, overwrite=False)
    print(f"OK   {a.dst.name}: {res['measured_in']} -> {res['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

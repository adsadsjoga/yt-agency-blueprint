"""Loop a HeyGen bed to reel length and print the bgmVolume that sits 14 LU under the voice.
    python _kit/make_bgm.py <reel-dir> <bgm_00N> <duration>
Writes assets/audio/bgm.wav (crossfaded loop) and reports RMS above 600 Hz (must be > -35 dB at mix level or louder)."""
import glob, pathlib, re, subprocess, sys
reel, bed, D = pathlib.Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
src = reel / ".media/audio/bgm" / f"{bed}.wav"
out = reel / "assets/audio/bgm.wav"
run = lambda a: subprocess.run(["ffmpeg", "-hide_banner", "-y", *a], capture_output=True, text=True, errors="replace").stderr
trim = "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-40dB,areverse,aresample=48000,aformat=channel_layouts=stereo"
tmp = out.with_name("_seg.wav"); run(["-i", str(src), "-af", trim, str(tmp)])
L = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp)], capture_output=True, text=True).stdout)
X = 1.2; n = 1
while n * L - (n - 1) * X < D + 0.5: n += 1
f = ";".join(f"[{'a%d' % (i - 1) if i > 1 else '0'}][{i}]acrossfade=d={X}:c1=qsin:c2=qsin[a{i}]" for i in range(1, n))
args = sum([["-i", str(tmp)] for _ in range(n)], [])
run([*args, *(["-filter_complex", f, "-map", f"[a{n-1}]"] if n > 1 else []), "-t", str(D + 0.5), "-ar", "48000", str(out)])
tmp.unlink()
I = lambda p: float(re.findall(r"I:\s+(-?[\d.]+) LUFS", run(["-i", str(p), "-af", "ebur128", "-f", "null", "-"]))[-1])
hp = float(re.findall(r"RMS level dB: (-?[\d.]+)", run(["-i", str(out), "-af", "highpass=f=600,astats", "-f", "null", "-"]))[-1])
v, b = I(reel / "assets/narration.wav"), I(out); vol = 10 ** ((v - 14 - b) / 20)
print(f"{reel.name[:9]} {bed} seg {L:.1f}s x{n} | voice {v} LUFS, bed {b} LUFS, HP600 RMS {hp} dB -> bgmVolume {vol:.3f}")

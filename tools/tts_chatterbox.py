#!/usr/bin/env python3
"""tts_chatterbox.py - Expressive local Chatterbox TTS runner for My YouTube Channel.

Runs inside `.venv-chatterbox` (GPU CUDA on RTX 4050) to generate documentary narration
with emotional prosody (`--exaggeration`, `--cfg-weight`) and optional reference voice
conditioning (`--ref-wav` from user-owned or licensed audio).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_pronunciation_map() -> dict:
    p = REPO_ROOT / "brand" / "pronunciation.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def clean_text(raw: str, pron_map: dict) -> str:
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            lines.append("")
            continue
        if s.startswith("#") or re.match(r"^(?:VISUAL|SFX|MUSIC|NOTE)\s*:", s, re.I):
            continue
        s = re.sub(r"^\s*VO\s*:\s*", "", s, flags=re.I)
        lines.append(s)
    text = "\n".join(lines).strip()
    for pat, repl in pron_map.items():
        text = re.sub(pat, repl, text)
    return text


def split_paragraphs_and_sentences(text: str) -> list[list[str]]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out = []
    for para in paragraphs:
        flat = " ".join(para.splitlines())
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if s.strip()]
        if sents:
            out.append(sents)
    return out


def master_with_ffmpeg(raw_wav: Path, out_path: Path):
    af_chain = ",".join([
        "highpass=f=80",
        "equalizer=f=130:t=q:w=1.1:g=2.0",
        "equalizer=f=2400:t=q:w=1.3:g=1.2",
        "acompressor=threshold=-20dB:ratio=2.2:attack=18:release=160:makeup=1.5dB",
        "loudnorm=I=-16:TP=-1.0:LRA=10",
    ])
    cmd = ["ffmpeg", "-y", "-i", str(raw_wav), "-af", af_chain]
    if out_path.suffix.lower() == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    else:
        cmd += ["-c:a", "pcm_s16le", "-ar", "48000"]
    cmd.append(str(out_path))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg mastering failed:\n{res.stderr}")


def main():
    p = argparse.ArgumentParser(description="Expressive local Chatterbox TTS for documentary voiceovers.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="Direct text to synthesize.")
    src.add_argument("--text-file", help="Path to UTF-8 script file.")
    p.add_argument("--out", required=True, help="Output .wav or .mp3 path.")
    p.add_argument("--ref-wav", default=None, help="Optional 10-20s user-owned/licensed reference WAV.")
    p.add_argument("--exaggeration", type=float, default=0.55, help="Emotion intensity (0.25-1.0, default 0.55).")
    p.add_argument("--cfg-weight", type=float, default=0.45, help="Pacing/adherence weight (lower = slower doc pace).")
    p.add_argument("--sentence-pause", type=float, default=0.28, help="Seconds between sentences.")
    p.add_argument("--paragraph-pause", type=float, default=0.60, help="Seconds between paragraphs.")
    p.add_argument("--device", default=("cuda" if torch.cuda.is_available() else "cpu"))
    p.add_argument("--no-master", action="store_true", help="Skip FFmpeg mastering.")
    p.add_argument("--words-out", default=None, help="Optional path for faster-whisper word timestamps JSON.")
    args = p.parse_args()

    raw = args.text if args.text is not None else Path(args.text_file).read_text(encoding="utf-8")
    text = clean_text(raw, load_pronunciation_map())
    if not text:
        sys.exit("error: empty input text")

    if args.ref_wav and not Path(args.ref_wav).is_file():
        sys.exit(f"error: reference audio not found: {args.ref_wav}")

    hf_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--ResembleAI--chatterbox"
    if hf_cache.is_dir():
        import os
        os.environ.setdefault("HF_HUB_OFFLINE", "1")

    print(f"Loading ChatterboxTTS on {args.device}...")
    model = ChatterboxTTS.from_pretrained(device=args.device)
    sr = model.sr

    paragraphs = split_paragraphs_and_sentences(text)
    chunks = []
    for p_idx, sents in enumerate(paragraphs):
        for s_idx, sent in enumerate(sents):
            gen_kwargs = {
                "exaggeration": args.exaggeration,
                "cfg_weight": args.cfg_weight,
            }
            if args.ref_wav:
                gen_kwargs["audio_prompt_path"] = str(Path(args.ref_wav).resolve())
            wav = model.generate(sent, **gen_kwargs)
            arr = wav.squeeze().detach().cpu().numpy().astype(np.float32)
            chunks.append(arr)
            if s_idx < len(sents) - 1 and args.sentence_pause > 0:
                chunks.append(np.zeros(int(sr * args.sentence_pause), dtype=np.float32))
        if p_idx < len(paragraphs) - 1 and args.paragraph_pause > 0:
            chunks.append(np.zeros(int(sr * args.paragraph_pause), dtype=np.float32))

    full_audio = np.concatenate(chunks)
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.no_master and out_path.suffix.lower() == ".wav":
        sf.write(str(out_path), full_audio, sr)
    else:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            sf.write(str(tmp_path), full_audio, sr)
            master_with_ffmpeg(tmp_path, out_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    cfg_lang = "en"
    cfg_path = REPO_ROOT / "channel.json"
    if cfg_path.is_file():
        try:
            cfg_lang = str(json.loads(cfg_path.read_text(encoding="utf-8")).get("language", "en")).lower()
        except Exception:
            pass
    whisper_model = "base.en" if cfg_lang.startswith("en") else "base"

    words_count = 0
    if args.words_out:
        words_out = Path(args.words_out).resolve()
        words_out.parent.mkdir(parents=True, exist_ok=True)
        base_py = Path(sys.base_prefix) / "python.exe"
        py_global = str(base_py) if base_py.is_file() else (shutil.which("python") or sys.executable)
        whisper_code = (
            "import json, subprocess, sys, numpy as np; "
            "from faster_whisper import WhisperModel; "
            "audio_p, out_p, wmodel = sys.argv[1], sys.argv[2], sys.argv[3]; "
            "proc = subprocess.run(['ffmpeg','-v','error','-i',audio_p,'-f','f32le','-acodec','pcm_f32le','-ac','1','-ar','16000','-'], capture_output=True, check=True); "
            "audio = np.frombuffer(proc.stdout, dtype=np.float32); "
            "m = WhisperModel(wmodel, device='cpu', compute_type='int8'); "
            "segs, _ = m.transcribe(audio, word_timestamps=True); "
            "words = [{'word': w.word.strip(), 'start': round(float(w.start), 3), 'end': round(float(w.end), 3)} for s in segs for w in (getattr(s,'words',None) or []) if w.word.strip()]; "
            "open(out_p, 'w', encoding='utf-8').write(json.dumps(words, indent=2, ensure_ascii=False)); "
            "print(len(words))"
        )
        wres = subprocess.run([py_global, "-c", whisper_code, str(out_path), str(words_out), whisper_model], capture_output=True, text=True)
        if wres.returncode == 0 and wres.stdout.strip().isdigit():
            words_count = int(wres.stdout.strip())
        else:
            print(f"warning: words_out failed: {wres.stderr}", file=sys.stderr)

    print(json.dumps({
        "outputPath": str(out_path),
        "device": args.device,
        "sampleRate": 48000 if not args.no_master else sr,
        "durationSeconds": round(len(full_audio) / sr, 3),
        "exaggeration": args.exaggeration,
        "cfgWeight": args.cfg_weight,
        "refWav": args.ref_wav,
        "wordsCount": words_count,
    }))


if __name__ == "__main__":
    main()

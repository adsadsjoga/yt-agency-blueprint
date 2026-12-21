#!/usr/bin/env python3
"""tts_elevenlabs.py - Expressive ElevenLabs TTS using eleven_multilingual_v2,
character presets from brand/cast.json (or channel.json voice.castFile), and FFmpeg mastering.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CFG = json.loads((ROOT / "channel.json").read_text(encoding="utf-8")) if (ROOT / "channel.json").is_file() else {}
CAST_JSON = ROOT / _CFG.get("voice", {}).get("castFile", "brand/cast.json")
LEGACY_VOICES_JSON = ROOT / "brand-assets" / "characters" / "voices.json"


def load_env_key(name="ELEVENLABS_API_KEY"):
    env_path = ROOT / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get(name, "")


def resolve_character_config(character: str):
    """Read voice_id and natural settings from brand/cast.json (with legacy fallback)."""
    default_vid = "JBFqnCBsd6RMkjVDRZzb"
    default_settings = {"stability": 0.40, "similarity_boost": 0.78, "style": 0.28, "use_speaker_boost": True}

    src_json = CAST_JSON if CAST_JSON.is_file() else (LEGACY_VOICES_JSON if LEGACY_VOICES_JSON.is_file() else None)
    if src_json is None:
        return default_vid, default_settings

    data = json.loads(src_json.read_text(encoding="utf-8"))
    key_upper = character.strip().upper()
    key_lower = character.strip().lower()

    if key_upper in data and isinstance(data[key_upper], dict):
        cfg = data[key_upper]
    elif key_lower == "narrator":
        cfg = data.get("narrator") or data.get("NARRATOR") or {}
    else:
        cfg = (data.get("characters") or {}).get(key_lower) or data.get("NARRATOR") or data.get("narrator") or {}

    voice_id = cfg.get("elevenlabs_voice_id") or cfg.get("voice_id") or default_vid
    raw_settings = cfg.get("voice_settings", {})
    # Lower stability slightly (0.35-0.48) for more natural human prosody & breath
    stability = min(0.48, max(0.32, float(raw_settings.get("stability", 0.42)) - 0.18))
    settings = {
        "stability": round(stability, 2),
        "similarity_boost": float(raw_settings.get("similarity_boost", 0.78)),
        "style": float(raw_settings.get("style", 0.25)),
        "use_speaker_boost": bool(raw_settings.get("use_speaker_boost", True)),
    }
    return voice_id, settings


def master_with_ffmpeg(raw_mp3: Path, out_path: Path):
    """Apply studio voice mastering chain (HPF, warm EQ, de-ess, compression, -16 LUFS)."""
    af_chain = ",".join([
        "highpass=f=75",
        "equalizer=f=145:t=q:w=1.2:g=1.5",
        "equalizer=f=320:t=q:w=1.5:g=-1.2",
        "equalizer=f=3200:t=q:w=1.4:g=1.5",
        "equalizer=f=6800:t=q:w=2.0:g=-1.5",
        "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=140:makeup=1.5dB",
        "loudnorm=I=-16:TP=-1.0:LRA=9",
    ])
    cmd = ["ffmpeg", "-y", "-i", str(raw_mp3), "-af", af_chain]
    if out_path.suffix.lower() == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    else:
        cmd += ["-c:a", "pcm_s16le", "-ar", "48000"]
    cmd.append(str(out_path))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg mastering failed:\n{res.stderr}")


def synthesize(text: str, out_path: Path, character: str = "NARRATOR", voice_id: str | None = None, model_id: str = "eleven_multilingual_v2", master: bool = True):
    api_key = load_env_key()
    if not api_key:
        sys.exit("error: ELEVENLABS_API_KEY not found in .env")

    default_vid, settings = resolve_character_config(character)
    vid = voice_id or default_vid

    payload = json.dumps({
        "text": text,
        "model_id": model_id,
        "voice_settings": settings,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
        data=payload,
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )

    out = out_path.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            audio_bytes = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        sys.exit(f"error: ElevenLabs HTTP {e.code}: {detail}")

    if master:
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_mp3 = Path(tmpdir) / "raw.mp3"
            raw_mp3.write_bytes(audio_bytes)
            master_with_ffmpeg(raw_mp3, out)
    else:
        out.write_bytes(audio_bytes)

    print(json.dumps({
        "outputPath": str(out),
        "engine": "elevenlabs",
        "model": model_id,
        "character": character,
        "voiceId": vid,
        "settings": settings,
        "mastered": master,
    }))


def main():
    p = argparse.ArgumentParser(description="Expressive ElevenLabs TTS with character presets & FFmpeg mastering.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="Direct text to synthesize.")
    src.add_argument("--text-file", help="Path to UTF-8 text/script file.")
    p.add_argument("--out", required=True, help="Output .wav or .mp3 path.")
    p.add_argument("--character", default="NARRATOR", help="Character key from brand/cast.json (e.g. NARRATOR, CONTROL).")
    p.add_argument("--voice-id", default=None, help="Override ElevenLabs voice_id.")
    p.add_argument("--model-id", default="eleven_multilingual_v2", help="ElevenLabs model_id.")
    p.add_argument("--no-master", action="store_true", help="Skip FFmpeg mastering.")
    args = p.parse_args()

    text = args.text if args.text is not None else Path(args.text_file).read_text(encoding="utf-8")
    synthesize(text.strip(), Path(args.out), character=args.character, voice_id=args.voice_id, model_id=args.model_id, master=not args.no_master)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""tts_kokoro.py - Upgraded local Kokoro ONNX voiceover generator with
sentence/paragraph chunking, calibrated pauses, voice blending,
pronunciation conditioning, and FFmpeg studio mastering.
"""
import argparse
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import kokoro_onnx
import numpy as np
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_kokoro_dir() -> Path:
    env_dir = os.environ.get("KOKORO_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".cache" / "hyperframes" / "tts"


_KOKORO_DIR = _resolve_kokoro_dir()
DEFAULT_MODEL = _KOKORO_DIR / "models" / "kokoro-v1.0.onnx"
DEFAULT_VOICES = _KOKORO_DIR / "voices" / "voices-v1.0.bin"


def _load_json_dict(rel_path: str, fallback: dict) -> dict:
    p = REPO_ROOT / rel_path
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return fallback


_CHANNEL_CFG = _load_json_dict("channel.json", {})
_CHANNEL_VOICE = _CHANNEL_CFG.get("voice", {})
_CHANNEL_LANG = str(_CHANNEL_CFG.get("language", "en")).lower()


PRONUNCIATION_MAP = _load_json_dict("brand/pronunciation.json", {})

CAST_PRESETS = _load_json_dict(_CHANNEL_VOICE.get("castFile", "brand/cast.json"), {
    "NARRATOR": {
        "voice": _CHANNEL_VOICE.get("voiceId", "am_puck"),
        "lang": _CHANNEL_VOICE.get("lang", "en-us"),
        "speed": float(_CHANNEL_VOICE.get("speed", 1.00)),
        "pitch": 1.00,
    },
})

EMOTION_PRESETS = {
    "NEUTRAL": {"label": "Neutro", "speed_mult": 1.00, "pitch_mult": 1.00, "pause_mult": 1.00, "gain_db": 0.0, "eq": ""},
    "TENSE": {"label": "Tenso / Urgente", "speed_mult": 1.08, "pitch_mult": 1.04, "pause_mult": 0.55, "gain_db": 0.8, "eq": "equalizer=f=2600:t=q:w=1.3:g=2.5"},
    "URGENT": {"label": "Urgente", "speed_mult": 1.08, "pitch_mult": 1.04, "pause_mult": 0.55, "gain_db": 0.8, "eq": "equalizer=f=2600:t=q:w=1.3:g=2.5"},
    "CALM": {"label": "Calmo / Reflexivo", "speed_mult": 0.90, "pitch_mult": 0.97, "pause_mult": 1.55, "gain_db": -0.5, "eq": "equalizer=f=130:t=q:w=1.1:g=2.0,equalizer=f=4500:t=q:w=1.5:g=-2.0"},
    "REFLECTIVE": {"label": "Reflexivo", "speed_mult": 0.90, "pitch_mult": 0.97, "pause_mult": 1.55, "gain_db": -0.5, "eq": "equalizer=f=130:t=q:w=1.1:g=2.0,equalizer=f=4500:t=q:w=1.5:g=-2.0"},
    "INTIMATE": {"label": "Íntimo (Proximidade)", "speed_mult": 0.92, "pitch_mult": 0.98, "pause_mult": 1.35, "gain_db": -1.5, "eq": "equalizer=f=115:t=q:w=1.0:g=3.5,equalizer=f=5000:t=q:w=1.4:g=-3.0"},
    "STERN": {"label": "Firme / Autoridade", "speed_mult": 0.94, "pitch_mult": 0.95, "pause_mult": 1.15, "gain_db": 0.5, "eq": "equalizer=f=180:t=q:w=1.2:g=2.0,equalizer=f=2200:t=q:w=1.3:g=2.0"},
    "AUTHORITY": {"label": "Autoridade", "speed_mult": 0.94, "pitch_mult": 0.95, "pause_mult": 1.15, "gain_db": 0.5, "eq": "equalizer=f=180:t=q:w=1.2:g=2.0,equalizer=f=2200:t=q:w=1.3:g=2.0"},
}

PAUSE_TAG_RE = re.compile(r"\[PAUSE(?::\s*([0-9]+(?:\.[0-9]+)?))?\]", re.IGNORECASE)
MODE_TAG_RE = re.compile(r"\[(HOOK|QUOTE|BODY)\]", re.IGNORECASE)
EMOTION_TAG_RE = re.compile(r"\[(NEUTRAL|TENSE|URGENT|CALM|REFLECTIVE|INTIMATE|STERN|AUTHORITY)\]", re.IGNORECASE)
CAST_TAG_RE = re.compile(
    r"\[(" + "|".join(re.escape(k) for k in sorted(CAST_PRESETS.keys(), key=len, reverse=True)) + r")\]",
    re.IGNORECASE,
)
CUE_TAG_RE = re.compile(r"\[(?:VISUAL SHIFT|SFX|BGM|INTRO[^\]]*|EARNED CTA|END-SCREEN BRIDGE|OPEN LOOP)[^\]]*\]", re.IGNORECASE)


def espeak_config_for_long_data_path():
    """Work around Windows narrow-char 260-char path limit in espeak-ng."""
    if os.name != "nt" or "espeak_config" not in inspect.signature(kokoro_onnx.Kokoro.__init__).parameters:
        return {}
    import espeakng_loader
    from kokoro_onnx.config import EspeakConfig

    source = espeakng_loader.get_data_path()
    if len(source) < 200:
        return {}
    target = os.path.join(tempfile.gettempdir(), "hyperframes-espeak-ng-data")
    if not os.path.isdir(target):
        staging = f"{target}.{os.getpid()}"
        shutil.copytree(source, staging)
        try:
            os.rename(staging, target)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
    return {"espeak_config": EspeakConfig(data_path=target)}


def resolve_voice_style(model: kokoro_onnx.Kokoro, voice_spec: str):
    """Parse 'bm_george' or 'bm_george:0.75,bm_daniel:0.25' into a blended style array."""
    parts = [p.strip() for p in voice_spec.split(",") if p.strip()]
    if len(parts) == 1 and ":" not in parts[0]:
        return parts[0]

    weights = []
    total_w = 0.0
    for part in parts:
        if ":" in part:
            name, w_str = part.split(":", 1)
            w = float(w_str)
        else:
            name, w = part, 1.0
        name = name.strip()
        style = model.get_voice_style(name)
        weights.append((style, w))
        total_w += w

    if total_w <= 0:
        raise ValueError(f"Invalid voice weights in '{voice_spec}'")

    blended = np.zeros_like(weights[0][0], dtype=np.float32)
    for style, w in weights:
        blended += style * (w / total_w)
    return blended


def clean_script_text(raw: str) -> str:
    """Strip production cues and normalize punctuation for natural TTS phrasing."""
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
            continue
        # Remove production cues like [VISUAL SHIFT: ...] or [SFX: ...]
        stripped = CUE_TAG_RE.sub("", stripped).strip()
        if not stripped:
            continue
        # Strip leading "VO:" prefix if present
        stripped = re.sub(r"^VO:\s*", "", stripped, flags=re.IGNORECASE)
        lines.append(stripped)

    text = "\n".join(lines)
    # Collapse 3+ newlines into paragraph break
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Normalize typography
    text = text.replace("\u2014", ", ").replace(" -- ", ", ")
    text = text.replace("\u2013", ", ")
    text = text.replace("\u2026", "...")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    # Apply pronunciation fixes
    for pattern, repl in PRONUNCIATION_MAP.items():
        text = re.sub(pattern, repl, text)
    return text.strip()


def split_sentences(paragraph: str):
    """Split a paragraph into speakable sentences while preserving [PAUSE] tags."""
    # Protect decimals/abbreviations lightly and split on sentence-ending punctuation
    tokens = re.split(r"(\[PAUSE(?::\s*[0-9]+(?:\.[0-9]+)?)?\])", paragraph, flags=re.IGNORECASE)
    items = []
    for tok in tokens:
        tok = tok.strip()
        if not tok:
            continue
        m = PAUSE_TAG_RE.fullmatch(tok)
        if m:
            dur = float(m.group(1)) if m.group(1) else 0.6
            items.append(("pause", dur))
            continue
        # Split into sentences
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", tok)
        for p in parts:
            p = p.strip()
            if not p:
                continue
            # For longer sentences (>12 words), add subtle micro-pauses at ; : or ...
            if len(p.split()) > 12 and re.search(r"(?:;|:|\.\.\.)\s+", p):
                subparts = re.split(r"(?:(?<=[;:])|(?<=\.\.\.))\s+", p)
                for idx, sp in enumerate(subparts):
                    sp = sp.strip()
                    if sp:
                        items.append(("text", sp))
                        if idx < len(subparts) - 1:
                            items.append(("pause", 0.16))
            else:
                items.append(("text", p))
    return items


def build_timeline_segments(
    text: str,
    base_speed: float,
    sentence_pause: float,
    paragraph_pause: float,
    default_cast: str = "NARRATOR",
    default_emotion: str = "NEUTRAL",
):
    """Convert conditioned text into ('speech', text, speed, cast, emotion) and ('pause', sec, 0.0, cast, emotion)."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    segments = []
    current_mode = "BODY"
    current_cast = default_cast.upper()
    current_emotion = default_emotion.upper()

    for p_idx, para in enumerate(paragraphs):
        items = split_sentences(para)
        for kind, val in items:
            if kind == "pause":
                segments.append(("pause", val, 0.0, current_cast, current_emotion))
                continue

            # Check for character cast tags [NARRATOR], [CONTROL], etc.
            cast_match = CAST_TAG_RE.search(val)
            if cast_match:
                current_cast = cast_match.group(1).upper()
                val = CAST_TAG_RE.sub("", val).strip()

            # Check for emotion tags [TENSE], [CALM], [INTIMATE], [STERN], etc.
            emo_match = EMOTION_TAG_RE.search(val)
            if emo_match:
                current_emotion = emo_match.group(1).upper()
                val = EMOTION_TAG_RE.sub("", val).strip()

            # Check for inline mode tags [HOOK], [QUOTE], [BODY]
            mode_match = MODE_TAG_RE.search(val)
            if mode_match:
                current_mode = mode_match.group(1).upper()
                val = MODE_TAG_RE.sub("", val).strip()
            if not val:
                continue

            # Calibrate speed by character preset, emotion, mode, or quoted text
            emo = EMOTION_PRESETS.get(current_emotion, EMOTION_PRESETS["NEUTRAL"])
            preset_speed = CAST_PRESETS.get(current_cast, {}).get("speed", base_speed)
            seg_speed = (preset_speed if current_cast != "NARRATOR" else base_speed) * emo["speed_mult"]
            is_quote = current_mode == "QUOTE" or (val.startswith('"') and val.endswith('"'))
            if current_mode == "HOOK":
                seg_speed = min(1.10, seg_speed + 0.04)
            elif is_quote and current_cast == "NARRATOR":
                seg_speed = max(0.82, seg_speed - 0.03)
            seg_speed = max(0.78, min(1.18, seg_speed))

            if is_quote and segments and segments[-1][0] == "speech":
                segments.append(("pause", 0.35, 0.0, current_cast, current_emotion))

            segments.append(("speech", val, seg_speed, current_cast, current_emotion))
            segments.append(("pause", sentence_pause * emo["pause_mult"], 0.0, current_cast, current_emotion))

        # Replace trailing sentence pause with paragraph pause between paragraphs
        if p_idx < len(paragraphs) - 1 and segments and segments[-1][0] == "pause":
            emo = EMOTION_PRESETS.get(current_emotion, EMOTION_PRESETS["NEUTRAL"])
            segments[-1] = ("pause", paragraph_pause * emo["pause_mult"], 0.0, current_cast, current_emotion)

    # Drop trailing pause
    while segments and segments[-1][0] == "pause":
        segments.pop()
    return segments


def trim_silence(samples: np.ndarray, sample_rate: int, threshold: float = 0.0025, pad_ms: int = 25) -> np.ndarray:
    """Trim leading/trailing digital silence while keeping a tiny natural pad."""
    idx = np.where(np.abs(samples) > threshold)[0]
    if len(idx) == 0:
        return samples
    pad = int(sample_rate * (pad_ms / 1000.0))
    start = max(0, idx[0] - pad)
    end = min(len(samples), idx[-1] + pad)
    trimmed = samples[start:end].astype(np.float32, copy=True)

    # 5ms micro-fade at edges to prevent splice clicks
    fade = min(int(sample_rate * 0.005), len(trimmed) // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        trimmed[:fade] *= ramp
        trimmed[-fade:] *= ramp[::-1]
    return trimmed


def synthesize_chunk(model: kokoro_onnx.Kokoro, text: str, voice_style, speed: float, lang: str):
    """Synthesize a single chunk, splitting only if Kokoro hits its 510-token limit."""
    kwargs = {"voice": voice_style, "speed": speed}
    if lang and "lang" in inspect.signature(model.create).parameters:
        kwargs["lang"] = lang
    try:
        samples, sr = model.create(text, **kwargs)
        return np.asarray(samples, dtype=np.float32), sr
    except IndexError as err:
        if not re.search(r"index \d+ is out of bounds for axis 0 with size 510", str(err), re.I) or len(text) < 2:
            raise
        mid = len(text) // 2
        bounds = [i + 1 for i, c in enumerate(text) if c.isspace() and 0 < i < len(text) - 1]
        split_at = min(bounds, key=lambda i: abs(i - mid)) if bounds else mid
        s1, sr1 = synthesize_chunk(model, text[:split_at].strip(), voice_style, speed, lang)
        s2, sr2 = synthesize_chunk(model, text[split_at:].strip(), voice_style, speed, lang)
        return np.concatenate([s1, s2]), sr1


def shape_chunk_audio(
    samples: np.ndarray,
    sample_rate: int,
    pitch_ratio: float,
    eq_filter: str = "",
    gain_db: float = 0.0,
) -> np.ndarray:
    """Apply per-character pitch shift and per-emotion EQ/gain cleanly via FFmpeg."""
    filters = []
    if abs(pitch_ratio - 1.0) >= 0.005:
        filters.append(f"rubberband=pitch={pitch_ratio:.3f}")
    if eq_filter:
        filters.append(eq_filter)
    if abs(gain_db) >= 0.1:
        filters.append(f"volume={gain_db:+.1f}dB")
    if not filters:
        return samples

    with tempfile.TemporaryDirectory() as tmpdir:
        in_wav = Path(tmpdir) / "in.wav"
        out_wav = Path(tmpdir) / "out.wav"
        sf.write(str(in_wav), samples, sample_rate)
        res = subprocess.run(
            ["ffmpeg", "-y", "-i", str(in_wav), "-af", ",".join(filters), str(out_wav)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            return samples
        shaped, _ = sf.read(str(out_wav), dtype="float32")
        return shaped


def generate_soft_breath(sample_rate: int, duration_s: float = 0.24, amplitude: float = 0.012) -> np.ndarray:
    """Generate a subtle, organic soft-inhale breath for natural paragraph/quote phrasing."""
    n = int(sample_rate * duration_s)
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    rng = np.random.default_rng(42)
    white = rng.normal(0.0, 1.0, n).astype(np.float32)
    # Smooth high-frequency hiss via simple 3-tap moving average (warm breath air)
    smoothed = np.convolve(white, np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same")
    t = np.linspace(0.0, np.pi, n, dtype=np.float32)
    env = np.maximum(0.0, np.sin(t)) ** 1.6
    breath = smoothed * env
    peak = np.max(np.abs(breath)) or 1.0
    return (breath / peak * amplitude).astype(np.float32)


def generate_words_json(audio_path: Path, words_out: Path):
    """Generate word-level timestamps locally using faster-whisper."""
    from faster_whisper import WhisperModel

    # Decode to 16 kHz mono float32 via ffmpeg to avoid PyAV metadata_errors incompatibility
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(audio_path),
            "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "1", "-ar", "16000", "-",
        ],
        capture_output=True,
        check=True,
    )
    audio = np.frombuffer(proc.stdout, dtype=np.float32)

    whisper_name = "base.en" if _CHANNEL_LANG.startswith("en") else "base"
    model = WhisperModel(whisper_name, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio, word_timestamps=True)
    words = []
    for seg in segments:
        for w in getattr(seg, "words", None) or []:
            token = w.word.strip()
            if token:
                words.append({
                    "word": token,
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                })
    words_out.parent.mkdir(parents=True, exist_ok=True)
    words_out.write_text(json.dumps(words, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(words)


def master_with_ffmpeg(raw_wav: Path, out_path: Path):
    """Apply warm studio voice chain: remove Kokoro metallic buzz (4.5kHz),
    add subtle room intimacy, gentle compression, and -16 LUFS loudnorm.
    """
    af_chain = ",".join([
        "highpass=f=85",
        "equalizer=f=135:t=q:w=1.1:g=2.5",
        "equalizer=f=360:t=q:w=1.4:g=-1.8",
        "equalizer=f=2400:t=q:w=1.3:g=1.4",
        "equalizer=f=4600:t=q:w=1.6:g=-2.8",
        "equalizer=f=7200:t=q:w=2.0:g=-2.2",
        "aecho=0.8:0.85:16:0.05",
        "acompressor=threshold=-21dB:ratio=2.4:attack=18:release=160:makeup=1.8dB",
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
    p = argparse.ArgumentParser(description="Upgraded Kokoro ONNX TTS with pauses, blending & mastering.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="Direct text to synthesize.")
    src.add_argument("--text-file", help="Path to UTF-8 text/script file.")
    p.add_argument("--out", required=True, help="Output .wav or .mp3 path.")
    p.add_argument("--character", default="NARRATOR", choices=sorted(CAST_PRESETS.keys()), help="Default character preset (default: NARRATOR).")
    p.add_argument("--emotion", default="NEUTRAL", choices=sorted(EMOTION_PRESETS.keys()), help="Default emotion preset (default: NEUTRAL).")
    p.add_argument("--voice", default=None, help="Override voice or weighted blend (e.g. 'bm_george:0.75,bm_daniel:0.25').")
    p.add_argument("--speed", type=float, default=None, help="Override base speaking speed.")
    p.add_argument("--lang", default=None, help="Override language code for espeak-ng.")
    p.add_argument("--sentence-pause", type=float, default=0.28, help="Pause between sentences in seconds.")
    p.add_argument("--paragraph-pause", type=float, default=0.58, help="Pause between paragraphs in seconds.")
    p.add_argument("--no-master", action="store_true", help="Skip FFmpeg EQ/compression/loudnorm mastering.")
    p.add_argument("--no-breath", action="store_true", help="Disable subtle breath sounds before quotes/paragraphs.")
    p.add_argument("--words-out", default=None, help="Optional path to write word-level timestamps JSON (faster-whisper).")
    p.add_argument("--model", default=str(DEFAULT_MODEL), help="Path to kokoro-v1.0.onnx.")
    p.add_argument("--voices-bin", default=str(DEFAULT_VOICES), help="Path to voices-v1.0.bin.")
    args = p.parse_args()

    raw_text = args.text if args.text is not None else Path(args.text_file).read_text(encoding="utf-8")
    conditioned = clean_script_text(raw_text)
    if not conditioned:
        sys.exit("error: input text is empty after stripping cues.")

    default_preset = CAST_PRESETS[args.character]
    base_voice = args.voice or default_preset["voice"]
    base_speed = args.speed if args.speed is not None else default_preset["speed"]
    base_lang = args.lang or default_preset["lang"]

    model = kokoro_onnx.Kokoro(args.model, args.voices_bin, **espeak_config_for_long_data_path())
    style_cache = {}
    segments = build_timeline_segments(
        conditioned,
        base_speed,
        args.sentence_pause,
        args.paragraph_pause,
        default_cast=args.character,
        default_emotion=args.emotion,
    )

    audio_parts = []
    sample_rate = None
    speech_chunks = 0
    casts_used = []

    for kind, val, spd, cast, emotion in segments:
        if kind == "speech":
            preset = CAST_PRESETS.get(cast, default_preset)
            emo = EMOTION_PRESETS.get(emotion, EMOTION_PRESETS["NEUTRAL"])
            v_spec = args.voice if (args.voice and cast == args.character) else preset["voice"]
            c_lang = args.lang if (args.lang and cast == args.character) else preset["lang"]
            if v_spec not in style_cache:
                style_cache[v_spec] = resolve_voice_style(model, v_spec)
            samples, sr = synthesize_chunk(model, val, style_cache[v_spec], spd, c_lang)
            pitch = float(preset.get("pitch", 1.0)) * float(emo["pitch_mult"])
            samples = shape_chunk_audio(samples, sr, pitch, emo["eq"], emo["gain_db"])
            if sample_rate is None:
                sample_rate = sr
            # Insert subtle breath before quotes/intimate turns or after long paragraph pauses
            if (
                not args.no_breath
                and audio_parts
                and (emotion in ("INTIMATE", "CALM") or val.startswith('"'))
            ):
                audio_parts.append(generate_soft_breath(sr))
            audio_parts.append(trim_silence(samples, sr))
            speech_chunks += 1
            if cast not in casts_used:
                casts_used.append(cast)
        elif kind == "pause" and sample_rate is not None and val > 0:
            audio_parts.append(np.zeros(int(sample_rate * val), dtype=np.float32))

    if not audio_parts or sample_rate is None:
        sys.exit("error: no audio generated.")

    full_audio = np.concatenate(audio_parts)
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.no_master and out_path.suffix.lower() == ".wav":
        sf.write(str(out_path), full_audio, sample_rate)
    else:
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_wav = Path(tmpdir) / "raw.wav"
            sf.write(str(raw_wav), full_audio, sample_rate)
            if args.no_master:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(raw_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)],
                    check=True,
                    capture_output=True,
                )
            else:
                master_with_ffmpeg(raw_wav, out_path)

    words_count = 0
    if args.words_out:
        words_count = generate_words_json(out_path, Path(args.words_out).resolve())

    info = sf.info(str(out_path)) if out_path.suffix.lower() == ".wav" else None
    duration = info.duration if info else len(full_audio) / sample_rate
    print(json.dumps({
        "outputPath": str(out_path),
        "sampleRate": info.samplerate if info else sample_rate,
        "durationSeconds": round(duration, 3),
        "speechChunks": speech_chunks,
        "castsUsed": casts_used,
        "defaultVoice": base_voice,
        "mastered": not args.no_master,
        "wordsCount": words_count,
    }))


if __name__ == "__main__":
    main()

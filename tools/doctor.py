#!/usr/bin/env python3
"""doctor.py — Environment, dependency, skills, and channel safety check.

Usage:
  python tools/doctor.py
  python tools/doctor.py --online   # Also verify live YouTube OAuth channel matches channel.json
  python tools/doctor.py --json
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_PY_MODULES = [
    ("kokoro_onnx", "kokoro-onnx"),
    ("soundfile", "soundfile"),
    ("numpy", "numpy"),
    ("espeakng_loader", "espeakng-loader"),
    ("faster_whisper", "faster-whisper"),
    ("google.auth", "google-auth"),
    ("google_auth_oauthlib", "google-auth-oauthlib"),
    ("googleapiclient", "google-api-python-client"),
]

OPTIONAL_PY_MODULES = [
    ("torch", "torch (optional GPU/Chatterbox)"),
    ("chatterbox.tts", "chatterbox-tts (optional)"),
]

REQUIRED_BINS = ["python", "node", "npx", "ffmpeg", "ffprobe", "yt-dlp"]
OPTIONAL_BINS = ["git"]

BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

HYPERFRAMES_SKILLS = ["hyperframes", "hyperframes-cli", "hyperframes-registry", "media-use"]


def find_browser() -> str | None:
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for path in BROWSER_CANDIDATES:
        if Path(path).is_file():
            return path
    return None


def resolve_kokoro_dir() -> Path:
    env_dir = os.environ.get("KOKORO_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".cache" / "hyperframes" / "tts"


def discover_skills() -> dict[str, list[str]]:
    roots = {
        "workspace": ROOT / ".agents" / "skills",
        "global_agents": Path.home() / ".agents" / "skills",
        "global_claude": Path.home() / ".claude" / "skills",
    }
    found: dict[str, list[str]] = {}
    for label, p in roots.items():
        if p.is_dir():
            found[label] = sorted(d.name for d in p.iterdir() if d.is_dir() and not d.name.startswith("."))
        else:
            found[label] = []
    return found


def run_checks(online: bool = False) -> dict:
    checks: list[dict] = []

    def add(group: str, name: str, status: str, detail: str) -> None:
        checks.append({"group": group, "name": name, "status": status, "detail": detail})

    # 1. Python & channel.json
    py_ok = sys.version_info >= (3, 10)
    add("runtime", "python", "OK" if py_ok else "FAIL", f"{sys.version.split()[0]}")

    cfg_path = ROOT / "channel.json"
    cfg: dict = {}
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            studio_runner = cfg.get("studio", {}).get("runner", "claude-code")
            add(
                "config",
                "channel.json",
                "OK",
                f"{cfg.get('name', '?')} ({cfg.get('slug', '?')}) | lang={cfg.get('language', '?')} | studio={studio_runner}",
            )
        except Exception as exc:
            add("config", "channel.json", "FAIL", f"invalid JSON: {exc}")
    else:
        add("config", "channel.json", "FAIL", "missing channel.json")

    # 2. Gitignore & security hygiene
    gi = ROOT / ".gitignore"
    if gi.is_file():
        gi_text = gi.read_text(encoding="utf-8", errors="ignore")
        missing_rules = [r for r in ("auth/", ".env", "_cache_media/") if r not in gi_text]
        if missing_rules:
            add("security", ".gitignore", "WARN", f"missing entries: {', '.join(missing_rules)}")
        else:
            add("security", ".gitignore", "OK", "covers auth/, .env, _cache_media/, renders/")
    else:
        add("security", ".gitignore", "FAIL", "missing .gitignore (risk of committing auth/ or renders)")

    # 3. Python packages
    for mod, pkg in REQUIRED_PY_MODULES:
        try:
            importlib.import_module(mod)
            add("python_deps", pkg, "OK", "installed")
        except Exception as exc:
            add("python_deps", pkg, "FAIL", f"missing ({exc})")

    for mod, pkg in OPTIONAL_PY_MODULES:
        try:
            importlib.import_module(mod)
            add("python_deps", pkg, "OK", "installed")
        except Exception:
            add("python_deps", pkg, "INFO", "not installed (optional)")

    # 4. System binaries & browser
    for b in REQUIRED_BINS:
        loc = shutil.which(b)
        add("binaries", b, "OK" if loc else "FAIL", loc or "not found on PATH")
    for b in OPTIONAL_BINS:
        loc = shutil.which(b)
        add("binaries", b, "OK" if loc else "WARN", loc or "not found on PATH")

    browser = find_browser()
    add("binaries", "chrome/edge", "OK" if browser else "FAIL", browser or "not found (needed by render_thumb.py & HyperFrames)")

    # 5. Kokoro models
    kokoro_dir = resolve_kokoro_dir()
    model_file = kokoro_dir / "models" / "kokoro-v1.0.onnx"
    voices_file = kokoro_dir / "voices" / "voices-v1.0.bin"
    voice_provider = cfg.get("voice", {}).get("provider", "kokoro")
    kokoro_sev = "FAIL" if voice_provider == "kokoro" else "WARN"
    add("tts", "kokoro-model", "OK" if model_file.is_file() else kokoro_sev, str(model_file))
    add("tts", "kokoro-voices", "OK" if voices_file.is_file() else kokoro_sev, str(voices_file))

    # 6. Auth & YouTube channel lock
    cs = ROOT / "auth" / "client_secret.json"
    tok = ROOT / "auth" / "token.json"
    add("auth", "client_secret.json", "OK" if cs.is_file() else "WARN", str(cs) if cs.is_file() else "missing (required for YouTube OAuth)")
    if tok.is_file():
        try:
            tdata = json.loads(tok.read_text(encoding="utf-8"))
            scopes = tdata.get("scopes") or []
            has_ana = any("yt-analytics" in s for s in scopes)
            add("auth", "token.json", "OK" if has_ana else "WARN", f"present (analytics_scope={'yes' if has_ana else 'missing'})")
        except Exception as exc:
            add("auth", "token.json", "FAIL", f"unreadable JSON: {exc}")
    else:
        add("auth", "token.json", "WARN", "missing (run: python tools/yt_upload.py --auth)")

    if online and tok.is_file():
        try:
            sys.path.insert(0, str(ROOT / "tools"))
            import yt_upload  # noqa: E402
            from googleapiclient.discovery import build  # noqa: E402

            creds = yt_upload.get_credentials(cs, tok)
            yt = build("youtube", "v3", credentials=creds)
            resp = yt.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items", [])
            if not items:
                add("auth", "youtube_live_channel", "FAIL", "token authenticated but no YouTube channel found")
            else:
                live_id = items[0]["id"]
                live_title = items[0]["snippet"]["title"]
                cfg_id = (cfg.get("youtube") or {}).get("channelId", "").strip()
                if cfg_id and cfg_id != live_id:
                    add("auth", "youtube_live_channel", "FAIL", f"CHANNEL MISMATCH: token={live_title} ({live_id}) != channel.json ({cfg_id})")
                else:
                    add("auth", "youtube_live_channel", "OK", f"{live_title} ({live_id})")
        except Exception as exc:
            add("auth", "youtube_live_channel", "WARN", f"online check failed: {exc}")

    # 7. Skills availability
    skills = discover_skills()
    all_installed = set(skills["workspace"]) | set(skills["global_agents"]) | set(skills["global_claude"])
    missing_hf = [s for s in HYPERFRAMES_SKILLS if s not in all_installed]
    add(
        "skills",
        "hyperframes-skills",
        "OK" if not missing_hf else "WARN",
        f"workspace={len(skills['workspace'])}, global_agents={len(skills['global_agents'])}, global_claude={len(skills['global_claude'])}"
        + (f" | missing: {', '.join(missing_hf)}" if missing_hf else ""),
    )

    fails = sum(1 for c in checks if c["status"] == "FAIL")
    warns = sum(1 for c in checks if c["status"] == "WARN")
    return {"root": str(ROOT), "ok": fails == 0, "fails": fails, "warns": warns, "checks": checks, "skills": skills}


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify local environment, dependencies, auth, and skills.")
    ap.add_argument("--online", action="store_true", help="Verify live YouTube channel against channel.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run_checks(online=args.online)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["ok"] else 1

    print(f"=== DOCTOR: {res['root']} ===")
    for c in res["checks"]:
        print(f"[{c['status']:4s}] {c['group']:11s} | {c['name']:22s} | {c['detail']}")
    print(f"\nSummary: {res['fails']} FAIL(s), {res['warns']} WARN(s)")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

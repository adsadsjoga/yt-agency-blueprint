#!/usr/bin/env python3
r"""inspect_legacy.py — Lightweight inventory of an existing creator folder (_import/ or custom path).

Summarizes skills, scripts, video projects, analytics CSVs, prompts, and workflow clues
without loading heavy binaries into agent context.

Usage:
  python tools/inspect_legacy.py
  python tools/inspect_legacy.py --path C:\caminho\antigo --json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".hyperframes", ".venv", "venv", ".transcode-cache", ".waveform-cache", "_blueprint_dist"}

TOOL_MARKERS = {
    "hyperframes": ("hyperframes.json", "hyperframes"),
    "ffmpeg": ("ffmpeg",),
    "kokoro": ("kokoro", "am_puck", "kokoro_onnx"),
    "elevenlabs": ("elevenlabs", "eleven_multilingual"),
    "chatterbox": ("chatterbox",),
    "capcut": ("capcut", "draft_content.json"),
    "premiere": (".prproj", "premiere"),
    "davinci_resolve": (".drp", "resolve"),
    "remotion": ("remotion", "@remotion"),
    "gsap": ("gsap",),
    "threejs": ("three.min.js", "three.module.js", "THREE."),
    "dashboard": ("dashboard", "streamlit", "gradio", "flask", "fastapi", "http.server"),
    "publisher": ("yt_upload", "youtube.videos", "tiktok_upload", "x_post", "upload"),
}


def _parse_skill_frontmatter(skill_md: Path) -> dict:
    txt = skill_md.read_text(encoding="utf-8", errors="ignore")
    name = skill_md.parent.name
    desc = ""
    if txt.startswith("---"):
        m = re.match(r"^---\s*\n(.*?)\n---", txt, re.S)
        if m:
            block = m.group(1)
            mn = re.search(r"^name:\s*(.+)$", block, re.M)
            md = re.search(r"^description:\s*>?-?\s*(.+)$", block, re.M)
            if mn:
                name = mn.group(1).strip().strip('"\'')
            if md:
                desc = md.group(1).strip().strip('"\'')
    return {"folder": skill_md.parent.name, "name": name, "description": desc[:180], "path": str(skill_md)}


def _inspect_csv(csv_path: Path) -> dict:
    info = {"file": str(csv_path), "headers": [], "rows": 0, "looksLikeYouTubeStudio": False}
    try:
        with csv_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.reader(fh)
            headers = next(reader, [])
            info["headers"] = headers[:20]
            rows = 0
            for _ in reader:
                rows += 1
                if rows >= 5000:
                    break
            info["rows"] = rows
            joined = " ".join(h.lower() for h in headers)
            yt_signals = ("impressions", "ctr", "click-through", "watch time", "average view", "views", "impressões", "taxa de cliques")
            info["looksLikeYouTubeStudio"] = sum(1 for k in yt_signals if k in joined) >= 2
    except Exception as exc:
        info["error"] = str(exc)
    return info


def scan_folder(target: Path) -> dict:
    if not target.exists():
        return {"exists": False, "target": str(target), "error": "directory not found"}

    ext_counts: Counter[str] = Counter()
    ext_bytes: Counter[str] = Counter()
    skills_found: list[dict] = []
    csv_reports: list[dict] = []
    scripts_found: list[str] = []
    docs_found: list[str] = []
    video_files: list[dict] = []
    image_count = 0
    dashboards_found: list[str] = []
    detected_tools: set[str] = set()
    auth_files: list[str] = []

    total_files = 0
    for p in target.rglob("*"):
        try:
            rel_parts = p.relative_to(target).parts
        except ValueError:
            continue
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if not p.is_file():
            continue

        total_files += 1
        ext = p.suffix.lower() or "(no-ext)"
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        ext_counts[ext] += 1
        ext_bytes[ext] += size

        rel = p.relative_to(target).as_posix()
        low_rel = rel.lower()

        if p.name.upper() == "SKILL.MD" and ".agents" in low_rel:
            skills_found.append(_parse_skill_frontmatter(p))
        elif ext == ".csv":
            csv_reports.append(_inspect_csv(p))
        elif p.name in ("client_secret.json", "token.json", ".env"):
            auth_files.append(rel)
        elif ext in (".mp4", ".mov", ".mkv") and len(video_files) < 60:
            video_files.append({"file": rel, "mb": round(size / 1e6, 1)})
        elif ext in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
            image_count += 1
        elif ext in (".py", ".ps1", ".bat", ".sh") and len(scripts_found) < 80:
            scripts_found.append(rel)
            if any(k in low_rel for k in ("dashboard", "panel", "ui", "app.py", "server.py")):
                dashboards_found.append(rel)
        elif p.name in ("AGENTS.md", "CLAUDE.md", "README.md", "CHANNEL_CHARTER.md") or ("script" in p.name.lower() and ext in (".txt", ".md")):
            if len(docs_found) < 80:
                docs_found.append(rel)

        # Quick lightweight tool detection on small text/config files
        for tool, markers in TOOL_MARKERS.items():
            if any(m in low_rel for m in markers):
                detected_tools.add(tool)
        if ext in (".json", ".py", ".md", ".html") and size < 200_000:
            try:
                sample = p.read_text(encoding="utf-8", errors="ignore")[:4000].lower()
                for tool, markers in TOOL_MARKERS.items():
                    if any(m.lower() in sample for m in markers):
                        detected_tools.add(tool)
            except OSError:
                pass

    return {
        "exists": True,
        "target": str(target),
        "totalFiles": total_files,
        "totalMb": round(sum(ext_bytes.values()) / 1e6, 1),
        "topExtensions": [{"ext": k, "count": c, "mb": round(ext_bytes[k] / 1e6, 1)} for k, c in ext_counts.most_common(15)],
        "detectedTools": sorted(detected_tools),
        "existingSkills": skills_found,
        "csvAnalytics": csv_reports,
        "sampleDocsAndScripts": docs_found[:30],
        "automationScripts": scripts_found[:30],
        "dashboardsFound": dashboards_found[:15],
        "imageFilesCount": image_count,
        "sampleVideos": video_files[:30],
        "authOrEnvFiles": auth_files,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect an existing creator project folder for onboarding.")
    ap.add_argument("--path", type=Path, default=ROOT / "_import", help="Folder to inspect (default: _import/)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = scan_folder(args.path.resolve())
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("exists") else 1

    if not res.get("exists"):
        print(f"Pasta não encontrada: {res['target']}")
        return 1

    print(f"=== LEGACY / EXISTING PROJECT SCAN: {res['target']} ===")
    print(f"Arquivos: {res['totalFiles']} ({res['totalMb']} MB)")
    print("Ferramentas detectadas:", ", ".join(res["detectedTools"]) or "(nenhuma específica)")
    print(f"Skills existentes encontradas ({len(res['existingSkills'])}):")
    for s in res["existingSkills"]:
        print(f"  - {s['name']} ({s['folder']}): {s['description']}")
    print(f"CSVs encontrados ({len(res['csvAnalytics'])}):")
    for c in res["csvAnalytics"]:
        tag = "[YOUTUBE STUDIO]" if c.get("looksLikeYouTubeStudio") else "[CSV]"
        print(f"  - {tag} {c['file']} ({c['rows']} linhas) | cols: {', '.join(c['headers'][:6])}")
    if res["authOrEnvFiles"]:
        print("ATENÇÃO — credenciais detectadas:", ", ".join(res["authOrEnvFiles"]))
    print(f"Docs/roteiros amostra: {', '.join(res['sampleDocsAndScripts'][:12]) or '(nenhum)'}")
    print(f"Imagens encontradas: {res['imageFilesCount']} | Dashboards: {', '.join(res['dashboardsFound']) or '(nenhum)'}")
    print(f"Vídeos amostra ({len(res['sampleVideos'])}): {', '.join(v['file'] for v in res['sampleVideos'][:8]) or '(nenhum)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

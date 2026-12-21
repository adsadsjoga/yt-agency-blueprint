#!/usr/bin/env python3
"""audit_state.py — Deterministic governance, sync, and security audit.

Cross-checks disk reality (episodes/, renders/, words.json) against ops/ docs,
HANDOFF.md, youtube_sync.json, social_queue.json, and security boundaries.

Usage:
  python tools/audit_state.py
  python tools/audit_state.py --json
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPISODES_DIR = ROOT / "episodes"
OPS_DIR = ROOT / "ops"
SKIP_NAMES = {"_TEMPLATE", "_kit", "_bgm_samples", "_templates", "node_modules", "__pycache__"}


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def discover_episode_dirs() -> list[tuple[str, Path]]:
    """Return (rel_path_from_episodes, Path) for all real episodes and shorts."""
    found: list[tuple[str, Path]] = []
    if not EPISODES_DIR.is_dir():
        return found

    for root_dir in sorted(EPISODES_DIR.rglob("*")):
        if not root_dir.is_dir():
            continue
        if any(part.startswith(".") or part in SKIP_NAMES for part in root_dir.relative_to(EPISODES_DIR).parts):
            continue
        is_ep = (root_dir / "assets").is_dir() or (root_dir / "index.html").is_file() or (root_dir / "SPEC.md").is_file()
        if not is_ep:
            continue
        rel = root_dir.relative_to(EPISODES_DIR).as_posix()
        # Avoid treating nested helper folders inside an episode as separate episodes (except '/short')
        parent_rel = root_dir.parent.relative_to(EPISODES_DIR).as_posix() if root_dir.parent != EPISODES_DIR else ""
        if parent_rel and any(r == parent_rel for r, _ in found) and root_dir.name != "short":
            continue
        found.append((rel, root_dir))
    return found


def _find_latest_final_mp4(proj: Path) -> Path | None:
    renders = sorted((proj / "renders").glob("*_final.mp4"), key=lambda p: p.stat().st_mtime, reverse=True) if (proj / "renders").is_dir() else []
    if renders:
        return renders[0]
    delivery = sorted((proj / "delivery").glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True) if (proj / "delivery").is_dir() else []
    return delivery[0] if delivery else None


def run_audit() -> dict:
    findings: list[dict] = []

    def flag(severity: str, area: str, message: str, target: str = "") -> None:
        findings.append({"severity": severity, "area": area, "target": target, "message": message})

    cfg = _read_json(ROOT / "channel.json", {})
    if not cfg:
        flag("ERROR", "config", "channel.json missing or unreadable JSON", "channel.json")

    # 1. Security checks
    gi = ROOT / ".gitignore"
    if not gi.is_file():
        flag("ERROR", "security", ".gitignore missing — auth/, .env, and heavy renders are unprotected", ".gitignore")
    else:
        gi_txt = gi.read_text(encoding="utf-8", errors="ignore")
        for req in ("auth/", ".env", "_cache_media/"):
            if req not in gi_txt:
                flag("WARN", "security", f".gitignore does not list '{req}'", ".gitignore")

    cache_media = ROOT / "_cache_media"
    if cache_media.is_dir():
        cached_files = [p for p in cache_media.rglob("*") if p.is_file()]
        total_mb = sum(p.stat().st_size for p in cached_files) / 1e6
        if cached_files:
            flag("WARN", "hygiene", f"_cache_media/ holds {len(cached_files)} temp file(s) ({total_mb:.1f} MB) — clean after teardown", "_cache_media")

    # 2. YouTube channel lock & youtube_sync.json
    yt_sync = _read_json(OPS_DIR / "youtube_sync.json", {})
    cfg_chid = (cfg.get("youtube") or {}).get("channelId", "").strip()
    sync_chid = (yt_sync.get("channel") or {}).get("id", "").strip()
    if cfg_chid and sync_chid and cfg_chid != sync_chid:
        flag("ERROR", "security", f"Channel ID mismatch: channel.json={cfg_chid} vs ops/youtube_sync.json={sync_chid}", "ops/youtube_sync.json")

    videos = yt_sync.get("videos", [])
    unmapped = [v.get("id") for v in videos if not v.get("episodeSlug")]
    if unmapped:
        flag("WARN", "sync", f"{len(unmapped)} YouTube video(s) in ops/youtube_sync.json have episodeSlug=null (re-run yt_sync.py)", "ops/youtube_sync.json")

    # 3. Disk state of episodes/
    episodes = discover_episode_dirs()
    ep_map = {rel: p for rel, p in episodes}
    stale_renders: list[str] = []
    missing_words: list[str] = []
    ready_mp4s: set[str] = set()

    for rel, proj in episodes:
        assets = proj / "assets"
        has_voice = any((assets / p).is_file() for p in ("narration.wav", "narration.mp3", "voice/narration.wav", "voice/narration.mp3"))
        has_words = any((assets / p).is_file() for p in ("words.json", "script-words.json", "voice/words.json"))
        if has_voice and not has_words:
            missing_words.append(rel)
            flag("WARN", "disk", "Narration audio present without words.json / script-words.json", f"episodes/{rel}")

        mp4 = _find_latest_final_mp4(proj)
        if mp4 and mp4.is_file() and mp4.stat().st_size > 100_000:
            mp4_mtime = mp4.stat().st_mtime
            sources = [proj / "index.html", proj / "assets/audio/bgm.wav"]
            for sub in ("compositions", "scenes"):
                if (proj / sub).is_dir():
                    sources.extend((proj / sub).glob("*.html"))
            if any(s.is_file() and s.stat().st_mtime > mp4_mtime for s in sources):
                stale_renders.append(rel)
                flag("WARN", "render", f"HTML/audio edited after {mp4.name} — needs re-render", f"episodes/{rel}")
            else:
                ready_mp4s.add(rel)

    # 4. Cross-check ops/CALENDAR.md vs disk
    cal_path = OPS_DIR / "CALENDAR.md"
    if cal_path.is_file():
        cal_lines = cal_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for idx, line in enumerate(cal_lines, 1):
            m_ep = re.search(r"episodes/([a-zA-Z0-9_/-]+)", line)
            if not m_ep:
                continue
            rel = m_ep.group(1).strip("/")
            proj = ep_map.get(rel)
            if proj is None:
                continue
            low = line.lower()
            if "falta gerar words.json" in low or "sem words.json" in low:
                if any((proj / "assets" / w).is_file() for w in ("words.json", "script-words.json")):
                    flag("WARN", "sync", f"CALENDAR.md:L{idx} says words.json is missing for '{rel}', but it exists on disk", "ops/CALENDAR.md")
            if line.startswith("|") and ("PRONTO" in line.upper() and "CLAUDE" not in line.upper() and "ROTEIRO" not in line.upper()):
                if rel not in ready_mp4s and rel not in stale_renders:
                    flag("WARN", "sync", f"CALENDAR.md:L{idx} marks '{rel}' ready, but no final MP4 found on disk", "ops/CALENDAR.md")
                elif rel in stale_renders:
                    flag("WARN", "sync", f"CALENDAR.md:L{idx} marks '{rel}' ready, but MP4 on disk is older than HTML/audio", "ops/CALENDAR.md")

    # 5. Cross-check ops/social_queue.json
    sq_path = OPS_DIR / "social_queue.json"
    sq = _read_json(sq_path, {})
    now = datetime.now(timezone.utc)
    blocked_cnt = 0
    overdue_cnt = 0
    for it in sq.get("items", []):
        st = it.get("status", "")
        if st == "blocked_auth":
            blocked_cnt += 1
        asset_rel = it.get("assetPath")
        if asset_rel and not (ROOT / asset_rel).exists():
            flag("WARN", "queue", f"social_queue item '{it.get('id')}' points to missing file: {asset_rel}", "ops/social_queue.json")
        sched = it.get("scheduledFor")
        if sched and st in ("draft", "scheduled"):
            try:
                dt = datetime.fromisoformat(sched[:-1] + "+00:00" if sched.endswith("Z") else sched)
                if dt < now:
                    overdue_cnt += 1
            except ValueError:
                pass
    if blocked_cnt:
        flag("INFO", "queue", f"{blocked_cnt} item(ns) in ops/social_queue.json blocked_auth (pending TikTok/X .env auth)", "ops/social_queue.json")
    if overdue_cnt:
        flag("WARN", "queue", f"{overdue_cnt} scheduled/draft item(ns) in ops/social_queue.json have past scheduledFor timestamps", "ops/social_queue.json")

    errors = sum(1 for f in findings if f["severity"] == "ERROR")
    warns = sum(1 for f in findings if f["severity"] == "WARN")
    return {
        "checkedAt": now.isoformat(),
        "episodesDiscovered": len(episodes),
        "readyFinalMp4s": len(ready_mp4s),
        "staleRenders": stale_renders,
        "missingWords": missing_words,
        "errors": errors,
        "warnings": warns,
        "findings": findings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit disk, docs, sync, and security invariants.")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="Exit 1 on warnings as well as errors")
    args = ap.parse_args()

    res = run_audit()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"=== AUDIT STATE ({res['episodesDiscovered']} episode(s) | {res['readyFinalMp4s']} fresh *_final.mp4) ===")
        for f in res["findings"]:
            tgt = f" [{f['target']}]" if f["target"] else ""
            print(f"[{f['severity']:5s}] {f['area']:8s}{tgt}: {f['message']}")
        if not res["findings"]:
            print("[OK   ] Clean — disk, ops docs, and security checks aligned.")
        print(f"\nSummary: {res['errors']} ERROR(s), {res['warnings']} WARN(s)")

    if res["errors"] > 0 or (args.strict and res["warnings"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

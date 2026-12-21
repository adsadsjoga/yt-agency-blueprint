#!/usr/bin/env python3
"""dashboard.py — Unified local dashboard for My YouTube Channel.

Shows:
1. Weekly editorial calendar (ops/CALENDAR.md)
2. Episode production pipeline across all playlists (episodes/)
3. Scheduled & published YouTube videos (ops/youtube_sync.json) + live render status

Run: python tools/dashboard.py -> http://127.0.0.1:8213
"""
from __future__ import annotations

import glob
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
EPISODES_DIR = ROOT / "episodes"
BRAND_DIR = ROOT / "brand"
OPS_DIR = ROOT / "ops"
_CFG_INIT = json.loads((ROOT / "channel.json").read_text(encoding="utf-8")) if (ROOT / "channel.json").is_file() else {}
PORT = int((_CFG_INIT.get("ports") or {}).get("dashboard", 8213))
RENDER_QUEUE_PORT = int((_CFG_INIT.get("ports") or {}).get("renderQueue", 8212))

SKIP_DIR_PREFIXES = (".", "_", "node_modules")
_STATE_CACHE: dict = {"ts": 0.0, "data": None}


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def active_render() -> dict | None:
    lock = Path.home() / ".cache" / "hyperframes" / "locks" / "render.lock"
    if not lock.is_file():
        return None
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    frames = 0
    mb = 0.0
    for d in glob.glob(tempfile.gettempdir() + "/hf-render-*"):
        try:
            owner = json.loads(Path(d, "owner.json").read_text(encoding="utf-8"))
            if owner.get("pid") != data.get("pid"):
                continue
            cap = Path(d, "captured-frames")
            if cap.is_dir():
                frames = len(os.listdir(cap))
            vo = Path(d, "video-only.mp4")
            if vo.is_file():
                mb = vo.stat().st_size / 1e6
        except (OSError, ValueError):
            pass
    started_ms = data.get("startedAt", 0)
    elapsed = max(0.0, time.time() - started_ms / 1000) if started_ms else 0.0
    return {
        "project": os.path.normcase(os.path.normpath(data.get("project", ""))),
        "frames": frames,
        "mb": round(mb, 1),
        "elapsedMin": round(elapsed / 60, 1),
    }


def parse_calendar() -> tuple[list[dict], list[dict], list[str]]:
    """Parse weekly tables and backlist items from ops/CALENDAR.md."""
    cal_path = OPS_DIR / "CALENDAR.md"
    if not cal_path.is_file():
        return [], [], []
    lines = cal_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    slots: list[dict] = []
    weeks_map: dict[str, dict] = {}
    next_up: list[str] = []
    in_next = False
    cur_week_id = "semana-1"
    cur_week_label = "Semana 1"

    for line in lines:
        sline = line.strip()
        if sline.startswith("### Backlist") or (sline.startswith("### Fila Seguinte") and "Semana" not in sline) or re.match(r"^\d+\.\s+\*\*Semana\s+4", sline):
            in_next = True
            continue
        if in_next:
            if sline.startswith("- "):
                next_up.append(sline[2:].replace("**", "").replace("`", ""))
            elif sline.startswith("#"):
                in_next = False
            continue

        is_wk_hdr = (
            (sline.startswith("#") and "Semana " in sline and "& Semana" not in sline)
            or (bool(re.match(r"^\d+\.\s+\*\*Semana\s+\d+", sline)) and "Longo " not in sline)
        )
        if is_wk_hdr:
            m_wk = re.search(r"Semana\s+(\d+)\s*(?:[·—–-]\s*)?(?:Grade Completa\s*)?\(?([^)]*)\)?", sline)
            if m_wk:
                in_next = False
                wk_num = m_wk.group(1)
                wk_dates = re.sub(r"\s*com Checagem.*$", "", m_wk.group(2).replace("`", "").replace(", Revisada", "")).strip()
                wk_dates = re.sub(r"\s*—.*$", "", wk_dates).strip()
                cur_week_id = f"semana-{wk_num}"
                cur_week_label = f"Semana {wk_num}" + (f" ({wk_dates})" if wk_dates else "")
                if cur_week_id not in weeks_map:
                    weeks_map[cur_week_id] = {"id": cur_week_id, "label": cur_week_label, "count": 0}
                continue

        if not line.startswith("|") or sline.startswith("| :---") or sline.startswith("| Data"):
            continue
        cols = [c.strip() for c in line.split("|")[1:-1]]
        if len(cols) < 6:
            continue

        clean = [c.replace("**", "").replace("*", "").replace("`", "").strip() for c in cols]
        if len(clean) >= 7:
            time_us, time_local, kind_col, title_col, status_col = clean[2], clean[3], clean[4], clean[5], clean[6]
        else:
            t_parts = [t.strip() for t in clean[2].split("/", 1)]
            time_us = t_parts[0]
            time_local = t_parts[1] if len(t_parts) > 1 else clean[2]
            kind_col, title_col, status_col = clean[3], clean[4], clean[5]

        m_path = re.search(r"episodes/([a-zA-Z0-9_/-]+)", title_col)
        rel_path = m_path.group(1).strip("/") if m_path else ""
        yt_ids = re.findall(r"\b([A-Za-z0-9_-]{11})\b", status_col)

        st_upper = status_col.upper()
        if "RE-RENDERIZANDO" in st_upper or "RENDERIZANDO" in st_upper:
            badge = "in_progress"
        elif "RE-RENDER" in st_upper or "RE-UPLOAD" in st_upper:
            badge = "re_upload"
        elif "PUBLICADO" in st_upper:
            badge = "published"
        elif "AGENDADO" in st_upper:
            badge = "scheduled"
        elif "PRONTO" in st_upper and "CLAUDE" not in st_upper and "ROTEIRO" not in st_upper:
            badge = "ready"
        elif "PASSED" in st_upper or "PREFLIGHT" in st_upper:
            badge = "preflight_ok"
        else:
            badge = "in_progress"

        if cur_week_id not in weeks_map:
            weeks_map[cur_week_id] = {"id": cur_week_id, "label": cur_week_label, "count": 0}
        weeks_map[cur_week_id]["count"] += 1

        slots.append(
            {
                "order": len(slots) + 1,
                "week": cur_week_id,
                "weekLabel": cur_week_label,
                "date": clean[0],
                "day": clean[1],
                "isToday": "Hoje" in clean[1],
                "timeUs": time_us,
                "timeLocal": time_local,
                "kind": kind_col,
                "titleCell": title_col,
                "episodePath": rel_path,
                "statusText": status_col,
                "badge": badge,
                "ytIds": yt_ids,
            }
        )
    return slots, [w for w in weeks_map.values() if w["count"] > 0], next_up


def _has_any_file(folder: Path, patterns: tuple[str, ...]) -> bool:
    for pat in patterns:
        if any(folder.glob(pat)):
            return True
    return False


def _find_final_mp4(proj: Path) -> Path | None:
    renders = sorted(
        (proj / "renders").glob("*_final.mp4"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ) if (proj / "renders").is_dir() else []
    if renders:
        return renders[0]
    delivery = sorted(
        (proj / "delivery").glob("*.mp4"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ) if (proj / "delivery").is_dir() else []
    return delivery[0] if delivery else None


def _episode_dirs() -> list[tuple[str, str, Path]]:
    """Return (series, rel_path, Path) for all real episode folders."""
    items: list[tuple[str, str, Path]] = []
    if not EPISODES_DIR.is_dir():
        return items

    for series_dir in sorted(EPISODES_DIR.iterdir()):
        if not series_dir.is_dir() or series_dir.name.startswith(SKIP_DIR_PREFIXES):
            continue
        series = series_dir.name
        for ep_dir in sorted(series_dir.iterdir()):
            if not ep_dir.is_dir() or ep_dir.name.startswith(SKIP_DIR_PREFIXES):
                continue
            rel = ep_dir.relative_to(EPISODES_DIR).as_posix()
            items.append((series, rel, ep_dir))
            short_sub = ep_dir / "short"
            if short_sub.is_dir():
                items.append((series, short_sub.relative_to(EPISODES_DIR).as_posix(), short_sub))
    return items


def _trim_word(text: str, limit: int = 280) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or clean[:limit]) + "…"


def _find_local_thumb_url(proj: Path, rel: str, is_short: bool) -> str | None:
    """Return /media/... URL for local cover/thumb to avoid YouTube hqdefault 4:3 letterboxing."""
    candidates = (
        ("cover.png", "cover.jpg", "short-cover.png", "short-cover.jpg", "thumb-a.png")
        if is_short
        else ("thumb-a.png", "thumb-a.jpg", "thumb.png", "thumb.jpg", "cover.png")
    )
    for name in candidates:
        fp = proj / name
        if fp.is_file():
            return f"/media/{rel}/{name}"
    return None


def _extract_episode_alerts(proj: Path, cal: dict | None) -> tuple[list[str], list[str]]:
    """Split explicit publishing blockers/fact-errors (alerts) from informational notes (reviewNotes)."""
    alerts: list[str] = []
    notes: list[str] = []
    if cal:
        st = (cal.get("statusText") or "").strip()
        if re.search(r"\bRETIDO\b|erros?\s+de\s+fato|DO\s+NOT\s+UPLOAD|⚠️", st, re.IGNORECASE):
            alerts.append(f"Calendário: {_trim_word(st, 280)}")
    review = proj / "REVIEW.md"
    if review.is_file():
        in_sec = False
        crit_re = re.compile(
            r"is\s+wrong|do\s+not\s+post|do\s+not\s+upload|must\s+be\s+published|erro\s+de\s+fato|blocker|white\s+dwarf",
            re.IGNORECASE,
        )
        for line in review.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("## "):
                in_sec = bool(re.match(r"^##\s+(?:Decide before publishing|Blockers?\s+for\s+publishing)\b", s, re.IGNORECASE))
                continue
            if in_sec and s.startswith("- "):
                cleaned = s[2:].replace("**", "").strip()
                if not cleaned:
                    continue
                msg = f"REVIEW: {_trim_word(cleaned, 280)}"
                if crit_re.search(cleaned):
                    if len(alerts) < 5:
                        alerts.append(msg)
                else:
                    if len(notes) < 5:
                        notes.append(msg)
    return alerts, notes


def build_pipeline(cal_slots: list[dict], yt_videos: list[dict], act_render: dict | None) -> list[dict]:
    cal_by_path = {s["episodePath"]: s for s in cal_slots if s["episodePath"]}
    yt_by_id = {v["id"]: v for v in yt_videos if v.get("id")}
    yt_by_slug = {v["episodeSlug"]: v for v in yt_videos if v.get("episodeSlug")}

    pipeline: list[dict] = []
    for series, rel, proj in _episode_dirs():
        has_script = _has_any_file(proj, ("script.txt", "assets/script.txt", "EPISODE_BRIEF.md", "narration.json", "SPEC.md"))
        has_audio = _has_any_file(proj, ("narration.json", "assets/narration.wav", "assets/words.json", "assets/script-words.json", "assets/audio/*.wav", "audio/*.wav"))
        has_images = _has_any_file(proj, ("assets/images/*", "s*.jpg", "s*.png", "thumb*.png", "thumb*.jpg"))
        has_html = (proj / "index.html").is_file()
        mp4 = _find_final_mp4(proj)
        has_mp4 = mp4 is not None and mp4.is_file() and mp4.stat().st_size > 100_000

        mp4_stale = False
        if has_mp4 and mp4 is not None:
            mp4_mtime = mp4.stat().st_mtime
            stale_candidates = [proj / "index.html", proj / "assets/audio/bgm.wav"]
            for sub in ("compositions", "scenes"):
                if (proj / sub).is_dir():
                    stale_candidates.extend((proj / sub).glob("*.html"))
            mp4_stale = any(
                p.is_file() and p.stat().st_mtime > mp4_mtime
                for p in stale_candidates
            )

        has_active_tx = (
            (proj / "renders").is_dir()
            and any(
                (time.time() - p.stat().st_mtime) < 600
                for p in (proj / "renders").glob("*.hf-transaction-*")
            )
        )
        is_rendering = bool(
            (act_render and os.path.normcase(os.path.normpath(str(proj))) == act_render["project"])
            or has_active_tx
        )

        cal = cal_by_path.get(rel)
        yt_match = yt_by_slug.get(rel) or yt_by_slug.get(proj.name)
        if not yt_match and cal:
            for yid in cal.get("ytIds", []):
                cand = yt_by_id.get(yid)
                if cand and (not cand.get("episodeSlug") or cand.get("episodeSlug") in (rel, proj.name)):
                    yt_match = cand
                    break

        if yt_match:
            priv = yt_match.get("privacyStatus")
            pub_at = yt_match.get("publishAt")
            if cal and cal["badge"] == "re_upload":
                stage = "re_render"
                stage_label = "Re-render / Re-upload YT"
            elif priv == "public":
                stage = "published"
                stage_label = "Publicado no YT"
            elif pub_at:
                stage = "scheduled"
                stage_label = "Agendado no YT"
            else:
                stage = "uploaded_private"
                stage_label = "Privado no YT"
        elif is_rendering:
            stage = "rendering"
            stage_label = "Renderizando agora"
        elif mp4_stale or (cal and cal["badge"] == "re_upload"):
            stage = "re_render"
            stage_label = "Re-render pendente"
        elif has_mp4:
            stage = "ready_upload"
            stage_label = "MP4 pronto p/ agendar"
        elif has_html:
            stage = "in_html"
            stage_label = "Montagem Claude / HTML"
        elif has_audio or has_script:
            stage = "pre_prod"
            stage_label = "Pré-produção (Roteiro/Áudio)"
        elif has_images:
            stage = "images_only"
            stage_label = "Só imagens / pauta"
        else:
            stage = "empty"
            stage_label = "Pasta inicial"

        is_short = series == "shorts" or rel.endswith("/short") or series == "standalone"
        alerts, review_notes = _extract_episode_alerts(proj, cal)
        local_thumb = _find_local_thumb_url(proj, rel, is_short)
        pipeline.append(
            {
                "series": series,
                "path": rel,
                "name": proj.name,
                "isShort": is_short,
                "localThumbUrl": local_thumb,
                "alerts": alerts,
                "reviewNotes": review_notes,
                "steps": {
                    "script": has_script,
                    "audio": has_audio,
                    "images": has_images,
                    "html": has_html,
                    "mp4": has_mp4 and not mp4_stale,
                    "youtube": bool(yt_match),
                },
                "mp4Name": mp4.name if has_mp4 and mp4 else None,
                "mp4Stale": mp4_stale,
                "isRendering": is_rendering,
                "stage": stage,
                "stageLabel": stage_label,
                "calendar": {
                    "date": cal["date"],
                    "timeLocal": cal["timeLocal"],
                    "kind": cal["kind"],
                } if cal else None,
                "youtube": {
                    "id": yt_match["id"],
                    "title": yt_match.get("title"),
                    "privacyStatus": yt_match.get("privacyStatus"),
                    "publishAt": yt_match.get("publishAt"),
                    "url": yt_match.get("url"),
                } if yt_match else None,
            }
        )

    priority = {
        "rendering": 0,
        "re_render": 1,
        "ready_upload": 2,
        "scheduled": 3,
        "uploaded_private": 4,
        "in_html": 5,
        "pre_prod": 6,
        "images_only": 7,
        "published": 8,
        "empty": 9,
    }
    pipeline.sort(key=lambda x: (priority.get(x["stage"], 99), x["series"], x["path"]))
    return pipeline


def _build_playlist_prefixes(channel_cfg: dict) -> dict[str, str]:
    prefixes: dict[str, str] = {}
    for pl in channel_cfg.get("playlists", []):
        if pl in ("shorts", "standalone"):
            continue
        parts = [w for w in pl.split("-") if w]
        if len(parts) >= 2:
            abbr = "".join(w[0] for w in parts) + "/"
            prefixes.setdefault(abbr, pl + "/")
    return prefixes


def _expand_long_alias(raw: str, known_paths: set[str], prefixes: dict[str, str]) -> str | None:
    """Resolve short aliases like 'ca/ep02', 'pe/ep06', or 'ep-02-falcon-heavy' to episode rel paths."""
    val = (raw or "").strip().strip("`.,;:)(")
    if not val:
        return None
    if val in known_paths:
        return val
    for short_p, full_p in prefixes.items():
        if val.startswith(short_p):
            cand = full_p + val[len(short_p):]
            if cand in known_paths:
                return cand
    for kp in known_paths:
        if kp.endswith("/" + val):
            return kp
    return None


def build_related_checklist(
    cal_slots: list[dict],
    pipeline: list[dict],
    yt_videos: list[dict],
    sq_items: list[dict],
    prefixes: dict[str, str] | None = None,
) -> list[dict]:
    """Track Shorts Tipo 3 (bridge) -> Long Related Video status."""
    known_paths = {p["path"] for p in pipeline}
    pipe_by_path = {p["path"]: p for p in pipeline}
    yt_by_id = {v["id"]: v for v in yt_videos if v.get("id")}
    yt_by_slug = {v["episodeSlug"]: v for v in yt_videos if v.get("episodeSlug")}
    sq_yt_by_slug = {
        it["episodeSlug"]: it
        for it in sq_items
        if it.get("platform") == "youtube" and it.get("episodeSlug")
    }
    alias_prefixes = prefixes or {}

    rows: list[dict] = []
    seen_paths: set[str] = set()
    for slot in cal_slots:
        kind_l = (slot.get("kind") or "").lower()
        status_txt = slot.get("statusText") or ""
        if "tipo 3" not in kind_l and "related video" not in status_txt.lower():
            continue
        ep_path = slot.get("episodePath")
        if not ep_path or ep_path in seen_paths:
            continue
        seen_paths.add(ep_path)

        short_yt = yt_by_slug.get(ep_path) or yt_by_slug.get(Path(ep_path).name)
        sq_it = sq_yt_by_slug.get(ep_path) or {}
        explicit_rel = (sq_it.get("relatedVideoId") or sq_it.get("relatedVideo") or "").strip()

        target_yt_id: str | None = explicit_rel or None
        target_path: str | None = None

        if not target_yt_id and isinstance(sq_it.get("note"), str):
            m_note = re.search(r"Related Video\s*->\s*([A-Za-z0-9_-]{11})", sq_it["note"], re.IGNORECASE)
            if m_note:
                target_yt_id = m_note.group(1)

        if not target_yt_id:
            m_txt = re.search(
                r"(?:Related Video\s+(?:em|ao|->)|liga(?:r)?\s+(?:ao|em)|depois\s+do)\s+([A-Za-z0-9/_-]+)",
                status_txt,
                re.IGNORECASE,
            )
            if m_txt:
                token = m_txt.group(1).strip("`.,;:)")
                if token in yt_by_id:
                    target_yt_id = token
                else:
                    target_path = _expand_long_alias(token, known_paths, alias_prefixes)
        if not target_path and not target_yt_id:
            ep_dir = EPISODES_DIR / ep_path
            if ep_dir.is_dir():
                cand = _detect_parent_long_path(ep_dir)
                if cand in known_paths:
                    target_path = cand

        if not target_path and target_yt_id and target_yt_id in yt_by_id:
            target_path = yt_by_id[target_yt_id].get("episodeSlug")
        if not target_yt_id and target_path:
            target_pipe = pipe_by_path.get(target_path) or {}
            if target_pipe.get("youtube"):
                target_yt_id = target_pipe["youtube"].get("id")

        target_yt = yt_by_id.get(target_yt_id) if target_yt_id else None
        manual_rel = _read_json(OPS_DIR / "related_links.json", {})
        is_manual_linked = bool(isinstance(manual_rel, dict) and manual_rel.get(ep_path))
        if (explicit_rel or is_manual_linked) and target_yt:
            rv_status = "linked"
            rv_label = "Ligado ✓" if is_manual_linked else "Registrado"
        elif explicit_rel or is_manual_linked:
            rv_status = "linked_waiting"
            rv_label = "Registrado (aguard. Longo)"
        elif short_yt and target_yt:
            rv_status = "pending_studio"
            rv_label = "Ligar no Studio"
        elif target_yt:
            rv_status = "pending_upload"
            rv_label = "Subir Short + ligar"
        else:
            rv_status = "waiting_long"
            rv_label = "Aguardando Longo"

        rows.append(
            {
                "date": slot.get("date") or "",
                "shortPath": ep_path,
                "shortYtId": short_yt["id"] if short_yt else None,
                "shortPrivacy": short_yt.get("privacyStatus") if short_yt else None,
                "shortPublishAt": short_yt.get("publishAt") if short_yt else None,
                "targetPath": target_path,
                "targetYtId": target_yt_id,
                "targetPrivacy": target_yt.get("privacyStatus") if target_yt else None,
                "targetPublishAt": target_yt.get("publishAt") if target_yt else None,
                "status": rv_status,
                "label": rv_label,
            }
        )
    return rows


def get_state(force: bool = False) -> dict:
    now = time.time()
    if not force and _STATE_CACHE["data"] is not None and (now - _STATE_CACHE["ts"]) < 4.0:
        return _STATE_CACHE["data"]
    channel_cfg = _read_json(ROOT / "channel.json", {})
    tasks_cfg = _read_json(OPS_DIR / "tasks.json", {})
    yt_sync = _read_json(OPS_DIR / "youtube_sync.json", {})
    social_queue = _read_json(OPS_DIR / "social_queue.json", {})
    sq_items = social_queue.get("items", []) if isinstance(social_queue, dict) else []
    yt_videos = yt_sync.get("videos", [])
    act_render = active_render()
    cal_slots, cal_weeks, next_up = parse_calendar()
    pipeline = build_pipeline(cal_slots, yt_videos, act_render)
    playlist_prefixes = _build_playlist_prefixes(channel_cfg)
    related_checklist = build_related_checklist(cal_slots, pipeline, yt_videos, sq_items, playlist_prefixes)
    tasks_list = tasks_cfg.get("tasks", []) if isinstance(tasks_cfg, dict) else []

    platform_summary: dict[str, dict] = {}
    for plat in ("youtube", "tiktok", "x"):
        plat_items = [it for it in sq_items if it.get("platform") == plat]
        status_counts: dict[str, int] = {}
        blocked_notes: list[str] = []
        for it in plat_items:
            st_key = str(it.get("status") or "unknown")
            status_counts[st_key] = status_counts.get(st_key, 0) + 1
            if st_key == "blocked_auth" and it.get("note"):
                nt = str(it.get("note"))
                if nt not in blocked_notes:
                    blocked_notes.append(nt)
        platform_summary[plat] = {
            "total": len(plat_items),
            "statuses": status_counts,
            "blockedNote": blocked_notes[0] if blocked_notes else None,
            "blockedNoteCount": len(blocked_notes),
        }

    content_alerts = sum(1 for p in pipeline if p.get("alerts"))
    open_tasks = sum(1 for t in tasks_list if t.get("status") != "done")
    counts = {
        "scheduledYt": sum(1 for v in yt_videos if v.get("publishAt")),
        "totalYt": len(yt_videos),
        "readyUpload": sum(1 for p in pipeline if p["stage"] == "ready_upload"),
        "reRender": sum(1 for p in pipeline if p["stage"] == "re_render"),
        "contentAlerts": content_alerts,
        "openTasks": open_tasks,
        "inProd": sum(1 for p in pipeline if p["stage"] in ("in_html", "pre_prod", "rendering")),
        "totalEpisodes": len(pipeline),
        "socialTotal": len(sq_items),
        "socialBlocked": sum(1 for it in sq_items if it.get("status") == "blocked_auth"),
        "relatedPending": sum(1 for r in related_checklist if r["status"] != "linked"),
    }

    result = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "localClock": time.strftime("%H:%M:%S"),
        "ports": {
            "dashboard": int((channel_cfg.get("ports") or {}).get("dashboard", PORT)),
            "renderQueue": int((channel_cfg.get("ports") or {}).get("renderQueue", RENDER_QUEUE_PORT)),
        },
        "channel": {
            "name": channel_cfg.get("name", "YouTube Channel"),
            "handle": channel_cfg.get("handle", "@Channel"),
            "playlists": channel_cfg.get("playlists", []),
            "studioRunner": (channel_cfg.get("studio") or {}).get("runner", "antigravity"),
            "voiceId": (channel_cfg.get("voice") or {}).get("voiceId", "am_puck"),
            "cadence": tasks_cfg.get("cadence_target", {"longs_per_week": 2, "shorts_per_day": 2}),
        },
        "activeRender": act_render,
        "counts": counts,
        "weeks": cal_weeks,
        "calendar": cal_slots,
        "nextUp": next_up,
        "youtube": {
            "syncedAt": yt_sync.get("syncedAt"),
            "analyticsScopeGranted": bool(yt_sync.get("analyticsScopeGranted")),
            "channel": yt_sync.get("channel", {}),
            "channelAnalytics": yt_sync.get("channelAnalytics"),
            "videos": yt_videos,
        },
        "socialQueue": {
            "updatedAt": social_queue.get("updatedAt") if isinstance(social_queue, dict) else None,
            "summary": platform_summary,
            "items": sq_items,
        },
        "relatedChecklist": related_checklist,
        "tasks": tasks_list,
        "routines": tasks_cfg.get("routines", []) if isinstance(tasks_cfg, dict) else [],
        "pipeline": pipeline,
    }
    _STATE_CACHE["ts"] = time.time()
    _STATE_CACHE["data"] = result
    return result


def _detect_parent_long_path(proj: Path) -> str | None:
    """Infer parent Long episode path from folder structure, publish.json, or SPEC text."""
    rel = proj.relative_to(EPISODES_DIR).as_posix()
    if rel.endswith("/short"):
        return rel[:-6]

    pj = proj / "publish.json"
    if pj.is_file():
        rslug = _read_json(pj, {}).get("relatedLongSlug")
        if isinstance(rslug, str) and rslug.strip():
            return rslug.strip().strip("/")

    spec = proj / "SPEC.md"
    if not spec.is_file():
        return None
    txt = spec.read_text(encoding="utf-8", errors="ignore").upper()

    cfg = _read_json(ROOT / "channel.json", {})
    series_slugs = [s for s in cfg.get("playlists", []) if s not in ("shorts", "standalone")]
    if EPISODES_DIR.is_dir():
        for d in EPISODES_DIR.iterdir():
            if d.is_dir() and not d.name.startswith((".", "_")) and d.name not in ("shorts", "standalone"):
                series_slugs.append(d.name)

    for slug in dict.fromkeys(series_slugs):
        label = slug.replace("-", " ").upper()
        if label in txt:
            m = re.search(rf"{re.escape(label)}\s*[·\-:]?\s*EPISODE\s*(\d+)", txt)
            if m:
                num = int(m.group(1))
                for pat in (f"ep{num:02d}", f"ep-{num:02d}*"):
                    matches = sorted((EPISODES_DIR / slug).glob(pat)) if (EPISODES_DIR / slug).is_dir() else []
                    if matches:
                        return matches[0].relative_to(EPISODES_DIR).as_posix()
                return f"{slug}/ep{num:02d}"
    return None


def _extract_seo_and_metrics(proj: Path, brief_text: str, review_text: str, cal: dict | None = None, rel: str = "") -> dict:
    title_a = ""
    title_b = ""
    desc = ""
    tags = []

    kit = proj / "PUBLISH_KIT.md"
    pj = proj / "publish.json"
    if pj.is_file():
        pdata = _read_json(pj, {})
        title_a = str(pdata.get("title") or "").strip()
        desc = str(pdata.get("description") or "").strip()
        if isinstance(pdata.get("tags"), list):
            tags = [str(t) for t in pdata["tags"]]
    elif not kit.is_file() and (OPS_DIR / "UPLOAD_PACKS.md").is_file() and rel:
        try:
            import yt_upload
            pack = yt_upload.parse_upload_packs(OPS_DIR / "UPLOAD_PACKS.md", rel, proj.name)
            title_a = str(pack.get("title") or "").strip()
            desc = str(pack.get("description") or "").strip()
            if isinstance(pack.get("tags"), list):
                tags = [str(t) for t in pack["tags"]]
        except Exception:
            pass

    src_txt = kit.read_text(encoding="utf-8", errors="ignore") if kit.is_file() else brief_text

    m_ta = re.search(r"(?:Title A|Primary Title|Short Title)[^\n]*?(?::\s*`([^`]+)`|\n\s*`([^`]+)`)", src_txt, re.IGNORECASE)
    if m_ta:
        title_a = (m_ta.group(1) or m_ta.group(2) or "").strip()
    if not title_a:
        m_t = re.search(r"Title[^:\n]*:\s*`([^`]+)`", src_txt, re.IGNORECASE)
        if m_t:
            title_a = m_t.group(1).strip()
    if not title_a and cal and cal.get("titleCell"):
        title_a = re.sub(r"\s*\(episodes/[^)]+\)\s*", "", cal["titleCell"]).strip()
    if not title_a:
        m_spec_t = re.search(r"^#\s*(?:SPEC|Episode Brief)\s*[—–-]\s*(.+)$", src_txt, re.MULTILINE | re.IGNORECASE)
        if m_spec_t:
            title_a = m_spec_t.group(1).replace("`", "").strip()

    m_tb = re.search(r"Title B[^\n]*:\s*`([^`]+)`", src_txt, re.IGNORECASE)
    if m_tb:
        title_b = m_tb.group(1).strip()

    m_desc = re.search(r"###\s*SEO Description\s*\n```(?:text)?\n(.*?)```", src_txt, re.DOTALL | re.IGNORECASE)
    if m_desc:
        desc = m_desc.group(1).strip()
    if not desc:
        m_goal = re.search(r"^GOAL:\s*(.+)$", src_txt, re.MULTILINE)
        if m_goal:
            desc = m_goal.group(1).strip()

    credits_text = ""
    for cf in ("CREDITS.md", "assets/credits.txt", "assets/images/CREDITS.md", "assets/plates/CREDITS.md"):
        cp = proj / cf
        if cp.is_file():
            credits_text = cp.read_text(encoding="utf-8", errors="ignore").strip()
            break

    lufs = ""
    dbtp = ""
    combined_rev = review_text + "\n" + brief_text
    m_lufs = re.search(r"([\-−]\d+(?:\.\d+)?)\s*LUFS", combined_rev, re.IGNORECASE)
    if m_lufs:
        lufs = m_lufs.group(1).replace("−", "-") + " LUFS"
    m_dbtp = re.search(r"([\-−]\d+(?:\.\d+)?)\s*dBTP", combined_rev, re.IGNORECASE)
    if m_dbtp:
        dbtp = m_dbtp.group(1).replace("−", "-") + " dBTP"

    scores = []
    for label, pat in (
        ("title.py", r"title\.py[`*:\s]+(\d+/100)"),
        ("hookscore.py", r"hookscore\.py[`*=\s]+(\d+[^\n·|]*)"),
        ("slop_check.py", r"slop_check\.py[`*=\s]+(\d+)"),
        ("fact_check.py", r"fact_check\.py[`*=\s]+([^\n·|]+)"),
    ):
        ms = re.search(pat, combined_rev, re.IGNORECASE)
        if ms:
            scores.append(f"{label}: {ms.group(1).strip()}")

    return {
        "titleA": title_a,
        "titleB": title_b,
        "description": desc,
        "tags": tags,
        "credits": credits_text,
        "lufs": lufs,
        "dbtp": dbtp,
        "scores": scores,
    }


def get_episode_detail(rel_path: str) -> dict | None:
    """Collect full metadata, media URLs, links, SEO kit, and review notes for one episode."""
    clean_rel = rel_path.strip("/").replace("\\", "/")
    if not clean_rel or ".." in clean_rel:
        return None
    proj = (EPISODES_DIR / clean_rel).resolve()
    if not proj.is_dir() or EPISODES_DIR.resolve() not in proj.parents:
        return None

    state = get_state()
    pipe_by_path = {p["path"]: p for p in state["pipeline"]}
    pipe = pipe_by_path.get(clean_rel)
    cal = next((c for c in state["calendar"] if c["episodePath"] == clean_rel), None)

    mp4 = _find_final_mp4(proj)
    mp4_url = None
    mp4_size_mb = None
    if mp4 and mp4.is_file():
        mp4_url = "/media/" + mp4.relative_to(EPISODES_DIR).as_posix()
        mp4_size_mb = round(mp4.stat().st_size / 1e6, 1)

    thumbs = []
    for name in ("thumb-a.png", "thumb-b.png", "thumb-short.png", "cover.png", "thumb.png"):
        tp = proj / name
        if tp.is_file():
            thumbs.append({"name": name, "url": "/media/" + tp.relative_to(EPISODES_DIR).as_posix()})

    script_text = ""
    for sp_name in ("script.txt", "assets/short-script.txt", "assets/script.txt"):
        sp = proj / sp_name
        if sp.is_file():
            script_text = sp.read_text(encoding="utf-8", errors="ignore").strip()
            break
    if not script_text and (proj / "narration.json").is_file():
        narr = _read_json(proj / "narration.json", {})
        parts: list[str] = []
        if isinstance(narr, dict) and isinstance(narr.get("scenes"), list):
            for s in narr["scenes"]:
                if not isinstance(s, dict):
                    continue
                if isinstance(s.get("cues"), list):
                    c_texts = [c.get("text", "").strip() for c in s["cues"] if isinstance(c, dict) and c.get("text")]
                    if c_texts:
                        header = f"[{s.get('scene')}]" if s.get("scene") else ""
                        parts.append((header + "\n" if header else "") + " ".join(c_texts))
                elif s.get("text"):
                    parts.append(str(s["text"]).strip())
        elif isinstance(narr, dict) and isinstance(narr.get("cues"), list):
            parts = [c.get("text", "").strip() for c in narr["cues"] if isinstance(c, dict) and c.get("text")]
        elif isinstance(narr, list):
            parts = [s.get("text", "").strip() for s in narr if isinstance(s, dict) and s.get("text")]
        script_text = "\n\n".join(parts)

    brief_text = ""
    for bf_name in ("EPISODE_BRIEF.md", "SPEC.md", "PUBLISH_KIT.md"):
        bf = proj / bf_name
        if bf.is_file():
            brief_text = bf.read_text(encoding="utf-8", errors="ignore").strip()
            break

    review_text = ""
    if (proj / "REVIEW.md").is_file():
        review_text = (proj / "REVIEW.md").read_text(encoding="utf-8", errors="ignore").strip()

    audio_count = (
        (len(list((proj / "assets" / "audio").glob("*.wav"))) if (proj / "assets" / "audio").is_dir() else 0)
        + (len(list((proj / "assets" / "voice").glob("*.wav"))) if (proj / "assets" / "voice").is_dir() else 0)
    )

    gallery = []
    for gdir_name in ("assets/images", "assets/plates"):
        gdir = proj / gdir_name
        if gdir.is_dir():
            for gp in sorted(gdir.iterdir()):
                if gp.is_file() and gp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    gallery.append({"name": gp.name, "url": "/media/" + gp.relative_to(EPISODES_DIR).as_posix()})
                    if len(gallery) >= 24:
                        break
    img_count = len(gallery)

    renders = []
    if (proj / "renders").is_dir():
        for rp in sorted((proj / "renders").glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
            renders.append({"name": rp.name, "sizeMb": round(rp.stat().st_size / 1e6, 1)})

    parent_long = None
    linked_shorts = []
    if pipe and pipe.get("isShort"):
        p_path = _detect_parent_long_path(proj)
        if p_path and p_path in pipe_by_path:
            pl = pipe_by_path[p_path]
            parent_long = {"path": pl["path"], "stage": pl["stage"], "stageLabel": pl["stageLabel"], "youtube": pl.get("youtube"), "calendar": pl.get("calendar")}
    else:
        for p_item in state["pipeline"]:
            if not p_item.get("isShort"):
                continue
            cand_proj = EPISODES_DIR / p_item["path"]
            if _detect_parent_long_path(cand_proj) == clean_rel:
                linked_shorts.append({"path": p_item["path"], "stage": p_item["stage"], "stageLabel": p_item["stageLabel"], "calendar": p_item.get("calendar")})

    steps = pipe.get("steps", {}) if pipe else {}
    gates = [
        {"name": "Portão 1 · Tema, Título & Capa", "ok": bool(steps.get("script") and (thumbs or steps.get("images")))},
        {"name": "Portão 2 · Roteiro, Voz & Imagens", "ok": bool(steps.get("script") and steps.get("audio") and steps.get("images"))},
        {"name": "Portão 3 · HTML, MP4 Final & Review", "ok": bool(steps.get("html") and steps.get("mp4"))},
    ]

    return {
        "path": clean_rel,
        "fullPath": str(proj),
        "pipeline": pipe,
        "calendar": cal,
        "mp4Url": mp4_url,
        "mp4Name": mp4.name if mp4 else None,
        "mp4SizeMb": mp4_size_mb,
        "thumbs": thumbs,
        "scriptText": script_text,
        "briefText": brief_text,
        "reviewText": review_text,
        "seo": _extract_seo_and_metrics(proj, brief_text, review_text, cal, clean_rel),
        "gates": gates,
        "parentLong": parent_long,
        "linkedShorts": linked_shorts,
        "gallery": gallery,
        "renders": renders,
        "counts": {"audioWavs": audio_count, "images": img_count},
    }


HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Channel · Mission Control</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #07090D;
    --surface: #0F172A;
    --surface-2: #121C2E;
    --border: rgba(148, 163, 184, 0.14);
    --border-strong: rgba(56, 189, 248, 0.35);
    --text: #F1F5F9;
    --muted: #8B9BB4;
    --sky: #38BDF8;
    --orange: #F97316;
    --green: #22C55E;
    --yellow: #FACC15;
    --red: #F43F5E;
    --radius: 14px;
  }
  * { box-sizing: border-box; margin: 0; }
  html { color-scheme: dark; }
  body {
    background:
      radial-gradient(900px 420px at 15% -8%, rgba(56, 189, 248, 0.11), transparent 60%),
      radial-gradient(700px 360px at 88% -10%, rgba(249, 115, 22, 0.08), transparent 60%),
      var(--bg);
    color: var(--text);
    font: 14px/1.5 'Inter', system-ui, -apple-system, sans-serif;
    padding: 28px 24px 48px;
    min-height: 100vh;
    -webkit-font-smoothing: antialiased;
  }
  .wrap { max-width: 1240px; margin: 0 auto; }

  /* Hero Banner Header */
  header {
    position: relative; overflow: hidden;
    display: flex; justify-content: space-between; align-items: center;
    gap: 18px; flex-wrap: wrap; margin-bottom: 22px;
    padding: 22px 24px;
    border-radius: 16px;
    border: 1px solid rgba(148, 163, 184, 0.2);
    background:
      linear-gradient(95deg, rgba(7, 9, 13, 0.93) 0%, rgba(7, 9, 13, 0.70) 52%, rgba(7, 9, 13, 0.88) 100%),
      url('/brand/social-banners/x_twitter_header_1500x500.png') center / cover no-repeat;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.06);
  }
  .brand { display: flex; align-items: center; gap: 15px; position: relative; z-index: 1; }
  .logo {
    width: 52px; height: 52px; border-radius: 14px; overflow: hidden; flex-shrink: 0;
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid rgba(56, 189, 248, 0.45);
    display: grid; place-items: center; color: var(--sky);
    box-shadow: 0 0 26px rgba(56, 189, 248, 0.22);
  }
  .logo img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .brand h1 {
    font-family: 'Space Grotesk', system-ui, sans-serif;
    font-size: 22px; font-weight: 700; letter-spacing: -0.02em;
    display: flex; align-items: center; gap: 10px;
    text-wrap: balance;
  }
  .handle-pill {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 500;
    color: var(--sky); background: rgba(7, 9, 13, 0.65);
    border: 1px solid rgba(56, 189, 248, 0.32);
    padding: 2px 9px; border-radius: 999px;
    backdrop-filter: blur(6px);
  }
  .brand p { color: #CBD5E1; font-size: 12.5px; margin-top: 4px; text-wrap: pretty; }
  .brand .slogan { color: var(--muted); font-size: 12px; font-style: italic; margin-top: 2px; }

  .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; position: relative; z-index: 1; }
  header .btn { background: rgba(13, 20, 34, 0.78); backdrop-filter: blur(8px); }
  button, .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    min-height: 38px;
    background: var(--surface); color: var(--text);
    border: 1px solid var(--border); border-radius: 10px;
    padding: 9px 14px; font: 500 13px/1 'Inter', system-ui, sans-serif;
    cursor: pointer; text-decoration: none;
    transition: border-color 0.16s ease, background-color 0.16s ease, color 0.16s ease, transform 0.12s ease-out, filter 0.16s ease, opacity 0.16s ease;
  }
  button:hover, .btn:hover { border-color: var(--border-strong); background: var(--surface-2); transform: translateY(-1px); }
  button:active:not(:disabled), .btn:active { transform: scale(0.96); }
  button:focus-visible, .btn:focus-visible, .tab:focus-visible, .yt-links a:focus-visible, .yt-links button:focus-visible, .link-card:focus-visible, .yt-comments summary:focus-visible {
    outline: 2px solid var(--sky); outline-offset: 2px;
  }
  button.primary {
    background: linear-gradient(180deg, #0EA5E9, #0284C7);
    border-color: rgba(125, 211, 252, 0.5); color: #fff; font-weight: 600;
    box-shadow: 0 4px 16px rgba(14, 165, 233, 0.25);
  }
  button.primary:hover { filter: brightness(1.08); transform: translateY(-1px); }
  button.primary:active:not(:disabled) { transform: scale(0.96); }
  button:disabled { opacity: 0.55; cursor: wait; transform: none; }

  /* Render banner */
  .banner {
    background: linear-gradient(90deg, rgba(14, 165, 233, 0.16), rgba(15, 23, 42, 0.9));
    border: 1px solid rgba(56, 189, 248, 0.4); border-radius: var(--radius);
    padding: 13px 18px; margin-bottom: 20px; display: none;
    justify-content: space-between; align-items: center; gap: 12px;
  }
  .banner.show { display: flex; }
  .pulse {
    width: 9px; height: 9px; border-radius: 50%; background: var(--sky);
    display: inline-block; margin-right: 8px;
    box-shadow: 0 0 0 0 rgba(56,189,248,0.7);
    animation: pulse 1.8s infinite;
  }
  @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(56,189,248,0.6); } 70% { box-shadow: 0 0 0 8px rgba(56,189,248,0); } 100% { box-shadow: 0 0 0 0 rgba(56,189,248,0); } }

  /* KPIs */
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 22px; }
  @media (max-width: 820px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
  .kpi {
    position: relative; overflow: hidden;
    background: linear-gradient(180deg, rgba(15, 23, 42, 0.92), rgba(11, 17, 30, 0.98));
    border: 1px solid var(--border); border-radius: var(--radius);
    padding: 16px 18px; transition: border-color 0.2s ease, transform 0.2s ease;
  }
  .kpi:hover { border-color: rgba(148, 163, 184, 0.28); transform: translateY(-2px); }
  .kpi::before {
    content: ""; position: absolute; inset: 0 0 auto 0; height: 2px;
    background: var(--accent, var(--sky)); opacity: 0.85;
  }
  .kpi.green { --accent: var(--green); }
  .kpi.sky { --accent: var(--sky); }
  .kpi.yellow { --accent: var(--yellow); }
  .kpi.orange { --accent: var(--orange); }
  .kpi .lbl { color: var(--muted); font-size: 11.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; }
  .kpi .val {
    font-family: 'Space Grotesk', system-ui, sans-serif;
    font-size: 30px; font-weight: 700; margin-top: 6px; line-height: 1.1;
    font-variant-numeric: tabular-nums;
  }
  .kpi.green .val { color: #4ADE80; }
  .kpi.sky .val { color: #38BDF8; }
  .kpi.yellow .val { color: #FDE047; }
  .kpi.orange .val { color: #FB923C; }
  .kpi .sub { color: var(--muted); font-size: 12px; margin-top: 6px; text-wrap: pretty; }

  /* Segmented Tabs */
  .tabs-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
  .tabs {
    display: inline-flex; gap: 4px; padding: 4px;
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  }
  .tab {
    background: transparent; border: none; color: var(--muted);
    min-height: 38px; padding: 8px 14px; border-radius: 8px; font-weight: 600; font-size: 13px;
    transition: color 0.14s ease, background-color 0.14s ease, transform 0.12s ease-out;
  }
  .tab:hover { color: var(--text); background: rgba(255,255,255,0.03); transform: none; }
  .tab:active { transform: scale(0.96); }
  .tab.active {
    background: var(--surface-2); color: var(--sky);
    box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.25);
  }
  .tab .cnt {
    font-family: 'JetBrains Mono', monospace; font-size: 11px;
    font-variant-numeric: tabular-nums;
    background: rgba(148,163,184,0.12); color: var(--muted);
    padding: 1px 6px; border-radius: 999px; margin-left: 2px;
  }
  .tab.active .cnt { background: rgba(56,189,248,0.18); color: var(--sky); }

  .panel { display: none; animation: fadeIn 0.15s ease-out; }
  .panel.active { display: block; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: translateY(0); } }

  /* Tables */
  .table-wrap {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); overflow: hidden;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.25);
  }
  table { width: 100%; border-collapse: collapse; }
  th, td { padding: 13px 16px; text-align: left; border-bottom: 1px solid var(--border); vertical-align: middle; }
  th {
    font-size: 11px; font-weight: 600; text-transform: uppercase;
    color: var(--muted); background: rgba(7, 9, 13, 0.55); letter-spacing: 0.06em;
  }
  tbody tr { transition: background-color 0.14s ease; }
  tbody tr:hover { background: rgba(255, 255, 255, 0.02); }
  tbody tr:last-child td { border-bottom: none; }
  tr.today { background: linear-gradient(90deg, rgba(56, 189, 248, 0.11), rgba(56, 189, 248, 0.02)); }
  tr.today td:first-child { box-shadow: inset 3px 0 0 var(--sky); }
  tr.row-crit td:first-child { box-shadow: inset 3px 0 0 var(--red); }

  .mono { font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .today-pill {
    display: inline-block; margin-left: 6px; padding: 1px 6px; border-radius: 5px;
    font-size: 10px; font-weight: 700; letter-spacing: 0.04em;
    background: rgba(56, 189, 248, 0.2); color: #7DD3FC; border: 1px solid rgba(56, 189, 248, 0.35);
  }
  .kind-pill {
    display: inline-block; padding: 3px 9px; border-radius: 7px; font-size: 12px; font-weight: 500;
    background: rgba(148, 163, 184, 0.09); border: 1px solid var(--border); color: #CBD5E1;
  }
  .kind-pill.long { background: rgba(249, 115, 22, 0.12); border-color: rgba(249, 115, 22, 0.28); color: #FDBA74; }

  /* Badges */
  .badge {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; white-space: nowrap;
  }
  .b-ready { background: rgba(34,197,94,0.14); color: #4ADE80; border: 1px solid rgba(34,197,94,0.28); }
  .b-sched { background: rgba(56,189,248,0.14); color: #38BDF8; border: 1px solid rgba(56,189,248,0.3); }
  .b-warn { background: rgba(250,204,21,0.14); color: #FDE047; border: 1px solid rgba(250,204,21,0.28); }
  .b-crit { background: rgba(244,63,94,0.16); color: #FDA4AF; border: 1px solid rgba(244,63,94,0.35); }
  .b-prod { background: rgba(249,115,22,0.14); color: #FDBA74; border: 1px solid rgba(249,115,22,0.28); }
  .b-muted { background: rgba(148,163,184,0.1); color: var(--muted); border: 1px solid var(--border); }

  /* Filters */
  .filters { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; align-items: center; }
  .filters select, .filters input {
    background: var(--surface); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; min-height: 38px; padding: 8px 12px; font: 13px 'Inter', system-ui, sans-serif;
    outline: none;
    transition: border-color 0.14s ease, box-shadow 0.14s ease;
  }
  .filters select:focus-visible, .filters input:focus-visible { border-color: var(--sky); box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.25); }
  .filters input { min-width: 220px; flex: 1; max-width: 320px; }

  /* Stepper */
  .stepper { display: flex; gap: 5px; align-items: center; }
  .step-chip {
    font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600;
    padding: 3px 6px; border-radius: 5px;
    background: rgba(148,163,184,0.08); color: #475569;
    border: 1px solid rgba(148,163,184,0.1);
  }
  .step-chip.on { background: rgba(56,189,248,0.15); color: #7DD3FC; border-color: rgba(56,189,248,0.3); }
  .step-chip.yt { background: rgba(34,197,94,0.16); color: #86EFAC; border-color: rgba(34,197,94,0.35); }
  .step-chip.warn { background: rgba(250,204,21,0.16); color: #FDE047; border-color: rgba(250,204,21,0.35); }

  /* YouTube Compact Summary & YPP Strip */
  .yt-strip {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    margin-bottom: 14px; overflow: hidden;
  }
  .yt-strip summary {
    list-style: none; cursor: pointer; padding: 11px 16px;
    display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap;
    transition: background-color 0.14s ease;
  }
  .yt-strip summary:hover { background: rgba(56, 189, 248, 0.04); }
  .yt-strip summary::-webkit-details-marker { display: none; }
  .yt-strip summary:focus-visible { outline: 2px solid var(--sky); outline-offset: -2px; }
  .yt-strip-stats { display: flex; gap: 18px; flex-wrap: wrap; align-items: center; font-variant-numeric: tabular-nums; }
  .yt-strip-item { font-size: 12.5px; color: var(--muted); display: inline-flex; align-items: baseline; gap: 6px; }
  .yt-strip-item strong { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 16px; color: var(--text); font-weight: 700; }
  .yt-strip-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .yt-strip-caret { color: var(--sky); font-size: 11px; transition: transform 0.16s ease-out; display: inline-block; }
  .yt-strip[open] .yt-strip-caret { transform: rotate(90deg); }
  .yt-strip-body { border-top: 1px solid var(--border); padding: 12px 16px 14px; display: flex; flex-direction: column; gap: 10px; }
  .yt-lag-note { font-size: 12px; color: var(--muted); text-wrap: pretty; }
  .ypp-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  @media (max-width: 760px) { .ypp-grid { grid-template-columns: 1fr; } }
  .ypp-card {
    background: rgba(7, 9, 13, 0.45); border: 1px solid var(--border); border-radius: 10px;
    padding: 11px 13px; display: flex; flex-direction: column; gap: 8px;
  }
  .ypp-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 11.5px; font-weight: 600; color: var(--text); }
  .ypp-metric { display: flex; flex-direction: column; gap: 4px; }
  .ypp-row { display: flex; justify-content: space-between; font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .ypp-bar { height: 5px; border-radius: 999px; background: rgba(148, 163, 184, 0.14); overflow: hidden; }
  .ypp-fill { height: 100%; border-radius: 999px; background: var(--sky); transition: width 0.35s ease-out; }
  .ypp-fill.orange { background: var(--orange); }

  /* YouTube Controls Bar */
  .yt-controls { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
  .yt-controls .filters { margin-bottom: 0; flex: 1; }
  .yt-sec-head {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    margin: 18px 0 10px; padding-bottom: 6px; border-bottom: 1px solid var(--border);
  }
  .yt-sec-head h3 {
    font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 13px;
    text-transform: uppercase; letter-spacing: 0.05em; color: var(--sky);
    display: inline-flex; align-items: center; gap: 8px; text-wrap: balance;
  }
  .yt-sec-head.pub h3 { color: #4ADE80; }
  .yt-sec-head.priv h3 { color: #FDE047; }
  .yt-sublabel {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted);
    margin: 12px 0 8px;
  }

  /* Distribution Tab */
  .dist-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }
  @media (max-width: 820px) { .dist-grid { grid-template-columns: 1fr; } }
  .dist-card {
    position: relative; overflow: hidden;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 15px 17px; display: flex; flex-direction: column; gap: 10px;
  }
  .dist-card::before {
    content: ""; position: absolute; inset: 0 0 auto 0; height: 2px;
    background: var(--accent, var(--sky)); opacity: 0.9;
  }
  .dist-card.yt { --accent: var(--green); }
  .dist-card.tt { --accent: var(--yellow); }
  .dist-card.x { --accent: var(--sky); }
  .dist-card.blocked { --accent: var(--red); }
  .dist-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .dist-card-head strong { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 15px; font-weight: 700; }
  .dist-card-head .val { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .dist-chips { display: flex; flex-wrap: wrap; gap: 6px; font-variant-numeric: tabular-nums; }
  .dist-note { font-size: 11.5px; color: var(--muted); text-wrap: pretty; }
  .section-head {
    display: flex; justify-content: space-between; align-items: baseline; gap: 12px;
    flex-wrap: wrap; margin: 18px 0 10px;
  }
  .section-head h3 {
    font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 13px;
    text-transform: uppercase; letter-spacing: 0.05em; color: var(--sky); text-wrap: balance;
  }
  .section-head .mono { font-size: 11.5px; color: var(--muted); }
  .dist-cell-note { font-size: 11.5px; color: var(--muted); max-width: 300px; text-wrap: pretty; }

  /* YouTube Cards */
  .grid-yt { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
  .grid-yt-shorts { display: grid; grid-template-columns: repeat(auto-fill, minmax(370px, 1fr)); gap: 12px; }
  @media (max-width: 480px) { .grid-yt-shorts { grid-template-columns: 1fr; } }
  .yt-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    overflow: hidden; display: flex; flex-direction: column;
    transition: transform 0.18s ease-out, border-color 0.18s ease;
  }
  .yt-card:hover { transform: translateY(-2px); border-color: rgba(148,163,184,0.3); }
  .yt-card-short {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    overflow: hidden; display: flex; flex-direction: row; align-items: stretch;
    transition: transform 0.16s ease-out, border-color 0.16s ease;
  }
  .yt-card-short:hover { transform: translateY(-2px); border-color: rgba(148,163,184,0.3); }
  .yt-thumb-short {
    width: 96px; flex-shrink: 0; background: #020617; overflow: hidden; position: relative;
    aspect-ratio: 9 / 16;
  }
  .yt-thumb-short img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px;
  }
  .yt-thumb { position: relative; aspect-ratio: 16 / 9; background: #020617; overflow: hidden; }
  .yt-thumb img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px;
  }
  .yt-thumb .float-badge { position: absolute; top: 10px; left: 10px; backdrop-filter: blur(8px); }
  .yt-body { padding: 14px 16px; display: flex; flex-direction: column; gap: 9px; flex: 1; min-width: 0; }
  .yt-card-short .yt-body { padding: 11px 13px; gap: 7px; }
  .yt-top-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .yt-title { font-weight: 600; font-size: 14.5px; line-height: 1.32; text-wrap: balance; }
  .yt-card-short .yt-title { font-size: 13.5px; }
  .yt-list-thumb { width: 72px; height: 40px; object-fit: cover; border-radius: 6px; display: block; outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px; background: #020617; }
  .yt-list-thumb.short { width: 28px; height: 48px; }
  .yt-list-actions { display: inline-flex; gap: 6px; align-items: center; }
  .yt-meta { font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }
  .yt-stats {
    display: flex; align-items: center; gap: 12px; font-size: 12px; color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .yt-stats span { display: inline-flex; align-items: center; gap: 4px; }
  .yt-comments {
    border: 1px solid var(--border); border-radius: 8px; background: rgba(7, 9, 13, 0.45);
    font-size: 12px; overflow: hidden;
  }
  .yt-comments summary {
    cursor: pointer; color: var(--sky); font-weight: 500; user-select: none; list-style: none;
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    min-height: 36px; padding: 8px 12px;
    transition: background-color 0.14s ease;
  }
  .yt-comments summary:hover { background: rgba(56, 189, 248, 0.06); }
  .yt-comments summary::-webkit-details-marker { display: none; }
  .yt-comments summary::after {
    content: "▸"; font-size: 11px; color: var(--muted);
    transition: transform 0.16s ease-out;
  }
  .yt-comments[open] summary::after { transform: rotate(90deg); }
  .yt-comments-list {
    padding: 0 12px 10px; display: flex; flex-direction: column; gap: 8px;
    max-height: 180px; overflow-y: auto; border-top: 1px solid var(--border); padding-top: 8px;
  }
  .yt-comment-item { border-top: 1px solid var(--border); padding-top: 7px; }
  .yt-comment-item:first-child { border-top: none; padding-top: 0; }
  .yt-comment-meta { font-size: 11px; color: var(--muted); display: flex; justify-content: space-between; gap: 8px; font-variant-numeric: tabular-nums; }
  .yt-comment-text { color: var(--text); font-size: 12px; line-height: 1.45; margin-top: 2px; text-wrap: pretty; word-break: break-word; }
  .yt-links { display: flex; gap: 8px; flex-wrap: wrap; margin-top: auto; padding-top: 6px; }
  .yt-links a, .yt-links button {
    flex: 1; display: inline-flex; align-items: center; justify-content: center;
    min-height: 38px; padding: 8px 10px; border-radius: 8px; white-space: nowrap;
    background: var(--surface-2); border: 1px solid var(--border);
    font-size: 12px; font-weight: 500; color: var(--text); text-decoration: none;
    transition: border-color 0.14s ease, color 0.14s ease, background-color 0.14s ease, transform 0.12s ease-out;
  }
  .yt-links a:hover, .yt-links button:hover { border-color: var(--sky); color: var(--sky); transform: none; }
  .yt-links a:active, .yt-links button:active { transform: scale(0.96); }

  .next-box {
    margin-top: 18px; background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 16px 18px;
  }
  .next-box h3 { font-family: 'Space Grotesk', sans-serif; font-size: 14px; color: var(--sky); margin-bottom: 10px; text-wrap: balance; }
  .next-box ul { padding-left: 18px; color: var(--muted); font-size: 13px; }
  .next-box li { margin-bottom: 5px; text-wrap: pretty; }

  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: var(--bg); }
  ::-webkit-scrollbar-thumb { background: #1E293B; border-radius: 4px; }

  tr.clickable { cursor: pointer; }
  tr.clickable:hover { background: rgba(56, 189, 248, 0.06) !important; }
  tr.clickable:focus-visible { outline: 2px solid var(--sky); outline-offset: -2px; }
  .inline-ext {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 4px 8px; border-radius: 6px; font-size: 11px; font-weight: 500;
    background: var(--surface-2); border: 1px solid var(--border);
    color: var(--sky); text-decoration: none; white-space: nowrap;
    transition: border-color 0.14s ease, color 0.14s ease;
  }
  .inline-ext:hover { border-color: var(--sky); }
  .inline-ext:focus-visible { outline: 2px solid var(--sky); outline-offset: 2px; }
  .alert-list { display: flex; flex-direction: column; gap: 6px; }
  .alert-item {
    padding: 8px 10px; border-radius: 8px; font-size: 12.5px; line-height: 1.45;
    background: rgba(250, 204, 21, 0.08); border: 1px solid rgba(250, 204, 21, 0.28);
    color: #FEF08A; text-wrap: pretty;
  }

  /* Video Detail Page */
  #video-page { display: none; animation: fadeIn 0.15s ease-out; }
  #video-page.show { display: block; }
  .vp-top {
    display: flex; justify-content: space-between; align-items: flex-start;
    gap: 16px; flex-wrap: wrap; margin-bottom: 18px;
    padding-bottom: 16px; border-bottom: 1px solid var(--border);
  }
  .vp-title { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 22px; font-weight: 700; margin-top: 8px; text-wrap: balance; }
  .vp-grid { display: grid; grid-template-columns: 1.45fr 1fr; gap: 18px; align-items: start; }
  @media (max-width: 920px) { .vp-grid { grid-template-columns: 1fr; } }
  .vp-card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 16px 18px; margin-bottom: 16px;
  }
  .vp-card h3 {
    font-family: 'Space Grotesk', sans-serif; font-size: 13px; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--sky); margin-bottom: 12px; text-wrap: balance;
  }
  .vp-player {
    width: 100%; max-height: 520px; border-radius: 10px; background: #020617;
    border: 1px solid var(--border); display: block;
  }
  .vp-pre {
    white-space: pre-wrap; word-break: break-word; font-family: 'Inter', system-ui, sans-serif;
    font-size: 13.5px; line-height: 1.6; color: #CBD5E1; max-height: 440px; overflow-y: auto; text-wrap: pretty;
  }
  .vp-thumbs { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
  .vp-thumbs img {
    width: 100%; border-radius: 8px; display: block;
    outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px;
  }
  .vp-kv { display: grid; grid-template-columns: auto 1fr; gap: 6px 14px; font-size: 13px; font-variant-numeric: tabular-nums; }
  .vp-kv span:nth-child(odd) { color: var(--muted); }
  .gate-item { display: flex; justify-content: space-between; align-items: center; padding: 8px 10px; border-radius: 8px; background: rgba(255,255,255,0.02); border: 1px solid var(--border); margin-bottom: 8px; font-size: 13px; }
  .link-card { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 9px; background: var(--surface-2); border: 1px solid var(--border); cursor: pointer; margin-bottom: 8px; transition: border-color 0.15s ease; }
  .link-card:hover { border-color: var(--sky); }
  .copy-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; padding: 10px 12px; border-radius: 9px; background: rgba(7,9,13,0.5); border: 1px solid var(--border); margin-bottom: 10px; }
  .copy-btn { position: relative; min-height: 30px; padding: 5px 10px; font-size: 11.5px; border-radius: 7px; flex-shrink: 0; }
  .copy-btn::after { content: ""; position: absolute; inset: -6px; }
  .gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; }
  .gallery-grid img {
    width: 100%; height: 96px; object-fit: cover; border-radius: 8px; display: block;
    outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px;
  }
</style>
<link rel="icon" href="/brand/avatar-my-channel.ico">
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <div class="logo">
        <img src="/brand/avatar-my-channel.png" alt="My YouTube Channel">
      </div>
      <div>
        <h1><span id="ch-title">My YouTube Channel</span><span class="handle-pill" id="ch-handle">@MyChannel</span></h1>
        <div class="slogan">Leaving the orbit of the obvious.</div>
        <p id="ch-sub">Carregando estado do canal...</p>
      </div>
    </div>
    <div class="actions">
      <button id="sync-btn" class="primary" onclick="syncYouTube()">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>
        Sincronizar YouTube
      </button>
      <button class="btn" id="rq-btn" onclick="openRenderQueue()">Fila de Render ↗</button>
    </div>
  </header>

  <div id="render-banner" class="banner">
    <div><span class="pulse"></span><strong>Render em andamento:</strong> <span id="render-info"></span></div>
    <a class="btn" id="rq-banner-link" href="http://127.0.0.1:8212" target="_blank">Acompanhar ↗</a>
  </div>

  <div id="main-view">
  <section class="kpis">
    <div class="kpi green"><div class="lbl">Agendados no YouTube</div><div class="val" id="k-sched">-</div><div class="sub">Vídeos na fila do canal</div></div>
    <div class="kpi sky"><div class="lbl">MP4 Prontos</div><div class="val" id="k-ready">-</div><div class="sub">Aguardando agendamento</div></div>
    <div class="kpi yellow"><div class="lbl">Re-renders / Alertas</div><div class="val" id="k-rerender">-</div><div class="sub" id="k-rerender-sub">Re-renders ou alertas de fato/retenção</div></div>
    <div class="kpi orange"><div class="lbl">Em Produção Ativa</div><div class="val" id="k-prod">-</div><div class="sub">Roteiro, áudio ou HTML</div></div>
  </section>

  <div class="tabs-bar">
    <nav class="tabs" id="main-tabs">
      <button class="tab active" onclick="setTab('cal', this)">Calendário <span class="cnt" id="c-cal">0</span></button>
      <button class="tab" onclick="setTab('pipe', this)">Etapas dos Episódios <span class="cnt" id="c-pipe">0</span></button>
      <button class="tab" onclick="setTab('yt', this)">YouTube <span class="cnt" id="c-yt">0</span></button>
      <button class="tab" onclick="setTab('dist', this)">Distribuição <span class="cnt" id="c-dist">0</span></button>
      <button class="tab" onclick="setTab('tasks', this)">Tarefas <span class="cnt" id="c-tasks">0</span></button>
    </nav>
    <nav class="tabs" id="fmt-tabs" aria-label="Filtro de formato">
      <button class="tab active" onclick="setFormat('all', this)">Todos</button>
      <button class="tab" onclick="setFormat('long', this)">Vídeos Longos</button>
      <button class="tab" onclick="setFormat('short', this)">Reels / Shorts</button>
    </nav>
  </div>

  <section id="tab-cal" class="panel active"></section>
  <section id="tab-pipe" class="panel">
    <div class="filters">
      <select id="f-series" onchange="renderPipe()">
        <option value="">Todas as séries</option>
      </select>
      <select id="f-stage" onchange="renderPipe()">
        <option value="">Todas as etapas</option>
        <option value="re_render">Re-render / Re-upload</option>
        <option value="ready_upload">MP4 pronto p/ agendar</option>
        <option value="scheduled">Agendado no YT</option>
        <option value="uploaded_private">Privado no YT</option>
        <option value="in_html">Montagem Claude / HTML</option>
        <option value="pre_prod">Pré-produção (Roteiro/Áudio)</option>
        <option value="images_only">Só imagens / pauta</option>
      </select>
      <input id="f-search" type="search" placeholder="Buscar episódio ou pasta..." oninput="renderPipe()">
    </div>
    <div id="pipe-table"></div>
  </section>
  <section id="tab-yt" class="panel">
    <div id="yt-strip-wrap"></div>
    <div class="yt-controls">
      <div class="filters">
        <select id="f-yt-status" onchange="renderYouTube()">
          <option value="">Todos os status</option>
          <option value="scheduled">Agendados</option>
          <option value="public">Públicos</option>
          <option value="private">Privados sem agenda</option>
        </select>
        <select id="f-yt-sort" onchange="renderYouTube()">
          <option value="schedule">Ordenar: Próximo a sair</option>
          <option value="recent">Ordenar: Mais recente</option>
          <option value="views">Ordenar: Mais views</option>
        </select>
        <input id="f-yt-search" type="search" placeholder="Buscar título ou ID do vídeo..." oninput="renderYouTube()">
      </div>
      <nav class="tabs" id="yt-view-tabs" aria-label="Visualização YouTube">
        <button class="tab active" data-view="grid" onclick="setYtView('grid', this)">Grade</button>
        <button class="tab" data-view="list" onclick="setYtView('list', this)">Lista</button>
      </nav>
    </div>
    <div id="yt-content"></div>
  </section>
  <section id="tab-dist" class="panel">
    <div id="dist-summary"></div>
    <div id="dist-related"></div>
    <div class="section-head">
      <h3>Fila Multiplataforma</h3>
      <div class="actions">
        <span class="mono" id="dist-updated">ops/social_queue.json</span>
        <button class="copy-btn" id="sync-social-btn" onclick="syncSocial()">Sincronizar Redes</button>
      </div>
    </div>
    <div class="filters">
      <select id="f-dist-plat" onchange="renderDistribution()">
        <option value="">Todas as redes</option>
        <option value="youtube">YouTube</option>
        <option value="tiktok">TikTok</option>
        <option value="x">X (Twitter)</option>
      </select>
      <select id="f-dist-status" onchange="renderDistribution()">
        <option value="">Todos os status</option>
        <option value="published">Publicado</option>
        <option value="scheduled">Agendado</option>
        <option value="draft">Rascunho</option>
        <option value="blocked_auth">Auth pendente</option>
      </select>
      <input id="f-dist-search" type="search" placeholder="Buscar episódio, ID ou nota..." oninput="renderDistribution()">
    </div>
    <div id="dist-table"></div>
  </section>
  <section id="tab-tasks" class="panel">
    <div id="tasks-summary"></div>
    <div class="filters" style="margin-bottom:12px">
      <input id="new-task-title" type="text" placeholder="+ Nova tarefa (ex: Revisar ep02 e agendar)..." style="min-width:260px;flex:2">
      <select id="new-task-owner">
        <option value="user">Você</option>
        <option value="claude">Claude</option>
        <option value="agency">Agência</option>
      </select>
      <select id="new-task-prio">
        <option value="high">Alta</option>
        <option value="medium" selected>Média</option>
        <option value="low">Baixa</option>
      </select>
      <button class="primary" onclick="addTask()">+ Adicionar</button>
    </div>
    <div class="filters">
      <select id="f-task-owner" onchange="renderTasks()">
        <option value="">Todos os responsáveis</option>
        <option value="user">Você (user)</option>
        <option value="claude">Claude (claude)</option>
        <option value="agency">Agência (agency)</option>
      </select>
      <select id="f-task-status" onchange="renderTasks()">
        <option value="open">Abertas (pendentes / em andamento)</option>
        <option value="">Todas</option>
        <option value="in_progress">Em andamento</option>
        <option value="pending">Pendente</option>
        <option value="done">Concluída</option>
      </select>
      <input id="f-task-search" type="search" placeholder="Buscar tarefa ou ID..." oninput="renderTasks()">
    </div>
    <div id="tasks-table"></div>
    <div id="tasks-routines"></div>
  </section>
  </div>

  <section id="video-page"></section>
</div>

<script>
let STATE = null;
let CAL_WEEK = 'all';
let FORMAT_FILTER = 'all';

function setWeek(wk) {
  CAL_WEEK = wk;
  renderCalendar();
}

function setFormat(fmt, btn) {
  FORMAT_FILTER = fmt;
  document.querySelectorAll('#fmt-tabs .tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  renderAll();
}

function matchFormat(isLong) {
  if (FORMAT_FILTER === 'long') return isLong;
  if (FORMAT_FILTER === 'short') return !isLong;
  return true;
}

function setTab(id, btn) {
  document.querySelectorAll('#main-tabs .tab').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('tab-' + id).classList.add('active');
}

function fmtDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function badgeForCalendar(b) {
  if (b === 're_upload') return '<span class="badge b-crit">Re-render + Re-upload</span>';
  if (b === 'published') return '<span class="badge b-ready">Publicado YT</span>';
  if (b === 'scheduled') return '<span class="badge b-sched">Agendado YT</span>';
  if (b === 'ready') return '<span class="badge b-ready">MP4 Pronto</span>';
  if (b === 'preflight_ok') return '<span class="badge b-warn">Preflight OK</span>';
  return '<span class="badge b-prod">Em produção</span>';
}

function badgeForStage(stage, label) {
  const map = {
    rendering: 'b-sched', re_render: 'b-crit', ready_upload: 'b-ready',
    scheduled: 'b-sched', uploaded_private: 'b-warn', in_html: 'b-prod',
    pre_prod: 'b-prod', published: 'b-ready', images_only: 'b-muted', empty: 'b-muted'
  };
  return `<span class="badge ${map[stage] || 'b-muted'}">${label}</span>`;
}

function renderCalendar() {
  const el = document.getElementById('tab-cal');
  const weeks = STATE.weeks || [];
  const fmtItems = STATE.calendar.filter(s => matchFormat(s.kind.toLowerCase().includes('longo')));
  const weekBtns = [
    `<button class="tab ${CAL_WEEK === 'all' ? 'active' : ''}" onclick="setWeek('all')">Todas <span class="cnt">${fmtItems.length}</span></button>`,
    ...weeks.map(w => {
      const wCnt = fmtItems.filter(s => s.week === w.id).length;
      return `<button class="tab ${CAL_WEEK === w.id ? 'active' : ''}" onclick="setWeek('${w.id}')">${w.label} <span class="cnt">${wCnt}</span></button>`;
    })
  ].join('');

  const filtered = CAL_WEEK === 'all'
    ? fmtItems
    : fmtItems.filter(s => s.week === CAL_WEEK);

  const pipeMap = Object.fromEntries((STATE.pipeline || []).map(p => [p.path, p]));
  const rows = filtered.map(s => {
    const isLong = s.kind.toLowerCase().includes('longo');
    const rowCls = [s.isToday ? 'today' : '', s.badge === 're_upload' ? 'row-crit' : '', s.episodePath ? 'clickable' : ''].join(' ').trim();
    const dayClean = s.day.replace('(Hoje)', '').trim();
    const clickAttr = s.episodePath ? `onclick="openVideo('${s.episodePath.replace(/'/g, "\\'")}')"` : '';
    const p = s.episodePath ? pipeMap[s.episodePath] : null;
    const st = (p && p.steps) || {};
    const chips = [
      ['ROT', st.script ? 'on' : ''],
      ['ÁUD', st.audio ? 'on' : ''],
      ['IMG', st.images ? 'on' : ''],
      ['HTML', st.html ? 'on' : ''],
      ['MP4', (p && p.mp4Stale) ? 'warn' : (st.mp4 ? 'on' : '')],
      ['YT', st.youtube ? 'yt' : '']
    ].map(([lbl, cls]) => `<span class="step-chip ${cls}">${lbl}</span>`).join('');
    const stBadge = p ? badgeForStage(p.stage, p.stageLabel) : badgeForCalendar(s.badge);
    return `
      <tr class="${rowCls}" ${clickAttr}>
        <td>
          <strong>${s.date}</strong>${s.isToday ? '<span class="today-pill">HOJE</span>' : ''}
          <div class="mono">${dayClean}</div>
        </td>
        <td><strong>${s.timeLocal}</strong><div class="mono">${s.timeUs}</div></td>
        <td><span class="kind-pill ${isLong ? 'long' : ''}">${s.kind}</span></td>
        <td>
          <div style="font-weight:500">${s.titleCell}</div>
          ${s.episodePath ? `<div class="mono">${s.episodePath}</div>` : ''}
        </td>
        <td><div class="stepper">${chips}</div></td>
        <td>
          ${stBadge}
          <div style="font-size:12px;color:var(--muted);margin-top:5px">${s.statusText}</div>
        </td>
      </tr>`;
  }).join('');

  const next = STATE.nextUp.length
    ? `<div class="next-box"><h3>Backlist (Semana 3+)</h3><ul>${STATE.nextUp.map(x => `<li>${x}</li>`).join('')}</ul></div>`
    : '';

  el.innerHTML = `
    <div class="filters" style="margin-bottom:14px">
      <div class="tabs">${weekBtns}</div>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Data</th><th>Horário</th><th>Formato</th><th>Episódio / Pasta</th><th>Progresso (6 etapas)</th><th>Status</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6">Sem itens no CALENDAR.md</td></tr>'}</tbody>
      </table>
    </div>
    ${next}
  `;
}

function renderPipe() {
  const series = document.getElementById('f-series').value;
  const stage = document.getElementById('f-stage').value;
  const q = document.getElementById('f-search').value.toLowerCase().trim();

  const items = STATE.pipeline.filter(p =>
    matchFormat(!p.isShort) &&
    (!series || p.series === series) &&
    (!stage || p.stage === stage) &&
    (!q || p.path.toLowerCase().includes(q) || p.stageLabel.toLowerCase().includes(q))
  );

  const rows = items.map(p => {
    const st = p.steps;
    const chips = [
      ['ROT', st.script ? 'on' : ''],
      ['ÁUD', st.audio ? 'on' : ''],
      ['IMG', st.images ? 'on' : ''],
      ['HTML', st.html ? 'on' : ''],
      ['MP4', p.mp4Stale ? 'warn' : (st.mp4 ? 'on' : '')],
      ['YT', st.youtube ? 'yt' : '']
    ].map(([lbl, cls]) => `<span class="step-chip ${cls}">${lbl}</span>`).join('');

    const agenda = p.calendar ? `${p.calendar.date} · ${p.calendar.timeLocal}` : '—';
    const yt = p.youtube
      ? `<a href="${p.youtube.url}" target="_blank" onclick="event.stopPropagation()" style="color:var(--sky);text-decoration:none;font-weight:500">${p.youtube.id} ↗</a>`
      : '—';

    const alertBadge = (p.alerts && p.alerts.length)
      ? ` <span class="badge b-warn" title="${escHtml(p.alerts.join('\n'))}">⚠ ${p.alerts.length} alerta${p.alerts.length > 1 ? 's' : ''}</span>`
      : '';
    return `<tr class="clickable" tabindex="0" data-path="${escHtml(p.path)}" onclick="openVideo(this.dataset.path)" onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openVideo(this.dataset.path);}">
      <td><strong>${escHtml(p.path)}</strong>${alertBadge}${p.mp4Name ? `<div class="mono">${escHtml(p.mp4Name)}</div>` : ''}</td>
      <td><span class="kind-pill">${escHtml(p.series)}</span></td>
      <td><div class="stepper">${chips}</div></td>
      <td>${badgeForStage(p.stage, p.stageLabel)}</td>
      <td class="mono">${agenda}</td>
      <td class="mono">${yt}</td>
    </tr>`;
  }).join('');

  document.getElementById('pipe-table').innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Episódio</th><th>Série</th><th>Progresso (6 etapas)</th><th>Etapa Atual</th><th>Agenda</th><th>YouTube</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6">Nenhum episódio encontrado para esse filtro.</td></tr>'}</tbody>
      </table>
    </div>
  `;
}

function escHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function cleanCommentText(raw) {
  return escHtml(String(raw || '').replace(/<br\s*\/?>/gi, ' ').replace(/<[^>]*>/g, '').trim());
}

let YT_VIEW = 'grid';

function setYtView(mode, btn) {
  YT_VIEW = mode;
  document.querySelectorAll('#yt-view-tabs .tab').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderYouTube();
}

function renderYouTube() {
  const stripEl = document.getElementById('yt-strip-wrap');
  const contentEl = document.getElementById('yt-content');
  if (!contentEl) return;

  const ch = STATE.youtube.channel || {};
  const ca = STATE.youtube.channelAnalytics || {};
  const subs = Number(ch.subscribers || 0);
  const totalViews = Number(ch.totalViews || 0);
  const videoCount = Number(ch.videoCount || 0);
  const watchHours = Number(ca.estimatedMinutesWatched || 0) / 60;
  const fmtInt = n => Number(n || 0).toLocaleString('pt-BR');
  const fmtDec = n => Number(n || 0).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const pctNum = (val, target) => Math.min(100, Math.max(0, (val / target) * 100));
  const pctCss = (val, target) => pctNum(val, target).toFixed(1);
  const pctPt = (val, target) => fmtDec(pctNum(val, target));
  const lagNote = (totalViews === 0 && videoCount > 0)
    ? '<div class="yt-lag-note">Analytics API leva 24–48 h para consolidar views e horas após os primeiros uploads públicos.</div>'
    : (STATE.youtube.analyticsScopeGranted === false
        ? '<div class="yt-lag-note">Escopo yt-analytics.readonly pendente — rode python tools/yt_sync.py --auth-analytics.</div>'
        : '');

  if (stripEl) {
    const wasOpen = Boolean(stripEl.querySelector('details[open]'));
    stripEl.innerHTML = `<details class="yt-strip"${wasOpen ? ' open' : ''}>
      <summary>
        <div class="yt-strip-stats">
          <span class="yt-strip-item"><strong>${fmtInt(subs)}</strong> inscritos</span>
          <span class="yt-strip-item"><strong>${fmtInt(totalViews)}</strong> views</span>
          <span class="yt-strip-item"><strong>${fmtInt(videoCount)}</strong> públicos</span>
          <span class="yt-strip-item"><strong>${fmtDec(watchHours)} h</strong> assistidas</span>
        </div>
        <div class="yt-strip-right">
          <span class="mono">YPP N1: ${fmtInt(subs)}/500 · ${fmtDec(watchHours)}/3.000 h</span>
          <span class="mono">N2: ${fmtInt(subs)}/1.000 · ${fmtDec(watchHours)}/4.000 h</span>
          <span class="yt-strip-caret">▸</span>
        </div>
      </summary>
      <div class="yt-strip-body">
        ${lagNote}
        <div class="ypp-grid">
          <div class="ypp-card">
            <div class="ypp-head"><span>YPP Nível 1 (Clubes / Shopping)</span><span class="mono">Meta 500 · 3.000 h</span></div>
            <div class="ypp-metric">
              <div class="ypp-row"><span>Inscritos</span><span>${fmtInt(subs)}/500 (${pctPt(subs, 500)}%)</span></div>
              <div class="ypp-bar"><div class="ypp-fill" style="width:${pctCss(subs, 500)}%"></div></div>
            </div>
            <div class="ypp-metric">
              <div class="ypp-row"><span>Horas assistidas (desde 2025-01-01)</span><span>${fmtDec(watchHours)}/3.000 h (${pctPt(watchHours, 3000)}%)</span></div>
              <div class="ypp-bar"><div class="ypp-fill orange" style="width:${pctCss(watchHours, 3000)}%"></div></div>
            </div>
          </div>
          <div class="ypp-card">
            <div class="ypp-head"><span>YPP Nível 2 (AdSense + Mid-Rolls)</span><span class="mono">Meta 1.000 · 4.000 h</span></div>
            <div class="ypp-metric">
              <div class="ypp-row"><span>Inscritos</span><span>${fmtInt(subs)}/1.000 (${pctPt(subs, 1000)}%)</span></div>
              <div class="ypp-bar"><div class="ypp-fill" style="width:${pctCss(subs, 1000)}%"></div></div>
            </div>
            <div class="ypp-metric">
              <div class="ypp-row"><span>Horas assistidas (desde 2025-01-01)</span><span>${fmtDec(watchHours)}/4.000 h (${pctPt(watchHours, 4000)}%)</span></div>
              <div class="ypp-bar"><div class="ypp-fill orange" style="width:${pctCss(watchHours, 4000)}%"></div></div>
            </div>
          </div>
        </div>
      </div>
    </details>`;
  }

  const stFilter = (document.getElementById('f-yt-status') || {}).value || '';
  const sortMode = (document.getElementById('f-yt-sort') || {}).value || 'schedule';
  const q = ((document.getElementById('f-yt-search') || {}).value || '').toLowerCase().trim();

  const statusKey = (v) => v.privacyStatus === 'public' ? 'public' : (v.publishAt ? 'scheduled' : 'private');
  const vids = (STATE.youtube.videos || []).filter(v => {
    if (!matchFormat(v.kind === 'long')) return false;
    if (stFilter && statusKey(v) !== stFilter) return false;
    if (q) {
      const hay = `${v.title || ''} ${v.id || ''} ${v.episodeSlug || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!vids.length) {
    contentEl.innerHTML = '<p style="color:var(--muted);padding:12px 0">Nenhum vídeo encontrado para este filtro.</p>';
    return;
  }

  const pipeByPath = {};
  const pipeByYtId = {};
  (STATE.pipeline || []).forEach(p => {
    pipeByPath[p.path] = p;
    if (p.youtube && p.youtube.id) {
      (pipeByYtId[p.youtube.id] = pipeByYtId[p.youtube.id] || []).push(p);
    }
  });
  const resolveEpisode = (v) => {
    if (v.episodeSlug && pipeByPath[v.episodeSlug]) return pipeByPath[v.episodeSlug];
    const matches = pipeByYtId[v.id] || [];
    if (!matches.length) return null;
    const wantLong = v.kind === 'long';
    return matches.find(p => (!p.isShort) === wantLong) || matches[0];
  };
  const relatedPendingByShort = {};
  (STATE.relatedChecklist || []).forEach(r => {
    if (r.status !== 'linked') relatedPendingByShort[r.shortPath] = r;
  });

  const icoEye = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>';
  const icoLike = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>';
  const icoMsg = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';

  const sortVids = (list, secKey) => list.slice().sort((a, b) => {
    if (sortMode === 'views') return Number(b.views || 0) - Number(a.views || 0);
    if (sortMode === 'recent') return new Date(b.publishedAt || 0) - new Date(a.publishedAt || 0);
    if (secKey === 'scheduled') return new Date(a.publishAt || 0) - new Date(b.publishAt || 0);
    return new Date(b.publishedAt || 0) - new Date(a.publishedAt || 0);
  });

  const thumbUrlFor = (v, linked) => (linked && linked.localThumbUrl) ? linked.localThumbUrl : (v.thumbnail || '');
  const fmtDur = (sec) => {
    const s = Number(sec || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m > 0 ? `${m}:${String(r).padStart(2, '0')}` : `${r}s`;
  };
  const badgeForYt = (v, floating = false) => {
    const fl = floating ? ' float-badge' : '';
    if (v.privacyStatus === 'public') return `<span class="badge b-ready${fl}">Público</span>`;
    if (v.publishAt) return `<span class="badge b-sched${fl}">Agendado · ${fmtDate(v.publishAt)}</span>`;
    return `<span class="badge b-warn${fl}">Privado</span>`;
  };

  const renderCard = (v) => {
    const linked = resolveEpisode(v);
    const isShort = v.kind !== 'long';
    const thumb = thumbUrlFor(v, linked);
    const likes = Number(v.likes || 0);
    const commentCnt = Number(v.comments || 0);
    const views = Number(v.views || 0);
    const recent = Array.isArray(v.recentComments) ? v.recentComments : [];
    const commentsHtml = recent.length
      ? `<details class="yt-comments">
           <summary>Comentários recentes (${recent.length})</summary>
           <div class="yt-comments-list">${recent.map(cm => `
             <div class="yt-comment-item">
               <div class="yt-comment-meta"><span>${escHtml(cm.author || 'Viewer')}</span><span>${fmtDate(cm.publishedAt)} · ${Number(cm.likes || 0)} likes</span></div>
               <div class="yt-comment-text">${cleanCommentText(cm.text)}</div>
             </div>`).join('')}
           </div>
         </details>`
      : '';
    const epBtn = linked
      ? `<button data-path="${escHtml(linked.path)}" onclick="openVideo(this.dataset.path)">Episódio</button>`
      : '';
    const rvPending = linked ? relatedPendingByShort[linked.path] : (v.episodeSlug ? relatedPendingByShort[v.episodeSlug] : null);
    const rvBadge = rvPending
      ? `<span class="badge b-warn" title="Vincular Related Video no YouTube Studio">${rvPending.targetYtId ? `Related → ${escHtml(rvPending.targetYtId)}` : 'Related pendente'}</span>`
      : '';

    if (isShort) {
      return `<div class="yt-card-short">
        <div class="yt-thumb-short">
          ${thumb ? `<img src="${escHtml(thumb)}" alt="" loading="lazy">` : ''}
        </div>
        <div class="yt-body">
          <div class="yt-top-row">
            ${badgeForYt(v, false)}
            <span class="mono">${fmtDur(v.durationSeconds)}</span>
          </div>
          <div class="yt-title">${escHtml(v.title)}</div>
          <div class="yt-stats">
            <span title="Views">${icoEye} ${fmtInt(views)}</span>
            <span title="Likes">${icoLike} ${fmtInt(likes)}</span>
            <span title="Comentários">${icoMsg} ${fmtInt(commentCnt)}</span>
            <span class="mono" style="margin-left:auto">${escHtml(v.id)}</span>
          </div>
          ${rvBadge ? `<div>${rvBadge}</div>` : ''}
          ${commentsHtml}
          <div class="yt-links">
            ${epBtn}
            <a href="${escHtml(v.url)}" target="_blank" rel="noopener">YT ↗</a>
            <a href="https://studio.youtube.com/video/${encodeURIComponent(v.id)}/edit" target="_blank" rel="noopener">Studio ↗</a>
          </div>
        </div>
      </div>`;
    }

    return `<div class="yt-card">
      <div class="yt-thumb">
        ${thumb ? `<img src="${escHtml(thumb)}" alt="" loading="lazy">` : ''}
        ${badgeForYt(v, true)}
      </div>
      <div class="yt-body">
        <div class="yt-title">${escHtml(v.title)}</div>
        <div class="yt-meta">
          <span class="mono">${escHtml(v.id)} · ${fmtDur(v.durationSeconds)}</span>
        </div>
        <div class="yt-stats">
          <span title="Views">${icoEye} ${fmtInt(views)}</span>
          <span title="Likes">${icoLike} ${fmtInt(likes)}</span>
          <span title="Comentários">${icoMsg} ${fmtInt(commentCnt)}</span>
        </div>
        ${rvBadge ? `<div>${rvBadge}</div>` : ''}
        ${commentsHtml}
        <div class="yt-links">
          ${epBtn}
          <a href="${escHtml(v.url)}" target="_blank" rel="noopener">YouTube ↗</a>
          <a href="https://studio.youtube.com/video/${encodeURIComponent(v.id)}/edit" target="_blank" rel="noopener">Studio ↗</a>
        </div>
      </div>
    </div>`;
  };

  const renderListTable = (items) => {
    const rows = items.map(v => {
      const linked = resolveEpisode(v);
      const isShort = v.kind !== 'long';
      const thumb = thumbUrlFor(v, linked);
      const rvPending = linked ? relatedPendingByShort[linked.path] : (v.episodeSlug ? relatedPendingByShort[v.episodeSlug] : null);
      const dtLabel = v.publishAt ? fmtDate(v.publishAt) : fmtDate(v.publishedAt);
      const canOpen = Boolean(linked);
      return `<tr${canOpen ? ` class="clickable" tabindex="0" data-path="${escHtml(linked.path)}" onclick="openVideo(this.dataset.path)" onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openVideo(this.dataset.path);}"` : ''}>
        <td>${thumb ? `<img class="yt-list-thumb${isShort ? ' short' : ''}" src="${escHtml(thumb)}" alt="" loading="lazy">` : '—'}</td>
        <td>
          <strong>${escHtml(v.title)}</strong>
          <div class="mono">${escHtml(v.id)}${rvPending ? ` · <span style="color:#FDE047">Related → ${escHtml(rvPending.targetYtId || 'pendente')}</span>` : ''}</div>
        </td>
        <td><span class="kind-pill${!isShort ? ' long' : ''}">${isShort ? 'Short' : 'Longo'}</span></td>
        <td class="mono">${fmtDur(v.durationSeconds)}</td>
        <td class="mono">${dtLabel}</td>
        <td class="mono">${fmtInt(v.views)}v · ${fmtInt(v.likes)}l · ${fmtInt(v.comments)}c</td>
        <td><span class="yt-list-actions">
          <a class="inline-ext" href="${escHtml(v.url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">YT ↗</a>
          <a class="inline-ext" href="https://studio.youtube.com/video/${encodeURIComponent(v.id)}/edit" target="_blank" rel="noopener" onclick="event.stopPropagation()">Studio ↗</a>
        </span></td>
      </tr>`;
    }).join('');
    return `<div class="table-wrap"><table>
      <thead><tr><th>Capa</th><th>Título / ID</th><th>Formato</th><th>Dur.</th><th>Data</th><th>Métricas</th><th>Ações</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
  };

  const sections = [
    ['scheduled', 'Agendados', ''],
    ['public', 'Públicos no ar', 'pub'],
    ['private', 'Privados sem agenda', 'priv'],
  ];

  const htmlParts = [];
  sections.forEach(([secKey, label, cls]) => {
    const group = sortVids(vids.filter(v => statusKey(v) === secKey), secKey);
    if (!group.length) return;
    htmlParts.push(`<div class="yt-sec-head ${cls}"><h3>${label} <span class="badge b-muted">${group.length}</span></h3></div>`);
    if (YT_VIEW === 'list') {
      htmlParts.push(renderListTable(group));
      return;
    }
    const longs = group.filter(v => v.kind === 'long');
    const shorts = group.filter(v => v.kind !== 'long');
    if (longs.length && shorts.length) {
      htmlParts.push(`<div class="yt-sublabel">Longos (16:9) · ${longs.length}</div><div class="grid-yt">${longs.map(renderCard).join('')}</div>`);
      htmlParts.push(`<div class="yt-sublabel">Shorts (9:16) · ${shorts.length}</div><div class="grid-yt-shorts">${shorts.map(renderCard).join('')}</div>`);
    } else if (longs.length) {
      htmlParts.push(`<div class="grid-yt">${longs.map(renderCard).join('')}</div>`);
    } else {
      htmlParts.push(`<div class="grid-yt-shorts">${shorts.map(renderCard).join('')}</div>`);
    }
  });

  contentEl.innerHTML = htmlParts.join('');
}

function labelSocialStatus(st) {
  if (st === 'published') return 'Publicado';
  if (st === 'scheduled') return 'Agendado';
  if (st === 'draft') return 'Rascunho';
  if (st === 'blocked_auth') return 'Auth pendente';
  return st || 'desconhecido';
}

function badgeForSocialStatus(st) {
  const lbl = escHtml(labelSocialStatus(st));
  if (st === 'published') return `<span class="badge b-ready">${lbl}</span>`;
  if (st === 'scheduled') return `<span class="badge b-sched">${lbl}</span>`;
  if (st === 'draft') return `<span class="badge b-warn">${lbl}</span>`;
  if (st === 'blocked_auth') return `<span class="badge b-crit">${lbl}</span>`;
  return `<span class="badge b-muted">${lbl}</span>`;
}

async function toggleRelated(shortPath, linked) {
  await fetch('/api/related-toggle', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ shortPath, linked })
  });
  await loadState();
}

async function syncSocial() {
  const btn = document.getElementById('sync-social-btn');
  if (!btn) return;
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Sincronizando...';
  try {
    await fetch('/api/sync-social', { method: 'POST' });
    await loadState();
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

async function setTaskStatus(id, status) {
  await fetch('/api/task-status', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id, status })
  });
  await loadState();
}

async function addTask() {
  const inp = document.getElementById('new-task-title');
  const title = (inp && inp.value || '').trim();
  if (!title) return;
  const owner = (document.getElementById('new-task-owner') || {}).value || 'user';
  const priority = (document.getElementById('new-task-prio') || {}).value || 'medium';
  inp.value = '';
  await fetch('/api/task-add', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, owner, priority })
  });
  await loadState();
}

function badgeForRelatedStatus(r) {
  if (r.status === 'linked') return `<span class="badge b-ready">${escHtml(r.label)}</span>`;
  if (r.status === 'linked_waiting') return `<span class="badge b-sched">${escHtml(r.label)}</span>`;
  if (r.status === 'pending_studio') return `<span class="badge b-warn">${escHtml(r.label)}</span>`;
  if (r.status === 'pending_upload') return `<span class="badge b-prod">${escHtml(r.label)}</span>`;
  return `<span class="badge b-muted">${escHtml(r.label)}</span>`;
}

function renderDistribution() {
  const sumEl = document.getElementById('dist-summary');
  const relEl = document.getElementById('dist-related');
  const tblEl = document.getElementById('dist-table');
  const updEl = document.getElementById('dist-updated');
  if (!sumEl || !relEl || !tblEl) return;

  const sq = STATE.socialQueue || { summary: {}, items: [] };
  const allItems = sq.items || [];
  const fmtItems = allItems.filter(it => {
    if (FORMAT_FILTER === 'long') return it.kind === 'long';
    if (FORMAT_FILTER === 'short') return it.kind === 'short';
    return true;
  });
  const hiddenPosts = allItems.filter(it => it.kind === 'post').length;
  const pipePaths = new Set((STATE.pipeline || []).map(p => p.path));

  if (updEl) {
    const fmtHint = FORMAT_FILTER === 'all'
      ? ''
      : ` · Filtro ativo: ${FORMAT_FILTER === 'long' ? 'Longos' : 'Shorts'}${hiddenPosts ? ` (${hiddenPosts} post(s) do X oculto(s))` : ''}`;
    updEl.textContent = `ops/social_queue.json · Atualizado: ${sq.updatedAt ? fmtDate(sq.updatedAt) : '—'}${fmtHint}`;
  }

  // Dynamic status filter options (rebuild only when changed)
  const stSel = document.getElementById('f-dist-status');
  if (stSel) {
    const prevSt = stSel.value;
    const knownSt = Array.from(new Set(allItems.map(it => String(it.status || 'unknown')))).sort();
    const nextHtml = '<option value="">Todos os status</option>' + knownSt.map(s => `<option value="${escHtml(s)}">${escHtml(labelSocialStatus(s))}</option>`).join('');
    if (stSel.dataset.optsKey !== nextHtml) {
      stSel.innerHTML = nextHtml;
      stSel.dataset.optsKey = nextHtml;
      if (knownSt.includes(prevSt)) stSel.value = prevSt;
    }
  }

  const platMeta = [
    ['youtube', 'YouTube', 'yt'],
    ['tiktok', 'TikTok', 'tt'],
    ['x', 'X (Twitter)', 'x'],
  ];
  const rawSummary = sq.summary || {};
  sumEl.innerHTML = `<div class="dist-grid">${platMeta.map(([key, label, cls]) => {
    const pFiltered = fmtItems.filter(it => it.platform === key);
    const statusMap = {};
    pFiltered.forEach(it => {
      const k = String(it.status || 'unknown');
      statusMap[k] = (statusMap[k] || 0) + 1;
    });
    const baseNote = (rawSummary[key] || {}).blockedNote || null;
    const noteCnt = Number((rawSummary[key] || {}).blockedNoteCount || 0);
    const isBlocked = (statusMap.blocked_auth || 0) > 0;
    const chips = Object.entries(statusMap)
      .map(([k, v]) => `<span class="badge ${k === 'published' ? 'b-ready' : k === 'scheduled' ? 'b-sched' : k === 'draft' ? 'b-warn' : k === 'blocked_auth' ? 'b-crit' : 'b-muted'}">${escHtml(labelSocialStatus(k))}: ${Number(v)}</span>`)
      .join('') || `<span class="badge b-muted">0 no filtro</span>`;
    return `<div class="dist-card ${isBlocked ? 'blocked' : cls}">
      <div class="dist-card-head"><strong>${escHtml(label)}</strong><span class="val">${pFiltered.length}</span></div>
      <div class="dist-chips">${chips}</div>
      ${baseNote && isBlocked ? `<div class="dist-note">${escHtml(baseNote)}${noteCnt > 1 ? ` (+${noteCnt - 1} nota(s))` : ''}</div>` : ''}
    </div>`;
  }).join('')}</div>`;

  const relRows = STATE.relatedChecklist || [];
  const pendingCount = relRows.filter(r => r.status !== 'linked').length;
  const relBody = relRows.map(r => {
    const canOpen = pipePaths.has(r.shortPath);
    const shortCell = canOpen
      ? `<strong>${escHtml(r.shortPath)}</strong>`
      : escHtml(r.shortPath);
    const shortYt = r.shortYtId
      ? `<span class="mono">${escHtml(r.shortYtId)} · ${escHtml(r.shortPrivacy || '')}</span> <a class="inline-ext" href="https://studio.youtube.com/video/${encodeURIComponent(r.shortYtId)}/edit" target="_blank" rel="noopener" onclick="event.stopPropagation()">Studio ↗</a>`
      : '<span class="mono">não enviado</span>';
    const targetParts = [];
    if (r.targetPath) targetParts.push(escHtml(r.targetPath));
    if (r.targetYtId) targetParts.push(`<span class="mono">${escHtml(r.targetYtId)}</span> <a class="inline-ext" href="https://studio.youtube.com/video/${encodeURIComponent(r.targetYtId)}/edit" target="_blank" rel="noopener" onclick="event.stopPropagation()">Studio ↗</a>`);
    const targetCell = targetParts.join('<br>') || '<span class="mono">—</span>';
    const relBtn = r.status === 'linked'
      ? `<button class="copy-btn" onclick="event.stopPropagation();toggleRelated('${escHtml(r.shortPath)}', false)">Desmarcar</button>`
      : (r.shortYtId && r.targetYtId ? `<button class="copy-btn" onclick="event.stopPropagation();toggleRelated('${escHtml(r.shortPath)}', true)">Marcar ligado ✓</button>` : '');
    return `<tr${canOpen ? ` class="clickable" tabindex="0" data-path="${escHtml(r.shortPath)}" onclick="openVideo(this.dataset.path)" onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openVideo(this.dataset.path);}"` : ''}>
      <td class="mono">${escHtml(r.date)}</td>
      <td>${shortCell}</td>
      <td>${targetCell}</td>
      <td>${shortYt}</td>
      <td>${badgeForRelatedStatus(r)}${relBtn ? `<div style="margin-top:6px">${relBtn}</div>` : ''}</td>
    </tr>`;
  }).join('');

  relEl.innerHTML = `
    <div class="section-head">
      <h3>Checklist Related Video (Shorts Tipo 3 → Longo)</h3>
      <span class="mono">${pendingCount} pendente(s) de ${relRows.length} · API do YT não retorna esse vínculo</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Data</th><th>Short (Tipo 3)</th><th>Longo Alvo</th><th>Short no YT</th><th>Status</th></tr></thead>
        <tbody>${relBody || '<tr><td colspan="5">Nenhum Short Tipo 3 encontrado no calendário.</td></tr>'}</tbody>
      </table>
    </div>
  `;

  const platF = (document.getElementById('f-dist-plat') || {}).value || '';
  const stF = (document.getElementById('f-dist-status') || {}).value || '';
  const q = ((document.getElementById('f-dist-search') || {}).value || '').toLowerCase().trim();
  const filtered = fmtItems.filter(it => {
    if (platF && it.platform !== platF) return false;
    if (stF && it.status !== stF) return false;
    if (q) {
      const hay = `${it.id || ''} ${it.episodeSlug || ''} ${it.externalId || ''} ${it.note || ''} ${it.text || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  window._DIST_TEXTS = [];
  const qRows = filtered.map(it => {
    const canOpen = it.episodeSlug && pipePaths.has(it.episodeSlug);
    const copyParts = [];
    if (it.text) {
      const idx = window._DIST_TEXTS.push(String(it.text)) - 1;
      copyParts.push(`<button class="copy-btn" data-tidx="${idx}" onclick="event.stopPropagation();copyText(this, window._DIST_TEXTS[Number(this.dataset.tidx)])">Copiar texto</button>`);
    }
    const metaRight = it.externalId
      ? (it.platform === 'youtube'
          ? `<span class="mono">${escHtml(it.externalId)}</span> <a class="inline-ext" href="https://www.youtube.com/watch?v=${encodeURIComponent(it.externalId)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">YT ↗</a> <a class="inline-ext" href="https://studio.youtube.com/video/${encodeURIComponent(it.externalId)}/edit" target="_blank" rel="noopener" onclick="event.stopPropagation()">Studio ↗</a>`
          : `<span class="mono">${escHtml(it.externalId)}</span>`)
      : (it.note ? `<div class="dist-cell-note">${escHtml(it.note)}</div>` : '<span class="mono">—</span>');
    const platLabel = it.platform === 'youtube' ? 'YouTube' : it.platform === 'tiktok' ? 'TikTok' : it.platform === 'x' ? 'X' : (it.platform || '—');
    return `<tr${canOpen ? ` class="clickable" tabindex="0" data-path="${escHtml(it.episodeSlug)}" onclick="openVideo(this.dataset.path)" onkeydown="if(event.target===this&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openVideo(this.dataset.path);}"` : ''}>
      <td class="mono">${fmtDate(it.scheduledFor)}</td>
      <td><span class="kind-pill">${escHtml(platLabel)}</span></td>
      <td class="mono">${escHtml(it.kind || '—')}</td>
      <td>${canOpen ? `<strong>${escHtml(it.episodeSlug)}</strong>` : escHtml(it.episodeSlug || it.id || '—')}</td>
      <td>${badgeForSocialStatus(it.status)}</td>
      <td>${metaRight}${copyParts.length ? `<div style="margin-top:6px">${copyParts.join(' ')}</div>` : ''}</td>
    </tr>`;
  }).join('');

  tblEl.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Agenda</th><th>Rede</th><th>Tipo</th><th>Episódio</th><th>Status</th><th>ID / Nota</th></tr></thead>
        <tbody>${qRows || '<tr><td colspan="6">Nenhum item encontrado para esse filtro.</td></tr>'}</tbody>
      </table>
    </div>
  `;
}

function renderTasks() {
  const sumEl = document.getElementById('tasks-summary');
  const el = document.getElementById('tasks-table');
  const routEl = document.getElementById('tasks-routines');
  if (!el) return;
  const ownerF = (document.getElementById('f-task-owner') || {}).value || '';
  const stF = (document.getElementById('f-task-status') || {}).value;
  const q = ((document.getElementById('f-task-search') || {}).value || '').toLowerCase().trim();
  const tasks = STATE.tasks || [];

  if (sumEl) {
    const openUser = tasks.filter(t => t.owner === 'user' && t.status !== 'done').length;
    const openClaude = tasks.filter(t => t.owner === 'claude' && t.status !== 'done').length;
    const openAgency = tasks.filter(t => t.owner === 'agency' && t.status !== 'done').length;
    const doneCnt = tasks.filter(t => t.status === 'done').length;
    sumEl.innerHTML = `<div class="dist-grid" style="margin-bottom:14px">
      <div class="dist-card x"><div class="dist-card-head"><strong>Você (Abertas)</strong><span class="val">${openUser}</span></div></div>
      <div class="dist-card tt"><div class="dist-card-head"><strong>Claude (Abertas)</strong><span class="val">${openClaude}</span></div></div>
      <div class="dist-card yt"><div class="dist-card-head"><strong>Concluídas</strong><span class="val">${doneCnt}</span></div><div class="dist-note">Agência abertas: ${openAgency}</div></div>
    </div>`;
  }

  const pipePaths = (STATE.pipeline || []).map(p => p.path);
  const filtered = tasks.filter(t => {
    if (ownerF && t.owner !== ownerF) return false;
    if (stF === 'open' && t.status === 'done') return false;
    if (stF && stF !== 'open' && t.status !== stF) return false;
    if (q) {
      const hay = `${t.id || ''} ${t.owner || ''} ${t.title || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const rows = filtered.map(t => {
    const stCls = t.status === 'done' ? 'b-ready' : t.status === 'in_progress' ? 'b-sched' : 'b-warn';
    const stLabel = t.status === 'done' ? 'Concluída' : t.status === 'in_progress' ? 'Em andamento' : 'Pendente';
    const prCls = t.priority === 'high' ? 'b-crit' : 'b-muted';
    const prLabel = t.priority === 'high' ? 'Alta' : t.priority === 'low' ? 'Baixa' : 'Média';
    const ownerLabel = t.owner === 'user' ? 'Você' : t.owner === 'claude' ? 'Claude' : t.owner === 'agency' ? 'Agência' : (t.owner || '—');
    const titleStr = String(t.title || '');
    const matchedEps = pipePaths.filter(p => titleStr.includes(p) || titleStr.includes(p.split('/').pop())).slice(0, 6);
    const epChips = matchedEps.length
      ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:6px">${matchedEps.map(ep => `<button class="copy-btn" onclick="openVideo('${escHtml(ep)}')">${escHtml(ep)} ↗</button>`).join('')}</div>`
      : '';
    const actBtns = t.status === 'done'
      ? `<button class="copy-btn" onclick="setTaskStatus('${escHtml(t.id)}','pending')">Reabrir</button>`
      : `${t.status === 'pending' ? `<button class="copy-btn" onclick="setTaskStatus('${escHtml(t.id)}','in_progress')">Iniciar</button> ` : ''}<button class="copy-btn" onclick="setTaskStatus('${escHtml(t.id)}','done')">Concluir ✓</button>`;
    return `<tr>
      <td class="mono">${escHtml(t.id || '—')}</td>
      <td><span class="kind-pill">${escHtml(ownerLabel)}</span></td>
      <td><span class="badge ${prCls}">${escHtml(prLabel)}</span></td>
      <td><span class="badge ${stCls}">${escHtml(stLabel)}</span></td>
      <td style="text-wrap:pretty">${escHtml(titleStr)}${epChips}</td>
      <td style="white-space:nowrap">${actBtns}</td>
    </tr>`;
  }).join('');

  el.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>ID</th><th>Dono</th><th>Prioridade</th><th>Status</th><th>Tarefa (ops/tasks.json)</th><th>Ação</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6">Nenhuma tarefa encontrada para esse filtro.</td></tr>'}</tbody>
      </table>
    </div>
  `;

  if (routEl) {
    const routines = STATE.routines || [];
    routEl.innerHTML = routines.length ? `
      <div class="next-box" style="margin-top:16px">
        <h3>Rotinas Automáticas (ops/tasks.json)</h3>
        <ul>${routines.map(r => `<li><strong>${escHtml(r.id)}</strong> · <span class="mono">${escHtml(r.schedule || '')}</span> · ${escHtml(r.owner || '')} (${escHtml(r.status || '')})</li>`).join('')}</ul>
      </div>
    ` : '';
  }
}

function renderAll() {
  if (!STATE) return;
  const c = STATE.counts;
  const cad = STATE.channel.cadence || {};
  const synced = STATE.youtube.syncedAt ? fmtDate(STATE.youtube.syncedAt) : 'nunca';
  document.title = `${STATE.channel.name} · Mission Control`;
  document.getElementById('ch-title').textContent = STATE.channel.name;
  document.getElementById('ch-handle').textContent = STATE.channel.handle;
  document.getElementById('ch-sub').textContent = `Meta: ${cad.longs_per_week || 2} Longos/sem + ${cad.shorts_per_day || 2} Shorts/dia · Sync YT: ${synced} · Atualizado: ${STATE.localClock}`;

  const rqPort = (STATE.ports && STATE.ports.renderQueue) || 8212;
  document.getElementById('rq-btn').textContent = `Fila de Render (:${rqPort}) ↗`;
  document.getElementById('rq-banner-link').href = `http://127.0.0.1:${rqPort}`;

  const sel = document.getElementById('f-series');
  const prevSeries = sel.value;
  const knownSeries = Array.from(new Set([...(STATE.channel.playlists || []), ...STATE.pipeline.map(p => p.series)])).filter(Boolean);
  sel.innerHTML = '<option value="">Todas as séries</option>' + knownSeries.map(s => `<option value="${s}">${s.replace(/-/g, ' ').replace(/\b\w/g, m => m.toUpperCase())}</option>`).join('');
  if (knownSeries.includes(prevSeries)) sel.value = prevSeries;

  document.getElementById('k-sched').textContent = `${c.scheduledYt}/${c.totalYt}`;
  document.getElementById('k-ready').textContent = c.readyUpload;
  document.getElementById('k-rerender').textContent = (c.reRender || 0) + (c.contentAlerts || 0);
  const krrSub = document.getElementById('k-rerender-sub');
  if (krrSub) krrSub.textContent = `${c.reRender || 0} re-render(s) · ${c.contentAlerts || 0} alerta(s) de fato/retenção`;
  document.getElementById('k-prod').textContent = c.inProd;

  document.getElementById('c-cal').textContent = STATE.calendar.filter(s => matchFormat(s.kind.toLowerCase().includes('longo'))).length;
  document.getElementById('c-pipe').textContent = STATE.pipeline.filter(p => matchFormat(!p.isShort)).length;
  document.getElementById('c-yt').textContent = (STATE.youtube.videos || []).filter(v => matchFormat(v.kind === 'long')).length;
  const distCnt = document.getElementById('c-dist');
  if (distCnt) distCnt.textContent = ((STATE.socialQueue && STATE.socialQueue.items) || []).filter(it => {
    if (FORMAT_FILTER === 'long') return it.kind === 'long';
    if (FORMAT_FILTER === 'short') return it.kind === 'short';
    return true;
  }).length;
  const tasksCnt = document.getElementById('c-tasks');
  if (tasksCnt) tasksCnt.textContent = c.openTasks || 0;

  const rb = document.getElementById('render-banner');
  if (STATE.activeRender) {
    rb.classList.add('show');
    document.getElementById('render-info').textContent =
      `${STATE.activeRender.frames} quadros · ${STATE.activeRender.mb} MB · ${STATE.activeRender.elapsedMin} min`;
  } else {
    rb.classList.remove('show');
  }

  renderCalendar();
  renderPipe();
  renderYouTube();
  renderDistribution();
  renderTasks();
}

async function loadState() {
  try {
    const res = await fetch('/api/state');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    STATE = await res.json();
    renderAll();
  } catch (e) {
    document.getElementById('ch-sub').textContent = 'Erro ao carregar estado: ' + (e && e.message ? e.message : e);
  }
}

async function syncYouTube() {
  const btn = document.getElementById('sync-btn');
  btn.disabled = true;
  btn.textContent = 'Sincronizando...';
  try {
    await fetch('/api/sync-yt', { method: 'POST' });
    await loadState();
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg> Sincronizar YouTube';
  }
}

function setVpTab(id, btn) {
  document.querySelectorAll('#vp-tabs .tab').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.vp-panel').forEach(p => p.style.display = 'none');
  btn.classList.add('active');
  document.getElementById('vp-tab-' + id).style.display = 'block';
}

async function openRenderQueue() {
  const rqPort = (STATE && STATE.ports && STATE.ports.renderQueue) || 8212;
  try { await fetch('/api/start-render-queue', { method: 'POST' }); } catch (e) {}
  window.open(`http://127.0.0.1:${rqPort}`, '_blank');
}

async function copyText(btn, text) {
  const old = btn.textContent;
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
  }
  btn.textContent = 'Copiado!';
  setTimeout(() => btn.textContent = old, 1400);
}

async function openFolder(btn, relPath) {
  const old = btn.textContent;
  btn.disabled = true;
  try {
    const res = await fetch('/api/open-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: relPath })
    });
    btn.textContent = res.ok ? 'Pasta aberta ✓' : 'Erro ao abrir';
  } catch (e) {
    btn.textContent = 'Erro ao abrir';
  } finally {
    btn.disabled = false;
    setTimeout(() => btn.textContent = old, 1600);
  }
}

async function runPreflight(btn, relPath) {
  const out = document.getElementById('preflight-out');
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Rodando...';
  out.style.display = 'block';
  out.style.borderColor = 'var(--sky)';
  out.textContent = 'Executando tools/preflight.py...';
  try {
    const res = await fetch('/api/preflight', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: relPath })
    });
    const data = await res.json();
    out.style.borderColor = data.ok ? 'var(--green)' : 'var(--yellow)';
    out.textContent = ((data.out || '') + (data.err ? '\n' + data.err : '')).trim() || (data.ok ? 'Preflight OK!' : 'Preflight falhou.');
  } catch (e) {
    out.style.borderColor = 'var(--red)';
    out.textContent = 'Erro ao executar preflight: ' + (e && e.message ? e.message : e);
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

async function openVideo(relPath) {
  const mv = document.getElementById('main-view');
  const vp = document.getElementById('video-page');
  mv.style.display = 'none';
  vp.classList.add('show');
  vp.innerHTML = '<div class="vp-card"><p style="color:var(--muted)">Carregando página do vídeo...</p></div>';
  history.replaceState(null, '', '#video=' + encodeURIComponent(relPath));
  window.scrollTo({ top: 0, behavior: 'smooth' });

  try {
    const res = await fetch('/api/episode?path=' + encodeURIComponent(relPath));
    if (!res.ok) throw new Error('Episódio não encontrado');
    const d = await res.json();
    const p = d.pipeline || {};
    const c = d.calendar;
    const yt = p.youtube;
    const st = p.steps || {};
    const seo = d.seo || {};
    const esc = escHtml;

    const title = (c && c.titleCell) || seo.titleA || (yt && yt.title) || d.path;
    const statusBadge = c ? badgeForCalendar(c.badge) : badgeForStage(p.stage || 'empty', p.stageLabel || 'Sem status');

    const ytBtns = yt
      ? `<a class="btn" href="${yt.url}" target="_blank">YouTube ↗</a>
         <a class="btn" href="https://studio.youtube.com/video/${yt.id}/edit" target="_blank">Studio ↗</a>`
      : '';

    const playerHtml = d.mp4Url
      ? `<video class="vp-player" controls preload="metadata" src="${d.mp4Url}"></video>
         <div class="mono" style="margin-top:8px">${d.mp4Name} · ${d.mp4SizeMb} MB${seo.lufs ? ' · ' + seo.lufs : ''}${seo.dbtp ? ' · ' + seo.dbtp : ''}</div>`
      : `<p style="color:var(--muted)">Nenhum MP4 final renderizado ainda nesta pasta.</p>`;

    const thumbsHtml = d.thumbs.length
      ? `<div class="vp-thumbs">${d.thumbs.map(t => `<div><img src="${t.url}" alt="${t.name}"><div class="mono" style="margin-top:4px">${t.name}</div></div>`).join('')}</div>`
      : `<p style="color:var(--muted)">Nenhuma thumbnail encontrada na pasta.</p>`;

    const chips = [
      ['ROT', st.script ? 'on' : ''], ['ÁUD', st.audio ? 'on' : ''], ['IMG', st.images ? 'on' : ''],
      ['HTML', st.html ? 'on' : ''], ['MP4', p.mp4Stale ? 'warn' : (st.mp4 ? 'on' : '')], ['YT', st.youtube ? 'yt' : '']
    ].map(([lbl, cls]) => `<span class="step-chip ${cls}">${lbl}</span>`).join('');

    const gatesHtml = (d.gates || []).map(g =>
      `<div class="gate-item"><span>${g.name}</span><span class="badge ${g.ok ? 'b-ready' : 'b-muted'}">${g.ok ? 'OK' : 'Pendente'}</span></div>`
    ).join('');

    let linksHtml = '';
    if (d.parentLong) {
      const pl = d.parentLong;
      linksHtml += `<div class="link-card" onclick="openVideo('${pl.path.replace(/'/g, "\\'")}')">
        <div><div class="mono">LONGO PRINCIPAL</div><strong>${pl.path}</strong></div>
        ${badgeForStage(pl.stage, pl.stageLabel)}
      </div>`;
    } else if (d.linkedShorts && d.linkedShorts.length) {
      linksHtml += d.linkedShorts.map(ls => `
        <div class="link-card" onclick="openVideo('${ls.path.replace(/'/g, "\\'")}')">
          <div><div class="mono">SHORT VINCULADO</div><strong>${ls.path}</strong></div>
          ${badgeForStage(ls.stage, ls.stageLabel)}
        </div>
      `).join('');
    } else {
      linksHtml = '<p style="color:var(--muted);font-size:13px">Nenhum vídeo vinculado detectado.</p>';
    }

    window._VP_COPY = {
      titleA: seo.titleA || '',
      titleB: seo.titleB || '',
      desc: seo.description || '',
      credits: seo.credits || ''
    };

    const seoBlocks = [
      seo.titleA ? `<div class="copy-row"><div><div class="mono">TÍTULO PRINCIPAL</div><strong>${esc(seo.titleA)}</strong></div><button class="copy-btn" onclick="copyText(this, window._VP_COPY.titleA)">Copiar</button></div>` : '',
      seo.titleB ? `<div class="copy-row"><div><div class="mono">TÍTULO B (TESTE A/B)</div><strong>${esc(seo.titleB)}</strong></div><button class="copy-btn" onclick="copyText(this, window._VP_COPY.titleB)">Copiar</button></div>` : '',
      seo.description ? `<div class="copy-row"><div style="flex:1"><div class="mono">DESCRIÇÃO SEO</div><div class="vp-pre" style="max-height:140px;margin-top:4px">${esc(seo.description)}</div></div><button class="copy-btn" onclick="copyText(this, window._VP_COPY.desc)">Copiar</button></div>` : '',
      seo.credits ? `<div class="copy-row"><div style="flex:1"><div class="mono">CRÉDITOS (NASA / ESA)</div><div class="vp-pre" style="max-height:120px;margin-top:4px">${esc(seo.credits)}</div></div><button class="copy-btn" onclick="copyText(this, window._VP_COPY.credits)">Copiar</button></div>` : '',
    ].join('') || '<p style="color:var(--muted)">Sem kit SEO estruturado em PUBLISH_KIT.md / EPISODE_BRIEF.md.</p>';

    const galleryHtml = d.gallery && d.gallery.length
      ? `<div class="gallery-grid">${d.gallery.map(g => `<img src="${g.url}" title="${g.name}" alt="${g.name}">`).join('')}</div>`
      : '<p style="color:var(--muted)">Nenhuma imagem em assets/images.</p>';

    const rendersHtml = d.renders && d.renders.length
      ? d.renders.map(r => `<div class="gate-item"><span class="mono">${r.name}</span><span class="mono">${r.sizeMb} MB</span></div>`).join('')
      : '<p style="color:var(--muted)">Nenhum arquivo em renders/.</p>';

    vp.innerHTML = `
      <div class="vp-top">
        <div>
          <button onclick="closeVideo()">← Voltar</button>
          <h2 class="vp-title">${esc(title)}</h2>
          <div class="mono" style="margin-top:4px">episodes/${d.path}</div>
        </div>
        <div class="actions">
          ${statusBadge}
          <button onclick="openFolder(this, '${d.path.replace(/'/g, "\\'")}')">Abrir Pasta</button>
          <button onclick="runPreflight(this, '${d.path.replace(/'/g, "\\'")}')">Rodar Preflight</button>
          ${ytBtns}
        </div>
      </div>

      <div class="tabs-bar">
        <nav class="tabs" id="vp-tabs">
          <button class="tab active" onclick="setVpTab('overview', this)">Visão Geral</button>
          <button class="tab" onclick="setVpTab('seo', this)">Roteiro &amp; SEO</button>
          <button class="tab" onclick="setVpTab('files', this)">Produção &amp; Arquivos</button>
        </nav>
      </div>

      <pre id="preflight-out" class="vp-card mono" style="display:none;white-space:pre-wrap;color:#CBD5E1"></pre>

      <div id="vp-tab-overview" class="vp-panel">
        <div class="vp-grid">
          <div>
            <div class="vp-card"><h3>Preview do Vídeo</h3>${playerHtml}</div>
            <div class="vp-card"><h3>Conexões (Longo ↔ Shorts)</h3>${linksHtml}</div>
          </div>
          <div>
            <div class="vp-card">
              <h3>Resumo &amp; Agenda</h3>
              <div class="vp-kv">
                <span>Etapa</span><span>${p.stageLabel || '—'}</span>
                <span>Progresso</span><span class="stepper">${chips}</span>
                <span>Agenda</span><span>${c ? `${c.date} (${c.day}) · ${c.timeLocal}` : 'Sem data definida'}</span>
                <span>Formato</span><span>${c ? c.kind : (p.isShort ? 'Short / Reel (9:16)' : 'Longo (16:9)')}</span>
                <span>Arquivos</span><span class="mono">${d.counts.audioWavs} WAVs · ${d.counts.images} imagens</span>
                ${yt ? `<span>YouTube ID</span><span class="mono">${yt.id} (${yt.privacyStatus})</span>` : ''}
              </div>
              ${c ? `<div style="margin-top:10px;font-size:12.5px;color:var(--muted)">${c.statusText}</div>` : ''}
            </div>
            ${(p.alerts && p.alerts.length) ? `<div class="vp-card"><h3>Alertas antes de publicar (${p.alerts.length})</h3><div class="alert-list">${p.alerts.map(a => `<div class="alert-item">${esc(a)}</div>`).join('')}</div></div>` : ''}
            ${(p.reviewNotes && p.reviewNotes.length) ? `<div class="vp-card"><h3>Notas de revisão (${p.reviewNotes.length})</h3><div class="alert-list">${p.reviewNotes.map(n => `<div class="alert-item" style="background:rgba(148,163,184,0.08);border-color:var(--border);color:#CBD5E1">${esc(n)}</div>`).join('')}</div></div>` : ''}
            <div class="vp-card"><h3>Portões (Gates 1–3)</h3>${gatesHtml}</div>
            <div class="vp-card"><h3>Miniaturas / Capas</h3>${thumbsHtml}</div>
          </div>
        </div>
      </div>

      <div id="vp-tab-seo" class="vp-panel" style="display:none">
        <div class="vp-grid">
          <div>
            <div class="vp-card"><h3>Roteiro / Narração</h3>${d.scriptText ? `<div class="vp-pre">${esc(d.scriptText)}</div>` : '<p style="color:var(--muted)">Sem script.txt ou narration.json nesta pasta.</p>'}</div>
          </div>
          <div>
            <div class="vp-card"><h3>Kit de Publicação (Copiar)</h3>${seoBlocks}</div>
            ${seo.scores && seo.scores.length ? `<div class="vp-card"><h3>Scores Editoriais</h3><div class="mono">${seo.scores.join(' · ')}</div></div>` : ''}
          </div>
        </div>
      </div>

      <div id="vp-tab-files" class="vp-panel" style="display:none">
        <div class="vp-grid">
          <div>
            <div class="vp-card"><h3>Galeria de Imagens (${d.gallery.length})</h3>${galleryHtml}</div>
            ${d.briefText ? `<div class="vp-card"><h3>Brief / Spec</h3><div class="vp-pre" style="max-height:320px">${esc(d.briefText)}</div></div>` : ''}
          </div>
          <div>
            <div class="vp-card"><h3>Renders MP4</h3>${rendersHtml}</div>
            ${d.reviewText ? `<div class="vp-card"><h3>Review Técnico</h3><div class="vp-pre" style="max-height:320px">${esc(d.reviewText)}</div></div>` : ''}
          </div>
        </div>
      </div>
    `;
  } catch (err) {
    vp.innerHTML = `<div class="vp-card"><button onclick="closeVideo()">← Voltar</button><p style="color:var(--red);margin-top:12px">Erro ao carregar episódio: ${err.message}</p></div>`;
  }
}

function closeVideo() {
  document.getElementById('video-page').classList.remove('show');
  document.getElementById('video-page').innerHTML = '';
  document.getElementById('main-view').style.display = 'block';
  history.replaceState(null, '', '#');
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && document.getElementById('video-page').classList.contains('show')) closeVideo();
});

loadState().then(() => {
  if (location.hash.startsWith('#video=')) {
    openVideo(decodeURIComponent(location.hash.slice(7)));
  }
});
setInterval(loadState, 15000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, content_type: str, body: bytes):
        try:
            self.send_response(code)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _serve_static(self, base_dir: Path, rel_path: str, cache_max_age: int = 0):
        clean = unquote(rel_path).lstrip("/")
        if not clean or ".." in clean:
            self._send(403, "text/plain", b"Forbidden")
            return
        target = (base_dir / clean).resolve()
        if not target.is_file() or base_dir.resolve() not in target.parents:
            self._send(404, "text/plain", b"Not found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        size = target.stat().st_size
        rng = self.headers.get("Range")
        try:
            if rng and rng.startswith("bytes="):
                parts = rng[6:].split("-", 1)
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
                end = min(end, size - 1)
                length = max(0, end - start + 1)
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with target.open("rb") as f:
                    f.seek(start)
                    self.wfile.write(f.read(length))
            else:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(size))
                if cache_max_age > 0:
                    self.send_header("Cache-Control", f"public, max-age={cache_max_age}")
                self.end_headers()
                with target.open("rb") as f:
                    while True:
                        chunk = f.read(262144)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/state":
            self._send(200, "application/json", json.dumps(get_state()).encode("utf-8"))
        elif parsed.path == "/api/episode":
            qs = parse_qs(parsed.query)
            rel = (qs.get("path") or [""])[0]
            detail = get_episode_detail(rel)
            if detail is None:
                self._send(404, "application/json", b'{"error":"not found"}')
            else:
                self._send(200, "application/json", json.dumps(detail).encode("utf-8"))
        elif parsed.path.startswith("/media/"):
            self._serve_static(EPISODES_DIR, parsed.path[len("/media/"):])
        elif parsed.path.startswith("/brand/"):
            self._serve_static(BRAND_DIR, parsed.path[len("/brand/"):], cache_max_age=3600)
        else:
            self._send(200, "text/html", HTML.encode("utf-8"))

    def do_POST(self):
        if self.path == "/api/sync-yt":
            proc = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "yt_sync.py")],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=45,
            )
            _STATE_CACHE["data"] = None
            payload = {"ok": proc.returncode == 0, "out": proc.stdout, "err": proc.stderr}
            self._send(200 if proc.returncode == 0 else 500, "application/json", json.dumps(payload).encode("utf-8"))
        elif self.path == "/api/sync-social":
            outputs = []
            for sname in ("yt_sync.py", "tiktok_sync.py", "x_sync.py"):
                sp = ROOT / "tools" / sname
                if sp.is_file():
                    p = subprocess.run([sys.executable, str(sp)], cwd=str(ROOT), capture_output=True, text=True, timeout=45)
                    outputs.append(f"{sname}: rc={p.returncode}")
            _STATE_CACHE["data"] = None
            self._send(200, "application/json", json.dumps({"ok": True, "out": "\n".join(outputs)}).encode("utf-8"))
        elif self.path == "/api/related-toggle":
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            spath = str(body.get("shortPath") or "").strip()
            linked = bool(body.get("linked"))
            rfile = OPS_DIR / "related_links.json"
            rdata = _read_json(rfile, {})
            if not isinstance(rdata, dict):
                rdata = {}
            if linked:
                rdata[spath] = True
            else:
                rdata.pop(spath, None)
            rfile.write_text(json.dumps(rdata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            _STATE_CACHE["data"] = None
            self._send(200, "application/json", b'{"ok":true}')
        elif self.path == "/api/task-status":
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            tid = str(body.get("id") or "").strip()
            new_st = str(body.get("status") or "").strip()
            if new_st not in ("pending", "in_progress", "done"):
                self._send(400, "application/json", b'{"error":"invalid status"}')
                return
            tfile = OPS_DIR / "tasks.json"
            tdata = _read_json(tfile, {})
            for t in tdata.get("tasks", []):
                if t.get("id") == tid:
                    t["status"] = new_st
                    break
            tfile.write_text(json.dumps(tdata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            _STATE_CACHE["data"] = None
            self._send(200, "application/json", b'{"ok":true}')
        elif self.path == "/api/task-add":
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            title = str(body.get("title") or "").strip()
            if not title:
                self._send(400, "application/json", b'{"error":"empty title"}')
                return
            owner = str(body.get("owner") or "user").strip()
            prio = str(body.get("priority") or "medium").strip()
            tfile = OPS_DIR / "tasks.json"
            tdata = _read_json(tfile, {"tasks": []})
            tasks = tdata.setdefault("tasks", [])
            nums = [int(m.group(1)) for t in tasks for m in [re.match(r"M0-(\d+)$", str(t.get("id") or ""))] if m]
            new_id = f"M0-{(max(nums) + 1) if nums else 1:02d}"
            new_task = {"id": new_id, "owner": owner, "title": title, "status": "pending", "priority": prio}
            tasks.insert(0, new_task)
            tfile.write_text(json.dumps(tdata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            _STATE_CACHE["data"] = None
            self._send(200, "application/json", json.dumps({"ok": True, "task": new_task}).encode("utf-8"))
        elif self.path == "/api/start-render-queue":
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.4)
                up = sock.connect_ex(("127.0.0.1", RENDER_QUEUE_PORT)) == 0
            if not up:
                subprocess.Popen(
                    [sys.executable, str(ROOT / "tools" / "fila_render.py")],
                    cwd=str(ROOT),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(0.5)
            self._send(200, "application/json", b'{"ok":true}')
        elif self.path in ("/api/open-folder", "/api/preflight"):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            rel = str(body.get("path") or "").strip("/").replace("\\", "/")
            target = (EPISODES_DIR / rel).resolve() if rel and ".." not in rel else None
            if not target or not target.is_dir() or EPISODES_DIR.resolve() not in target.parents:
                self._send(404, "application/json", b'{"error":"invalid path"}')
                return
            if self.path == "/api/open-folder":
                if hasattr(os, "startfile"):
                    os.startfile(str(target))
                else:
                    subprocess.Popen(["explorer", str(target)])
                self._send(200, "application/json", b'{"ok":true}')
            else:
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "tools" / "preflight.py"), str(target)],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                _STATE_CACHE["data"] = None
                payload = {"ok": proc.returncode == 0, "out": proc.stdout, "err": proc.stderr}
                self._send(200, "application/json", json.dumps(payload).encode("utf-8"))
        else:
            self._send(404, "text/plain", b"Not found")

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"{_CFG_INIT.get('name', 'Channel')} Dashboard listening on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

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

        pipeline.append(
            {
                "series": series,
                "path": rel,
                "name": proj.name,
                "isShort": series == "shorts" or rel.endswith("/short") or series == "standalone",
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


def _expand_long_alias(raw: str, known_paths: set[str]) -> str | None:
    """Resolve short aliases like 'ca/ep02', 'pe/ep06', or 'ep-02-falcon-heavy' to episode rel paths."""
    val = (raw or "").strip().strip("`.,;:)(")
    if not val:
        return None
    if val in known_paths:
        return val
    cfg = _read_json(ROOT / "channel.json", {})
    prefixes: dict[str, str] = {}
    for pl in cfg.get("playlists", []):
        if pl in ("shorts", "standalone"):
            continue
        parts = [w for w in pl.split("-") if w]
        if len(parts) >= 2:
            abbr = "".join(w[0] for w in parts) + "/"
            prefixes.setdefault(abbr, pl + "/")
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
                    target_path = _expand_long_alias(token, known_paths)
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
        if explicit_rel:
            rv_status = "linked"
            rv_label = "Registrado"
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
    related_checklist = build_related_checklist(cal_slots, pipeline, yt_videos, sq_items)

    platform_summary: dict[str, dict] = {}
    for plat in ("youtube", "tiktok", "x"):
        plat_items = [it for it in sq_items if it.get("platform") == plat]
        status_counts: dict[str, int] = {}
        blocked_note: str | None = None
        for it in plat_items:
            st_key = str(it.get("status") or "unknown")
            status_counts[st_key] = status_counts.get(st_key, 0) + 1
            if st_key == "blocked_auth" and not blocked_note and it.get("note"):
                blocked_note = str(it.get("note"))
        platform_summary[plat] = {
            "total": len(plat_items),
            "statuses": status_counts,
            "blockedNote": blocked_note,
        }

    counts = {
        "scheduledYt": sum(1 for v in yt_videos if v.get("publishAt")),
        "totalYt": len(yt_videos),
        "readyUpload": sum(1 for p in pipeline if p["stage"] == "ready_upload"),
        "reRender": sum(1 for p in pipeline if p["stage"] == "re_render"),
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

  /* Header */
  header {
    display: flex; justify-content: space-between; align-items: center;
    gap: 16px; flex-wrap: wrap; margin-bottom: 24px;
    padding-bottom: 20px; border-bottom: 1px solid var(--border);
  }
  .brand { display: flex; align-items: center; gap: 14px; }
  .logo {
    width: 42px; height: 42px; border-radius: 12px;
    background: linear-gradient(135deg, rgba(56,189,248,0.18), rgba(249,115,22,0.12));
    border: 1px solid rgba(56, 189, 248, 0.35);
    display: grid; place-items: center; color: var(--sky);
    box-shadow: 0 0 24px rgba(56, 189, 248, 0.14);
  }
  .brand h1 {
    font-family: 'Space Grotesk', system-ui, sans-serif;
    font-size: 21px; font-weight: 700; letter-spacing: -0.02em;
    display: flex; align-items: center; gap: 10px;
    text-wrap: balance;
  }
  .handle-pill {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 500;
    color: var(--sky); background: rgba(56, 189, 248, 0.1);
    border: 1px solid rgba(56, 189, 248, 0.25);
    padding: 2px 8px; border-radius: 999px;
  }
  .brand p { color: var(--muted); font-size: 12.5px; margin-top: 3px; text-wrap: pretty; }

  .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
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

  /* YouTube Summary & YPP Bar */
  .yt-summary {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 16px 18px; margin-bottom: 18px;
    display: flex; flex-direction: column; gap: 14px;
  }
  .yt-summary-top {
    display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap;
  }
  .yt-summary-stats {
    display: flex; gap: 22px; flex-wrap: wrap; align-items: baseline;
  }
  .yt-stat-box .lbl {
    font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted);
  }
  .yt-stat-box .val {
    font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 20px; font-weight: 700;
    color: var(--text); font-variant-numeric: tabular-nums; margin-top: 2px;
  }
  .yt-stat-box .val span { color: var(--muted); font-size: 12px; font-weight: 500; }
  .yt-lag-note { font-size: 12px; color: var(--muted); text-wrap: pretty; }
  .ypp-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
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
  .yt-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    overflow: hidden; display: flex; flex-direction: column;
    transition: transform 0.18s ease-out, border-color 0.18s ease;
  }
  .yt-card:hover { transform: translateY(-2px); border-color: rgba(148,163,184,0.3); }
  .yt-thumb { position: relative; aspect-ratio: 16 / 9; background: #020617; overflow: hidden; }
  .yt-thumb img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    outline: 1px solid oklch(1 0 0 / 0.1); outline-offset: -1px;
  }
  .yt-thumb .float-badge { position: absolute; top: 10px; left: 10px; backdrop-filter: blur(8px); }
  .yt-body { padding: 14px 16px; display: flex; flex-direction: column; gap: 10px; flex: 1; }
  .yt-title { font-weight: 600; font-size: 14.5px; line-height: 1.35; text-wrap: balance; }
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
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <div class="logo" aria-hidden="true">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>
        </svg>
      </div>
      <div>
        <h1><span id="ch-title">Channel</span><span class="handle-pill" id="ch-handle">@Channel</span></h1>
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
    <div class="kpi yellow"><div class="lbl">Re-renders / Alertas</div><div class="val" id="k-rerender">-</div><div class="sub">Precisam re-upload ou render</div></div>
    <div class="kpi orange"><div class="lbl">Em Produção Ativa</div><div class="val" id="k-prod">-</div><div class="sub">Roteiro, áudio ou HTML</div></div>
  </section>

  <div class="tabs-bar">
    <nav class="tabs" id="main-tabs">
      <button class="tab active" onclick="setTab('cal', this)">Calendário <span class="cnt" id="c-cal">0</span></button>
      <button class="tab" onclick="setTab('pipe', this)">Etapas dos Episódios <span class="cnt" id="c-pipe">0</span></button>
      <button class="tab" onclick="setTab('yt', this)">YouTube <span class="cnt" id="c-yt">0</span></button>
      <button class="tab" onclick="setTab('dist', this)">Distribuição <span class="cnt" id="c-dist">0</span></button>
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
  <section id="tab-yt" class="panel"></section>
  <section id="tab-dist" class="panel">
    <div id="dist-summary"></div>
    <div id="dist-related"></div>
    <div class="section-head">
      <h3>Fila Multiplataforma</h3>
      <span class="mono" id="dist-updated">ops/social_queue.json</span>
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
        <option value="published">published</option>
        <option value="scheduled">scheduled</option>
        <option value="draft">draft</option>
        <option value="blocked_auth">blocked_auth</option>
      </select>
      <input id="f-dist-search" type="search" placeholder="Buscar episódio, ID ou nota..." oninput="renderDistribution()">
    </div>
    <div id="dist-table"></div>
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

    return `<tr class="clickable" onclick="openVideo('${p.path.replace(/'/g, "\\'")}')">
      <td><strong>${p.path}</strong>${p.mp4Name ? `<div class="mono">${p.mp4Name}</div>` : ''}</td>
      <td><span class="kind-pill">${p.series}</span></td>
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

function renderYouTube() {
  const el = document.getElementById('tab-yt');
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

  const summaryHtml = `<div class="yt-summary">
    <div class="yt-summary-top">
      <div class="yt-summary-stats">
        <div class="yt-stat-box"><div class="lbl">Inscritos</div><div class="val">${fmtInt(subs)}</div></div>
        <div class="yt-stat-box"><div class="lbl">Views Totais</div><div class="val">${fmtInt(totalViews)}</div></div>
        <div class="yt-stat-box"><div class="lbl">Vídeos Públicos</div><div class="val">${fmtInt(videoCount)}</div></div>
        <div class="yt-stat-box"><div class="lbl">Watch Time</div><div class="val">${fmtDec(watchHours)} <span>h · desde 2025-01-01</span></div></div>
      </div>
      ${lagNote}
    </div>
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
  </div>`;

  const vids = (STATE.youtube.videos || []).filter(v => matchFormat(v.kind === 'long'));
  if (!vids.length) {
    el.innerHTML = summaryHtml + '<p style="color:var(--muted)">Nenhum vídeo encontrado para este filtro. Clique em "Sincronizar YouTube" ou troque o formato.</p>';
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

  const cards = vids.map(v => {
    const isSched = Boolean(v.publishAt);
    const statusBadge = v.privacyStatus === 'public'
      ? '<span class="badge b-ready float-badge">Público</span>'
      : isSched
        ? `<span class="badge b-sched float-badge">Agendado · ${fmtDate(v.publishAt)}</span>`
        : '<span class="badge b-warn float-badge">Privado</span>';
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
    const linked = resolveEpisode(v);
    const epBtn = linked
      ? `<button data-path="${escHtml(linked.path)}" onclick="openVideo(this.dataset.path)">Episódio</button>`
      : '';
    const rvPending = linked ? relatedPendingByShort[linked.path] : (v.episodeSlug ? relatedPendingByShort[v.episodeSlug] : null);
    const rvBadge = rvPending
      ? `<span class="badge b-warn" title="Vincular Related Video no YouTube Studio">${rvPending.targetYtId ? `Related Video → ${escHtml(rvPending.targetYtId)}` : 'Related Video pendente'}</span>`
      : '';

    return `<div class="yt-card">
      <div class="yt-thumb">
        ${v.thumbnail ? `<img src="${escHtml(v.thumbnail)}" alt="">` : ''}
        ${statusBadge}
      </div>
      <div class="yt-body">
        <div class="yt-title">${escHtml(v.title)}</div>
        <div class="yt-meta">
          <span class="mono">${escHtml(v.id)} · ${escHtml(v.kind)} (${Number(v.durationSeconds || 0)}s)</span>
        </div>
        <div class="yt-stats">
          <span title="Views">${icoEye} ${views.toLocaleString('pt-BR')}</span>
          <span title="Likes">${icoLike} ${likes.toLocaleString('pt-BR')}</span>
          <span title="Comentários">${icoMsg} ${commentCnt.toLocaleString('pt-BR')}</span>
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
  }).join('');
  el.innerHTML = summaryHtml + `<div class="grid-yt">${cards}</div>`;
}

function badgeForSocialStatus(st) {
  if (st === 'published') return '<span class="badge b-ready">published</span>';
  if (st === 'scheduled') return '<span class="badge b-sched">scheduled</span>';
  if (st === 'draft') return '<span class="badge b-warn">draft</span>';
  if (st === 'blocked_auth') return '<span class="badge b-crit">blocked_auth</span>';
  return `<span class="badge b-muted">${escHtml(st || 'unknown')}</span>`;
}

function badgeForRelatedStatus(r) {
  if (r.status === 'linked') return `<span class="badge b-ready">${escHtml(r.label)}</span>`;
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
  const summary = sq.summary || {};
  const pipePaths = new Set((STATE.pipeline || []).map(p => p.path));
  if (updEl) {
    updEl.textContent = `ops/social_queue.json · Atualizado: ${sq.updatedAt ? fmtDate(sq.updatedAt) : '—'}`;
  }

  const platMeta = [
    ['youtube', 'YouTube', 'yt'],
    ['tiktok', 'TikTok', 'tt'],
    ['x', 'X (Twitter)', 'x'],
  ];
  sumEl.innerHTML = `<div class="dist-grid">${platMeta.map(([key, label, cls]) => {
    const ps = summary[key] || { total: 0, statuses: {}, blockedNote: null };
    const isBlocked = (ps.statuses || {}).blocked_auth > 0;
    const chips = Object.entries(ps.statuses || {})
      .map(([k, v]) => `<span class="badge ${k === 'published' ? 'b-ready' : k === 'scheduled' ? 'b-sched' : k === 'draft' ? 'b-warn' : k === 'blocked_auth' ? 'b-crit' : 'b-muted'}">${escHtml(k)}: ${Number(v)}</span>`)
      .join('') || '<span class="badge b-muted">0 itens</span>';
    return `<div class="dist-card ${isBlocked ? 'blocked' : cls}">
      <div class="dist-card-head"><strong>${escHtml(label)}</strong><span class="val">${Number(ps.total || 0)}</span></div>
      <div class="dist-chips">${chips}</div>
      ${ps.blockedNote ? `<div class="dist-note">${escHtml(ps.blockedNote)}</div>` : ''}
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
      ? `<span class="mono">${escHtml(r.shortYtId)} · ${escHtml(r.shortPrivacy || '')}</span>`
      : '<span class="mono">não enviado</span>';
    const targetParts = [];
    if (r.targetPath) targetParts.push(escHtml(r.targetPath));
    if (r.targetYtId) targetParts.push(`<span class="mono">${escHtml(r.targetYtId)}</span>`);
    const targetCell = targetParts.join('<br>') || '<span class="mono">—</span>';
    return `<tr${canOpen ? ` class="clickable" data-path="${escHtml(r.shortPath)}" onclick="openVideo(this.dataset.path)"` : ''}>
      <td class="mono">${escHtml(r.date)}</td>
      <td>${shortCell}</td>
      <td>${targetCell}</td>
      <td>${shortYt}</td>
      <td>${badgeForRelatedStatus(r)}</td>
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
  const filtered = (sq.items || []).filter(it => {
    if (platF && it.platform !== platF) return false;
    if (stF && it.status !== stF) return false;
    if (FORMAT_FILTER === 'long' && it.kind !== 'long') return false;
    if (FORMAT_FILTER === 'short' && it.kind !== 'short') return false;
    if (q) {
      const hay = `${it.id || ''} ${it.episodeSlug || ''} ${it.externalId || ''} ${it.note || ''} ${it.text || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const qRows = filtered.map(it => {
    const canOpen = it.episodeSlug && pipePaths.has(it.episodeSlug);
    const metaRight = it.externalId
      ? `<span class="mono">${escHtml(it.externalId)}</span>`
      : (it.note ? `<div class="dist-cell-note">${escHtml(it.note)}</div>` : '<span class="mono">—</span>');
    const platLabel = it.platform === 'youtube' ? 'YouTube' : it.platform === 'tiktok' ? 'TikTok' : it.platform === 'x' ? 'X' : (it.platform || '—');
    return `<tr${canOpen ? ` class="clickable" data-path="${escHtml(it.episodeSlug)}" onclick="openVideo(this.dataset.path)"` : ''}>
      <td class="mono">${fmtDate(it.scheduledFor)}</td>
      <td><span class="kind-pill">${escHtml(platLabel)}</span></td>
      <td class="mono">${escHtml(it.kind || '—')}</td>
      <td>${canOpen ? `<strong>${escHtml(it.episodeSlug)}</strong>` : escHtml(it.episodeSlug || it.id || '—')}</td>
      <td>${badgeForSocialStatus(it.status)}</td>
      <td>${metaRight}</td>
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
  document.getElementById('k-rerender').textContent = c.reRender;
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
        self.send_response(code)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_media(self, rel_media: str):
        clean = unquote(rel_media).lstrip("/")
        if not clean or ".." in clean:
            self._send(403, "text/plain", b"Forbidden")
            return
        target = (EPISODES_DIR / clean).resolve()
        if not target.is_file() or EPISODES_DIR.resolve() not in target.parents:
            self._send(404, "text/plain", b"Not found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        size = target.stat().st_size
        rng = self.headers.get("Range")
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
            self.end_headers()
            with target.open("rb") as f:
                while True:
                    chunk = f.read(262144)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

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
            self._serve_media(parsed.path[len("/media/"):])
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

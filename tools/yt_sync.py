#!/usr/bin/env python3
"""yt_sync.py — Sync YouTube channel, uploaded videos, and analytics into ops/youtube_sync.json.

Supports nested playlist episode folders (`episodes/<playlist>/<ep>`) and optional
audience retention curve fetching (`--with-retention`).

Usage:
  python tools/yt_sync.py
  python tools/yt_sync.py --since 2023-01-01 --with-retention
  python tools/yt_sync.py --auth-analytics
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parent.parent
CLIENT_SECRET = ROOT / "auth" / "client_secret.json"
TOKEN_FILE = ROOT / "auth" / "token.json"
OUT_FILE = ROOT / "ops" / "youtube_sync.json"
HISTORY_FILE = ROOT / "ops" / "youtube_history.json"
LINKS_FILE = ROOT / "ops" / "youtube_links.json"
SOCIAL_QUEUE_FILE = ROOT / "ops" / "social_queue.json"
AUDITS_FILE = ROOT / "ops" / "post_publish_audits.json"
UPLOAD_PACKS_FILE = ROOT / "ops" / "UPLOAD_PACKS.md"
CALENDAR_FILE = ROOT / "ops" / "CALENDAR.md"

SKIP_NAMES = {"_TEMPLATE", "_kit", "_bgm_samples", "_templates", "node_modules", "__pycache__"}

BASE_SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"


def load_credentials(auth_analytics: bool = False) -> Credentials:
    if auth_analytics:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(CLIENT_SECRET), BASE_SCOPES + [ANALYTICS_SCOPE]
        )
        creds = flow.run_local_server(port=0)
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        return creds

    if not TOKEN_FILE.exists():
        raise FileNotFoundError("token.json not found. Run: python tools/yt_upload.py --auth")

    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def parse_iso_duration(dur: str) -> int:
    """Convert ISO 8601 duration (e.g. PT6M0S) to total seconds."""
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    h = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return h * 3600 + mins * 60 + s


def discover_episode_folders() -> list[tuple[str, Path]]:
    """Return (rel_slug, Path) across nested playlist directories under episodes/."""
    episodes_dir = ROOT / "episodes"
    found: list[tuple[str, Path]] = []
    if not episodes_dir.is_dir():
        return found

    for d in sorted(episodes_dir.rglob("*")):
        if not d.is_dir():
            continue
        parts = d.relative_to(episodes_dir).parts
        if any(p.startswith(".") or p in SKIP_NAMES for p in parts):
            continue
        if (d / "assets").is_dir() or (d / "index.html").is_file() or (d / "SPEC.md").is_file() or (d / "publish.json").is_file():
            rel = d.relative_to(episodes_dir).as_posix()
            parent_rel = d.parent.relative_to(episodes_dir).as_posix() if d.parent != episodes_dir else ""
            if parent_rel and any(r == parent_rel for r, _ in found) and d.name != "short":
                continue
            found.append((rel, d))
    return found


def load_upload_pack_titles() -> dict[str, list[str]]:
    """Extract rel_slug -> [titles] from ops/UPLOAD_PACKS.md."""
    out: dict[str, list[str]] = {}
    if not UPLOAD_PACKS_FILE.is_file():
        return out
    text = UPLOAD_PACKS_FILE.read_text(encoding="utf-8", errors="ignore")

    for sec in re.split(r"(?=^##\s+)", text, flags=re.MULTILINE):
        first = sec.splitlines()[0] if sec.splitlines() else ""
        m_ep = re.search(r"episodes/([a-zA-Z0-9_/-]+)", first)
        if m_ep:
            rel = m_ep.group(1).strip("/")
            m_t = re.search(r"\*\*Title:\*\*\s*\n```(?:text)?\n(.*?)```", sec, re.DOTALL | re.IGNORECASE)
            if m_t:
                out.setdefault(rel, []).append(m_t.group(1).strip().splitlines()[0].strip())

    for line in text.splitlines():
        if not line.startswith("|") or "reel-" not in line:
            continue
        cols = [c.strip() for c in line.split("|")[1:-1]]
        idx = next((i for i, c in enumerate(cols) if "reel-" in c or "/short" in c), None)
        if idx is not None and idx + 1 < len(cols):
            slug_tok = cols[idx].strip("` ")
            title_tok = cols[idx + 1].strip("` ")
            if title_tok:
                out.setdefault(slug_tok, []).append(title_tok)
    return out


def load_calendar_id_links() -> dict[str, str]:
    """Map YouTube IDs referenced in ops/CALENDAR.md rows to episodeSlug."""
    mapping: dict[str, str] = {}
    if not CALENDAR_FILE.is_file():
        return mapping
    for line in CALENDAR_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.startswith("|") or "episodes/" not in line:
            continue
        m_ep = re.search(r"episodes/([a-zA-Z0-9_/-]+)", line)
        if not m_ep:
            continue
        rel = m_ep.group(1).strip("/")
        cols = [c.strip() for c in line.split("|")[1:-1]]
        if len(cols) >= 7:
            head = re.split(r"\b(?:ligar|liga ao|related video)\b", cols[6], flags=re.IGNORECASE)[0]
            for vid in re.findall(r"`([A-Za-z0-9_-]{11})`", head):
                mapping.setdefault(vid, rel)
    return mapping


def load_episode_titles(ep_folders: list[tuple[str, Path]]) -> dict[str, list[str]]:
    """Map episode rel_slug -> candidate titles from publish.json, briefs, and UPLOAD_PACKS.md."""
    mapping: dict[str, list[str]] = {}
    pack_titles = load_upload_pack_titles()

    for rel, ep in ep_folders:
        candidates: list[str] = []
        pj = ep / "publish.json"
        if pj.is_file():
            try:
                t = json.loads(pj.read_text(encoding="utf-8")).get("title")
                if t:
                    candidates.append(str(t).strip())
            except Exception:
                pass
        for fname in ("PUBLISH_KIT.md", "EPISODE_BRIEF.md", "SPEC.md"):
            fpath = ep / fname
            if fpath.is_file():
                text = fpath.read_text(encoding="utf-8", errors="ignore")
                candidates.extend(re.findall(r"`([^`\n]{12,95})`", text))
                m_h1 = re.search(r"^#\s*(?:SPEC|Episode Brief)\s*[—–-]\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
                if m_h1:
                    candidates.append(m_h1.group(1).replace("`", "").strip())

        candidates.extend(pack_titles.get(rel, []))
        candidates.extend(pack_titles.get(ep.name, []))
        if candidates:
            mapping[rel] = list(dict.fromkeys(candidates))
    return mapping


def load_youtube_links() -> dict[str, str]:
    if not LINKS_FILE.exists():
        return {}
    try:
        data = json.loads(LINKS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str) and v.strip()}
    except Exception:
        pass
    return {}


def load_social_queue_links() -> dict[str, str]:
    if not SOCIAL_QUEUE_FILE.exists():
        return {}
    mapping: dict[str, str] = {}
    try:
        data = json.loads(SOCIAL_QUEUE_FILE.read_text(encoding="utf-8"))
        for item in data.get("items", []):
            if item.get("platform") != "youtube":
                continue
            ext = item.get("externalId")
            slug = item.get("episodeSlug")
            if isinstance(ext, str) and ext.strip() and isinstance(slug, str) and slug.strip():
                mapping[ext.strip()] = slug.strip()
    except Exception:
        pass
    return mapping


def load_audit_links() -> dict[str, str]:
    if not AUDITS_FILE.exists():
        return {}
    mapping: dict[str, str] = {}
    try:
        data = json.loads(AUDITS_FILE.read_text(encoding="utf-8"))
        for audit in data.get("audits", []):
            vid = audit.get("youtubeId")
            slug = audit.get("episodeSlug")
            if isinstance(vid, str) and vid.strip() and isinstance(slug, str) and slug.strip():
                mapping[vid.strip()] = slug.strip()
    except Exception:
        pass
    return mapping


def extract_publish_state_ids(st: dict) -> set[str]:
    ids: set[str] = set()
    yt = st.get("youtube")
    if isinstance(yt, dict):
        for key in ("longId", "shortId"):
            val = yt.get(key)
            if isinstance(val, str) and val.strip():
                ids.add(val.strip())
        for sh in yt.get("shorts") or []:
            if isinstance(sh, dict):
                val = sh.get("id") or sh.get("videoId")
                if isinstance(val, str) and val.strip():
                    ids.add(val.strip())
    for key in ("long", "short"):
        sub = st.get(key)
        if isinstance(sub, dict):
            val = sub.get("videoId") or sub.get("id")
            if isinstance(val, str) and val.strip():
                ids.add(val.strip())
    for sh in st.get("shorts") or []:
        if isinstance(sh, dict):
            val = sh.get("videoId") or sh.get("id")
            if isinstance(val, str) and val.strip():
                ids.add(val.strip())
    prev = st.get("previousDraftPrivate")
    if isinstance(prev, dict):
        val = prev.get("longId") or prev.get("videoId")
        if isinstance(val, str) and val.strip():
            ids.add(val.strip())
    return ids


def _norm_title(s: str) -> str:
    return re.sub(r"\bshorts\b", "", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def match_episode_slug(
    video_id: str,
    title: str,
    ep_titles: dict[str, list[str]],
    publish_states: dict[str, dict],
    manual_links: dict[str, str] | None = None,
    queue_links: dict[str, str] | None = None,
    audit_links: dict[str, str] | None = None,
    calendar_links: dict[str, str] | None = None,
) -> str | None:
    links = manual_links if manual_links is not None else load_youtube_links()
    if video_id in links and links[video_id]:
        return links[video_id]
    for slug, st in publish_states.items():
        if video_id in extract_publish_state_ids(st):
            return slug
    if queue_links and video_id in queue_links:
        return queue_links[video_id]
    if audit_links and video_id in audit_links:
        return audit_links[video_id]
    if calendar_links and video_id in calendar_links:
        return calendar_links[video_id]

    norm_title = _norm_title(title)
    for slug, candidates in ep_titles.items():
        for c in candidates:
            norm_c = _norm_title(c)
            if len(norm_c) >= 8 and (norm_c in norm_title or norm_title in norm_c):
                return slug
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync YouTube channel & videos")
    parser.add_argument("--auth-analytics", action="store_true", help="Re-authenticate to include yt-analytics.readonly scope")
    parser.add_argument("--since", default=None, help="Analytics start date YYYY-MM-DD (default: channel creation date)")
    parser.add_argument("--with-retention", action="store_true", help="Fetch retention curves for top 5 & bottom 5 public videos")
    args = parser.parse_args()

    creds = load_credentials(auth_analytics=args.auth_analytics)
    scopes = list(creds.scopes or [])
    has_analytics = ANALYTICS_SCOPE in scopes

    yt = build("youtube", "v3", credentials=creds)
    ch_resp = yt.channels().list(mine=True, part="snippet,statistics,contentDetails").execute()
    items = ch_resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found for authorized account.")

    ch = items[0]
    ch_snippet = ch.get("snippet", {})
    ch_stats = ch.get("statistics", {})
    uploads_id = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")

    video_ids: list[str] = []
    if uploads_id:
        page_token: str | None = None
        while True:
            pl_kwargs: dict = {"playlistId": uploads_id, "part": "contentDetails", "maxResults": 50}
            if page_token:
                pl_kwargs["pageToken"] = page_token
            pl_resp = yt.playlistItems().list(**pl_kwargs).execute()
            video_ids.extend(it["contentDetails"]["videoId"] for it in pl_resp.get("items", []))
            page_token = pl_resp.get("nextPageToken")
            if not page_token:
                break

    ep_folders = discover_episode_folders()
    ep_titles = load_episode_titles(ep_folders)
    manual_links = load_youtube_links()
    queue_links = load_social_queue_links()
    audit_links = load_audit_links()
    calendar_links = load_calendar_id_links()
    publish_states: dict[str, dict] = {}
    for rel, ep in ep_folders:
        ps = ep / "publish_state.json"
        if ps.is_file():
            publish_states[rel] = json.loads(ps.read_text(encoding="utf-8"))

    videos: list[dict] = []
    for batch_start in range(0, len(video_ids), 50):
        batch_ids = video_ids[batch_start : batch_start + 50]
        v_resp = yt.videos().list(id=",".join(batch_ids), part="snippet,statistics,contentDetails,status").execute()
        for v in v_resp.get("items", []):
            vid = v["id"]
            snip = v.get("snippet", {})
            stats = v.get("statistics", {})
            cd = v.get("contentDetails", {})
            status = v.get("status", {})
            dur_sec = parse_iso_duration(cd.get("duration", ""))
            title = snip.get("title", "")
            slug = match_episode_slug(
                vid,
                title,
                ep_titles,
                publish_states,
                manual_links=manual_links,
                queue_links=queue_links,
                audit_links=audit_links,
                calendar_links=calendar_links,
            )

            comments_list: list[dict] = []
            if status.get("privacyStatus") in ("public", "unlisted"):
                try:
                    c_resp = yt.commentThreads().list(videoId=vid, part="snippet", maxResults=25, order="relevance").execute()
                    for item in c_resp.get("items", []):
                        top = item["snippet"]["topLevelComment"]["snippet"]
                        comments_list.append({
                            "id": item["id"],
                            "author": top.get("authorDisplayName"),
                            "text": top.get("textDisplay"),
                            "likes": int(top.get("likeCount", 0)),
                            "publishedAt": top.get("publishedAt"),
                        })
                except Exception:
                    pass

            videos.append({
                "id": vid,
                "title": title,
                "publishedAt": snip.get("publishedAt"),
                "publishAt": status.get("publishAt"),
                "privacyStatus": status.get("privacyStatus"),
                "durationSeconds": dur_sec,
                "kind": "short" if dur_sec > 0 and dur_sec <= 65 else "long",
                "thumbnail": snip.get("thumbnails", {}).get("high", {}).get("url") or snip.get("thumbnails", {}).get("default", {}).get("url"),
                "url": f"https://www.youtube.com/watch?v={vid}",
                "episodeSlug": slug,
                "views": int(stats.get("viewCount", 0)),
                "likes": int(stats.get("likeCount", 0)),
                "comments": int(stats.get("commentCount", 0)),
                "recentComments": comments_list,
                "analytics": None,
            })

    traffic_sources: list[dict] = []
    channel_analytics: dict | None = None
    start_date = args.since or (ch_snippet.get("publishedAt", "")[:10] if ch_snippet.get("publishedAt") else "2020-01-01")
    if has_analytics and videos:
        try:
            yta = build("youtubeAnalytics", "v2", credentials=creds)
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

            ch_ana_rep = yta.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=today,
                metrics="views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost",
            ).execute()
            ch_rows = ch_ana_rep.get("rows", [])
            if ch_rows:
                cr = ch_rows[0]
                channel_analytics = {
                    "since": start_date,
                    "views": cr[0],
                    "estimatedMinutesWatched": cr[1],
                    "averageViewDurationSec": cr[2],
                    "subscribersGained": cr[3],
                    "subscribersLost": cr[4],
                }

            rows_by_vid: dict[str, list] = {}
            start_index = 1
            while True:
                rep = yta.reports().query(
                    ids="channel==MINE",
                    startDate=start_date,
                    endDate=today,
                    metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained",
                    dimensions="video",
                    sort="-views",
                    maxResults=200,
                    startIndex=start_index,
                ).execute()
                batch_rows = rep.get("rows", [])
                for r in batch_rows:
                    rows_by_vid[r[0]] = r[1:]
                if len(batch_rows) < 200:
                    break
                start_index += 200

            for v in videos:
                if v["id"] in rows_by_vid:
                    r = rows_by_vid[v["id"]]
                    v["analytics"] = {
                        "views": r[0],
                        "estimatedMinutesWatched": r[1],
                        "averageViewDurationSec": r[2],
                        "averageViewPercentage": r[3],
                        "subscribersGained": r[4],
                    }

            if args.with_retention:
                pub_vids = sorted([v for v in videos if v.get("privacyStatus") == "public"], key=lambda x: x.get("views", 0), reverse=True)
                sample_vids = list({v["id"]: v for v in (pub_vids[:5] + pub_vids[-5:])}.values())
                for v in sample_vids:
                    try:
                        ret = yta.reports().query(
                            ids="channel==MINE",
                            startDate=start_date,
                            endDate=today,
                            dimensions="elapsedVideoTimeRatio",
                            metrics="audienceWatchRatio",
                            filters=f"video=={v['id']}",
                        ).execute()
                        ret_rows = ret.get("rows", [])
                        if ret_rows:
                            v["retentionCurve"] = [{"ratio": round(float(r[0]), 2), "watchRatio": round(float(r[1]), 4)} for r in ret_rows[::5]]
                    except Exception:
                        pass

            ts_rep = yta.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=today,
                metrics="views,estimatedMinutesWatched",
                dimensions="insightTrafficSourceType",
                sort="-views",
                maxResults=15,
            ).execute()
            for r in ts_rep.get("rows", []):
                traffic_sources.append({"source": r[0], "views": r[1], "minutesWatched": r[2]})
        except Exception as exc:
            print(f"warn: YouTube Analytics query skipped: {exc}")

    payload = {
        "syncedAt": datetime.now(timezone.utc).isoformat(),
        "analyticsScopeGranted": has_analytics,
        "scopes": scopes,
        "channel": {
            "id": ch.get("id"),
            "title": ch_snippet.get("title"),
            "customUrl": ch_snippet.get("customUrl"),
            "publishedAt": ch_snippet.get("publishedAt"),
            "avatar": ch_snippet.get("thumbnails", {}).get("default", {}).get("url"),
            "subscribers": int(ch_stats.get("subscriberCount", 0)),
            "totalViews": int(ch_stats.get("viewCount", 0)),
            "videoCount": int(ch_stats.get("videoCount", 0)),
        },
        "channelAnalytics": channel_analytics,
        "videos": videos,
        "trafficSources": traffic_sources,
    }

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    history: list[dict] = []
    if HISTORY_FILE.exists():
        try:
            history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            history = []
    snap = {
        "date": today_key,
        "subscribers": payload["channel"]["subscribers"],
        "totalViews": payload["channel"]["totalViews"],
        "videoCount": payload["channel"]["videoCount"],
        "syncedAt": payload["syncedAt"],
    }
    history = [h for h in history if h.get("date") != today_key]
    history.append(snap)
    history.sort(key=lambda h: h.get("date", ""))
    HISTORY_FILE.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    mapped_cnt = sum(1 for v in videos if v.get("episodeSlug"))
    print(f"Synced channel '{payload['channel']['title']}' ({len(videos)} videos, {mapped_cnt} mapped) -> {OUT_FILE}")


if __name__ == "__main__":
    main()

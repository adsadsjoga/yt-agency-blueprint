#!/usr/bin/env python3
"""yt_upload.py — Upload channel videos & thumbnails to YouTube via Data API v3.

Reads channel defaults (`youtube.channelId`, `youtube.categoryId`, `youtube.defaultTags`,
`language`) from channel.json and enforces a channel-ID lock before uploading.

Metadata lookup order for `--episode`:
  1. <episode_dir>/publish.json
  2. <episode_dir>/PUBLISH_KIT.md
  3. ops/UPLOAD_PACKS.md

Usage:
  python tools/yt_upload.py --auth
  python tools/yt_upload.py --whoami
  python tools/yt_upload.py --episode main-series/ep01 --kind long --dry-run
  python tools/yt_upload.py --episode shorts/reel-01-example --kind short --privacy private
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CLIENT_SECRET = ROOT / "auth" / "client_secret.json"
DEFAULT_TOKEN = ROOT / "auth" / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

_CFG = json.loads((ROOT / "channel.json").read_text(encoding="utf-8")) if (ROOT / "channel.json").is_file() else {}
DEFAULT_TAGS = _CFG.get("youtube", {}).get("defaultTags", [])
DEFAULT_CATEGORY = str(_CFG.get("youtube", {}).get("categoryId", "28"))
DEFAULT_LANG = str(_CFG.get("language", "en"))
EXPECTED_CHANNEL_ID = str(_CFG.get("youtube", {}).get("channelId", "")).strip()


def get_credentials(
    client_secret: Path,
    token_path: Path,
    force_auth: bool = False,
    open_browser: bool = True,
) -> Credentials:
    """Load cached OAuth credentials or run the local browser flow."""
    creds: Credentials | None = None
    if token_path.exists() and not force_auth:
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token and not force_auth:
            creds.refresh(Request())
        else:
            if not client_secret.exists():
                sys.exit(f"error: client_secret not found at {client_secret}")
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
            creds = flow.run_local_server(
                port=0,
                prompt="consent",
                open_browser=open_browser,
            )
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def resolve_episode_dir(ep_arg: str) -> Path:
    """Resolve `main-series/ep01`, `episodes/main-series/ep01`, or bare `reel-19-...`."""
    episodes_root = ROOT / "episodes"
    clean = ep_arg.strip().strip("/\\").replace("\\", "/")
    if clean.startswith("episodes/"):
        clean = clean[len("episodes/"):]
    direct = episodes_root / clean
    if direct.is_dir():
        return direct
    matches = [p for p in episodes_root.rglob(Path(clean).name) if p.is_dir() and not any(part.startswith(".") for part in p.parts)]
    if len(matches) == 1:
        return matches[0]
    return direct


def parse_publish_json(json_path: Path) -> dict:
    """Load structured publish metadata from publish.json."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    out: dict[str, object] = {}
    if data.get("title"):
        out["title"] = str(data["title"]).strip()
    if data.get("description"):
        out["description"] = str(data["description"]).strip()
    if isinstance(data.get("tags"), list) and data["tags"]:
        out["tags"] = [str(t).strip() for t in data["tags"] if str(t).strip()]
    if data.get("thumb"):
        tp = Path(str(data["thumb"]))
        out["thumb"] = tp if tp.is_absolute() else (json_path.parent / tp if (json_path.parent / tp).exists() else ROOT / tp)
    return out


def parse_publish_kit(kit_path: Path, kind: str) -> dict:
    """Extract title, description, thumbnail, and tags from PUBLISH_KIT.md."""
    text = kit_path.read_text(encoding="utf-8")
    result: dict[str, object] = {}

    if kind == "long":
        m_title = re.search(r"Primary Title[^\n]*\n\s*`([^`]+)`", text, re.IGNORECASE)
        if m_title:
            result["title"] = m_title.group(1).strip()

        m_desc = re.search(
            r"###\s*SEO Description\s*\n```(?:text)?\n(.*?)```",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if m_desc:
            result["description"] = m_desc.group(1).strip()

        m_thumb = re.search(r"(?:\*\*Thumbnail Asset:\*\*|\*\*Variant A:\*\*)\s*`([^`]+)`", text)
        if m_thumb:
            thumb_rel = Path(m_thumb.group(1).strip())
            result["thumb"] = ROOT / thumb_rel if not thumb_rel.is_absolute() else thumb_rel
    else:
        m_title = re.search(r"\*\*Short Title:\*\*\s*\n\s*`([^`]+)`", text, re.IGNORECASE)
        if m_title:
            result["title"] = m_title.group(1).strip()

        m_desc = re.search(
            r"\*\*Short Description:\*\*\s*\n\s*```(?:text)?\n(.*?)```",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if m_desc:
            lines = [line.lstrip() for line in m_desc.group(1).strip().splitlines()]
            result["description"] = "\n".join(lines)

    if "description" in result:
        hashtags = re.findall(r"#([A-Za-z0-9_]+)", str(result["description"]))
        if hashtags:
            result["tags"] = list(dict.fromkeys([h.lower() for h in hashtags] + DEFAULT_TAGS))

    return result


def parse_upload_packs(packs_path: Path, rel_slug: str, ep_name: str) -> dict:
    """Parse metadata for `rel_slug` or `ep_name` from ops/UPLOAD_PACKS.md."""
    if not packs_path.is_file():
        return {}
    text = packs_path.read_text(encoding="utf-8", errors="ignore")
    norm_rel = rel_slug.strip("/").replace("\\", "/")

    # 1. Check Long / Standalone section headers containing `episodes/<rel_slug>`
    sections = re.split(r"(?=^##\s+)", text, flags=re.MULTILINE)
    for sec in sections:
        header = sec.splitlines()[0] if sec.splitlines() else ""
        if f"episodes/{norm_rel}" in header or f"`{norm_rel}`" in header:
            res: dict[str, object] = {}
            m_t = re.search(r"\*\*Title:\*\*\s*\n```(?:text)?\n(.*?)```", sec, re.DOTALL | re.IGNORECASE)
            if m_t:
                res["title"] = m_t.group(1).strip().splitlines()[0].strip()
            m_d = re.search(r"\*\*Description:\*\*\s*\n```(?:text)?\n(.*?)```", sec, re.DOTALL | re.IGNORECASE)
            if m_d:
                res["description"] = m_d.group(1).strip()
            m_g = re.search(r"\*\*Tags:\*\*\s*\n```(?:text)?\n(.*?)```", sec, re.DOTALL | re.IGNORECASE)
            if m_g:
                res["tags"] = [t.strip() for t in m_g.group(1).split(",") if t.strip()]
            m_th = re.search(r"\*\*Thumbnail:\*\*\s*`([^`]+)`", sec, re.IGNORECASE)
            if m_th:
                res["thumbName"] = m_th.group(1).strip()
            if res:
                return res

    # 2. Check Shorts markdown tables (`| ... | reel-XX | title | desc | ... |`)
    for line in text.splitlines():
        if not line.startswith("|") or (norm_rel not in line and ep_name not in line):
            continue
        cols = [c.strip() for c in line.split("|")[1:-1]]
        if len(cols) < 4:
            continue
        # Find the folder cell index (col 0 in 4-col tables, col 1 in 5-col tables)
        folder_idx = next((i for i, c in enumerate(cols) if ep_name in c or norm_rel in c), None)
        if folder_idx is None or folder_idx + 2 >= len(cols):
            continue
        title = cols[folder_idx + 1].strip("` ")
        desc = cols[folder_idx + 2].strip()
        hashtags = re.findall(r"#([A-Za-z0-9_]+)", desc)
        tags = list(dict.fromkeys([h.lower() for h in hashtags] + DEFAULT_TAGS))
        return {"title": title, "description": desc, "tags": tags}

    return {}


def find_episode_video(ep_dir: Path, kind: str) -> Path | None:
    """Locate the newest rendered final MP4 for flat or nested episode folders."""
    search_roots = [ep_dir]
    if (ep_dir / kind).is_dir():
        search_roots.insert(0, ep_dir / kind)

    finals: list[Path] = []
    others: list[Path] = []
    for base in search_roots:
        for pat in ("renders/*_final.mp4", "delivery/*.mp4", "out/*.mp4", "*.mp4", "renders/*.mp4"):
            for p in base.glob(pat):
                if not p.is_file():
                    continue
                low = p.name.lower()
                if "preview" in low or "_raw" in low or ".hf-transaction-" in low:
                    continue
                if low.endswith("_final.mp4"):
                    finals.append(p)
                else:
                    others.append(p)

    ranked = sorted(finals or others, key=lambda p: p.stat().st_mtime, reverse=True)
    return ranked[0] if ranked else None


def verify_channel_lock(youtube, allow_mismatch: bool = False) -> tuple[str, str]:
    """Verify the authenticated YouTube channel and enforce channel.json lock."""
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        sys.exit("error: authenticated, but no YouTube channel found on this Google account.")
    ch = items[0]
    live_id = ch["id"]
    live_title = ch["snippet"]["title"]
    if EXPECTED_CHANNEL_ID and EXPECTED_CHANNEL_ID != live_id and not allow_mismatch:
        sys.exit(
            f"SAFETY STOP: Authenticated channel '{live_title}' ({live_id}) "
            f"does NOT match channel.json youtube.channelId ({EXPECTED_CHANNEL_ID})."
        )
    return live_id, live_title


def print_channel_info(youtube) -> None:
    """Print the authenticated YouTube channel title and ID."""
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        print("Authenticated, but no YouTube channel found on this Google account.")
        return
    for ch in items:
        mark = ""
        if EXPECTED_CHANNEL_ID:
            mark = " [MATCHES channel.json]" if ch["id"] == EXPECTED_CHANNEL_ID else f" [MISMATCH vs channel.json={EXPECTED_CHANNEL_ID}]"
        print(f"Authenticated channel: {ch['snippet']['title']} (id={ch['id']}){mark}")


def upload_video(
    youtube,
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    category_id: str,
    privacy: str,
    publish_at: str | None,
    made_for_kids: bool,
    thumb_path: Path | None,
    default_language: str = DEFAULT_LANG,
) -> str:
    """Upload video with resumable upload and optionally set thumbnail."""
    status_body: dict[str, object] = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": made_for_kids,
    }
    if publish_at:
        status_body["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags[:30],
            "categoryId": category_id,
            "defaultLanguage": default_language,
            "defaultAudioLanguage": default_language,
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    print(f"Uploading: {video_path.name} ({video_path.stat().st_size / (1024 * 1024):.1f} MB)")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  Progress: {int(status.progress() * 100)}%", flush=True)

    video_id = response["id"]
    print(f"Upload complete! Video ID: {video_id}")
    print(f"  Watch URL : https://www.youtube.com/watch?v={video_id}")
    print(f"  Studio URL: https://studio.youtube.com/video/{video_id}/edit")

    if thumb_path and thumb_path.exists():
        print(f"Uploading thumbnail: {thumb_path.name}")
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(str(thumb_path)),
        ).execute()
        print("Thumbnail set successfully.")

    return video_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload channel videos to YouTube.")
    parser.add_argument("--auth", action="store_true", help="Run OAuth login and verify channel.")
    parser.add_argument("--whoami", action="store_true", help="Verify saved token and print channel info.")
    parser.add_argument("--episode", help="Episode path under episodes/ (e.g. main-series/ep01 or shorts/reel-01-example)")
    parser.add_argument("--kind", choices=["long", "short"], default="long")
    parser.add_argument("--video", type=Path, help="Path to MP4 video file")
    parser.add_argument("--thumb", type=Path, help="Path to thumbnail PNG/JPG")
    parser.add_argument("--title", help="Video title (max 100 chars)")
    parser.add_argument("--description", help="Video description")
    parser.add_argument("--tags", help="Comma-separated tags")
    parser.add_argument("--category", default=DEFAULT_CATEGORY, help="YouTube category ID")
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    parser.add_argument("--publish-at", help="ISO 8601 UTC schedule time, e.g. 2026-12-06T15:00:00Z")
    parser.add_argument("--made-for-kids", action="store_true", default=False)
    parser.add_argument("--client-secret", type=Path, default=DEFAULT_CLIENT_SECRET)
    parser.add_argument("--token", type=Path, default=DEFAULT_TOKEN)
    parser.add_argument("--dry-run", action="store_true", help="Print resolved metadata without uploading")
    parser.add_argument("--no-browser", action="store_true", help="Print auth URL instead of opening browser")
    args = parser.parse_args()

    if args.auth or args.whoami:
        creds = get_credentials(
            args.client_secret,
            args.token,
            force_auth=args.auth,
            open_browser=not args.no_browser,
        )
        youtube = build("youtube", "v3", credentials=creds)
        print_channel_info(youtube)
        return

    meta: dict[str, object] = {}
    if args.episode:
        ep_dir = resolve_episode_dir(args.episode)
        rel_slug = ep_dir.relative_to(ROOT / "episodes").as_posix() if ep_dir.exists() and (ROOT / "episodes") in ep_dir.parents else args.episode

        pub_json = ep_dir / "publish.json"
        kit_path = ep_dir / "PUBLISH_KIT.md"
        if pub_json.is_file():
            meta.update(parse_publish_json(pub_json))
        elif kit_path.is_file():
            meta.update(parse_publish_kit(kit_path, args.kind))
        else:
            meta.update(parse_upload_packs(ROOT / "ops" / "UPLOAD_PACKS.md", rel_slug, ep_dir.name))

        if not args.video:
            detected = find_episode_video(ep_dir, args.kind)
            if detected:
                meta["video"] = detected
        if "thumb" not in meta:
            tname = str(meta.get("thumbName", ""))
            candidates = ([ep_dir / tname] if tname else []) + [ep_dir / "thumb-a.png", ep_dir / "thumb.png"]
            if args.kind == "short":
                candidates.append(ep_dir / "cover.png")
            for cand in candidates:
                if cand.is_file():
                    meta["thumb"] = cand
                    break

    video_path = args.video or meta.get("video")
    thumb_path = args.thumb or meta.get("thumb")
    title = args.title or meta.get("title")
    description = args.description or meta.get("description") or ""
    tags = (
        [t.strip() for t in args.tags.split(",") if t.strip()]
        if args.tags
        else list(meta.get("tags") or DEFAULT_TAGS)
    )

    if args.dry_run:
        print("=== DRY RUN ===")
        print(f"Channel ID : {EXPECTED_CHANNEL_ID or '(not locked in channel.json)'}")
        print(f"Video      : {video_path}")
        print(f"Thumbnail  : {thumb_path}")
        print(f"Title      : {title}")
        print(f"Privacy    : {'private (scheduled: ' + args.publish_at + ')' if args.publish_at else args.privacy}")
        print(f"Tags       : {', '.join(tags[:10])}")
        print(f"Description:\n{str(description)[:400]}{'...' if len(str(description)) > 400 else ''}")
        return

    if not video_path or not Path(video_path).exists():
        sys.exit(f"error: video file not found: {video_path}")
    if not title:
        sys.exit("error: --title is required (or add publish.json / UPLOAD_PACKS.md entry)")

    creds = get_credentials(args.client_secret, args.token)
    youtube = build("youtube", "v3", credentials=creds)
    live_id, live_title = verify_channel_lock(youtube)
    print(f"Verified target channel: {live_title} ({live_id})")

    try:
        upload_video(
            youtube=youtube,
            video_path=Path(video_path),
            title=str(title),
            description=str(description),
            tags=tags,
            category_id=args.category,
            privacy=args.privacy,
            publish_at=args.publish_at,
            made_for_kids=args.made_for_kids,
            thumb_path=Path(thumb_path) if thumb_path else None,
        )
    except HttpError as exc:
        sys.exit(f"YouTube API error: {exc}")


if __name__ == "__main__":
    main()

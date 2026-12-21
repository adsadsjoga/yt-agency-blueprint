#!/usr/bin/env python3
"""tiktok_sync.py — Sync authenticated TikTok profile (and stats when scoped) to ops/tiktok_sync.json.

Usage:
  python tools/tiktok_sync.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tiktok_upload  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "ops" / "tiktok_sync.json"

FULL_INFO_URL = (
    "https://open.tiktokapis.com/v2/user/info/"
    "?fields=open_id,union_id,avatar_url,display_name,bio_description,profile_deep_link,"
    "follower_count,following_count,likes_count,video_count"
)
VIDEO_LIST_URL = (
    "https://open.tiktokapis.com/v2/video/list/"
    "?fields=id,title,video_description,duration,cover_image_url,share_url,create_time,"
    "like_count,comment_count,share_count,view_count"
)


def fetch_videos(token: str, max_pages: int = 25) -> tuple[list[dict], str | None]:
    """Fetch public videos and per-video stats via TikTok Display API."""
    videos: list[dict] = []
    cursor = 0
    has_more = True
    pages = 0
    while has_more and pages < max_pages:
        pages += 1
        try:
            resp = tiktok_upload._api_json(
                VIDEO_LIST_URL,
                token,
                payload={"max_count": 20, "cursor": cursor},
            )
        except RuntimeError as exc:
            return videos, f"TikTok video.list unavailable: {exc}"

        data = resp.get("data", {})
        for v in data.get("videos", []):
            videos.append(
                {
                    "id": v.get("id"),
                    "title": v.get("title") or "",
                    "description": v.get("video_description") or "",
                    "duration": v.get("duration"),
                    "coverUrl": v.get("cover_image_url"),
                    "shareUrl": v.get("share_url"),
                    "createTime": v.get("create_time"),
                    "views": v.get("view_count", 0),
                    "likes": v.get("like_count", 0),
                    "comments": v.get("comment_count", 0),
                    "shares": v.get("share_count", 0),
                }
            )
        has_more = bool(data.get("has_more"))
        cursor = int(data.get("cursor") or 0)
        if not cursor:
            break
    return videos, None


def main() -> None:
    env = tiktok_upload.load_env()
    token = tiktok_upload.get_access_token(env)

    stats_granted = True
    stats_note: str | None = None
    try:
        info = tiktok_upload._api_json(FULL_INFO_URL, token)
    except RuntimeError:
        stats_granted = False
        stats_note = (
            "TikTok stats/profile scopes (user.info.stats) not granted on current token; "
            "showing basic profile (user.info.basic) + local queue uploads."
        )
        info = tiktok_upload._api_json(tiktok_upload.USER_INFO_URL, token)

    user = info.get("data", {}).get("user", {})
    if not user.get("open_id") and not user.get("display_name"):
        sys.exit(f"error: could not fetch TikTok user profile: {info}")

    videos: list[dict] = []
    videos_note: str | None = None
    if stats_granted:
        videos, videos_note = fetch_videos(token)

    payload = {
        "syncedAt": datetime.now(timezone.utc).isoformat(),
        "statsScopeGranted": stats_granted,
        "statsNote": stats_note,
        "videosNote": videos_note,
        "account": {
            "openId": user.get("open_id"),
            "unionId": user.get("union_id"),
            "displayName": user.get("display_name"),
            "avatar": user.get("avatar_url"),
            "bio": user.get("bio_description"),
            "profileUrl": user.get("profile_deep_link"),
            "followers": user.get("follower_count"),
            "following": user.get("following_count"),
            "likes": user.get("likes_count"),
            "videoCount": user.get("video_count"),
        },
        "videos": videos,
    }
    OUT_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Synced TikTok {payload['account']['displayName']} "
        f"(stats={'yes' if stats_granted else 'basic-only'}, videos={len(videos)}) -> {OUT_FILE}"
    )


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""yt_analytics.py — Pull YouTube channel & video stats (Data API v3 + Analytics API).

Usage:
  # Show channel summary + recent videos (uses existing token.json)
  python tools/yt_analytics.py

  # Show detailed stats + retention curve for a specific video ID
  python tools/yt_analytics.py --video NPbUV5LFiVQ

  # Re-authorize with yt-analytics.readonly scope (needed once for Watch Time & Retention)
  python tools/yt_analytics.py --auth --no-browser
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import yt_upload  # noqa: E402


def fetch_channel_summary(youtube) -> tuple[str, str]:
    """Print channel subscriber/view totals and return (channel_id, uploads_playlist_id)."""
    resp = youtube.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        sys.exit("error: no YouTube channel found on this account.")
    ch = items[0]
    stats = ch.get("statistics", {})
    print(f"Channel    : {ch['snippet']['title']} ({ch['id']})")
    print(
        f"Totals     : {stats.get('subscriberCount', '0')} subs | "
        f"{stats.get('viewCount', '0')} views | "
        f"{stats.get('videoCount', '0')} videos"
    )
    uploads_id = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    return ch["id"], uploads_id


def fetch_recent_videos(youtube, uploads_id: str, limit: int = 10) -> list[dict]:
    """Fetch recent uploaded videos and their live statistics."""
    pl = youtube.playlistItems().list(
        part="contentDetails", playlistId=uploads_id, maxResults=limit
    ).execute()
    video_ids = [item["contentDetails"]["videoId"] for item in pl.get("items", [])]
    if not video_ids:
        return []
    vids = youtube.videos().list(
        part="snippet,statistics,status,contentDetails", id=",".join(video_ids)
    ).execute()
    return vids.get("items", [])


def fetch_analytics(creds, video_id: str | None = None) -> None:
    """Query YouTube Analytics API for watch time, AVD, and subscribers gained."""
    end_date = dt.date.today().isoformat()
    start_date = (dt.date.today() - dt.timedelta(days=28)).isoformat()
    yt_analytics = build("youtubeAnalytics", "v2", credentials=creds)

    kwargs = {
        "ids": "channel==MINE",
        "startDate": start_date,
        "endDate": end_date,
        "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained",
    }
    if video_id:
        kwargs["filters"] = f"video=={video_id}"

    try:
        report = yt_analytics.reports().query(**kwargs).execute()
    except HttpError as exc:
        msg = str(exc)
        if "accessNotConfigured" in msg:
            print(
                "\n[Analytics API disabled] Enable YouTube Analytics API in Google Cloud Console:\n"
                "  https://console.developers.google.com/apis/api/youtubeAnalytics.googleapis.com/overview"
            )
            return
        if "insufficient" in msg.lower() or "403" in msg or "401" in msg:
            print(
                "\n[Analytics scope missing] Re-run once with:\n"
                "  python tools/yt_analytics.py --auth --no-browser"
            )
            return
        raise

    rows = report.get("rows", [])
    if not rows:
        print("\nAnalytics (28d): no data processed yet (YouTube Analytics lags 24–48h for new videos).")
        return

    views, mins, avd_sec, avp, subs = rows[0]
    print(
        f"\nAnalytics (last 28d): {int(views)} views | {mins / 60:.2f}h watch time | "
        f"AVD {int(avd_sec)}s ({avp:.1f}%) | +{int(subs)} subs"
    )

    if video_id:
        ret = yt_analytics.reports().query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            dimensions="elapsedVideoTimeRatio",
            metrics="audienceWatchRatio",
            filters=f"video=={video_id}",
        ).execute()
        ret_rows = ret.get("rows", [])
        if ret_rows:
            sample = ", ".join(f"{int(r[0] * 100)}%->{r[1] * 100:.0f}%" for r in ret_rows[::10])
            print(f"Retention curve    : {sample}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch YouTube channel and video analytics.")
    parser.add_argument("--video", help="Specific video ID to inspect")
    parser.add_argument("--limit", type=int, default=10, help="Number of recent videos to list")
    parser.add_argument("--auth", action="store_true", help="Re-auth with Analytics scope")
    parser.add_argument("--no-browser", action="store_true", help="Print OAuth URL instead of opening browser")
    parser.add_argument("--client-secret", type=Path, default=yt_upload.DEFAULT_CLIENT_SECRET)
    parser.add_argument("--token", type=Path, default=yt_upload.DEFAULT_TOKEN)
    args = parser.parse_args()

    creds = yt_upload.get_credentials(
        args.client_secret,
        args.token,
        force_auth=args.auth,
        open_browser=not args.no_browser,
    )
    youtube = build("youtube", "v3", credentials=creds)
    _, uploads_id = fetch_channel_summary(youtube)

    videos = fetch_recent_videos(youtube, uploads_id, limit=args.limit)
    print("\nRecent Videos (live Data API v3):")
    for v in videos:
        st = v.get("statistics", {})
        vis = v.get("status", {}).get("privacyStatus", "?")
        print(
            f"  - [{vis:7}] {v['id']} | {st.get('viewCount', '0'):>5} views | "
            f"{st.get('likeCount', '0'):>3} likes | {v['snippet']['title'][:55]}"
        )

    fetch_analytics(creds, video_id=args.video)


if __name__ == "__main__":
    main()

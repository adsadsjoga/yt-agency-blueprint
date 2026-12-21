#!/usr/bin/env python3
"""x_sync.py — Sync authenticated X (Twitter) profile and recent post metrics to ops/x_sync.json.

Usage:
  python tools/x_sync.py
"""

from __future__ import annotations

import json
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import x_post  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "ops" / "x_sync.json"


def main() -> None:
    env = x_post.load_env()
    token = x_post.get_access_token(env)

    me_url = (
        "https://api.x.com/2/users/me?"
        + urllib.parse.urlencode({"user.fields": "public_metrics,description,profile_image_url,username,name"})
    )
    me_resp = x_post._api_json(me_url, token)
    user = me_resp.get("data", {})
    uid = user.get("id")
    if not uid:
        sys.exit("error: could not fetch X user profile.")

    tweets_url = (
        f"https://api.x.com/2/users/{uid}/tweets?"
        + urllib.parse.urlencode(
            {
                "max_results": 20,
                "tweet.fields": "created_at,public_metrics,conversation_id",
            }
        )
    )
    tweets_note: str | None = None
    posts = []
    try:
        tweets_resp = x_post._api_json(tweets_url, token)
        for t in tweets_resp.get("data", []):
            pm = t.get("public_metrics", {})
            posts.append(
                {
                    "id": t["id"],
                    "text": t.get("text", ""),
                    "createdAt": t.get("created_at"),
                    "likes": pm.get("like_count", 0),
                    "retweets": pm.get("retweet_count", 0),
                    "replies": pm.get("reply_count", 0),
                    "bookmarks": pm.get("bookmark_count", 0),
                    "impressions": pm.get("impression_count", 0),
                    "url": f"https://x.com/{user.get('username')}/status/{t['id']}",
                }
            )
    except RuntimeError as exc:
        if "402" in str(exc) or "credits-depleted" in str(exc):
            tweets_note = "Timeline read skipped (X Free tier requires credits for GET /tweets; profile + posting remain active)."
        else:
            raise

    um = user.get("public_metrics", {})
    payload = {
        "syncedAt": datetime.now(timezone.utc).isoformat(),
        "tweetsNote": tweets_note,
        "account": {
            "id": uid,
            "username": user.get("username"),
            "name": user.get("name"),
            "description": user.get("description", ""),
            "avatar": user.get("profile_image_url"),
            "followers": um.get("followers_count", 0),
            "following": um.get("following_count", 0),
            "tweetCount": um.get("tweet_count", 0),
        },
        "posts": posts,
    }
    OUT_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Synced X @{payload['account']['username']}: "
        f"{payload['account']['followers']} followers | {len(posts)} recent posts -> {OUT_FILE}"
    )


if __name__ == "__main__":
    main()

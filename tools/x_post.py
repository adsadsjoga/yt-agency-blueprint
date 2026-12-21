#!/usr/bin/env python3
"""x_post.py — Authenticate and post to X (Twitter) via OAuth 2.0 PKCE + API v2.

Usage:
  python tools/x_post.py --auth --no-browser   # One-time OAuth 2.0 login (saves x_token.json)
  python tools/x_post.py --whoami              # Verify connected X account
  python tools/x_post.py --text "Hello world"  # Post a tweet
  python tools/x_post.py --text "..." --dry-run
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
TOKEN_FILE = ROOT / "auth" / "x_token.json"

AUTH_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
API_ME_URL = "https://api.x.com/2/users/me"
API_TWEETS_URL = "https://api.x.com/2/tweets"

SCOPES = "tweet.read tweet.write users.read offline.access"


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env.setdefault(k.strip(), v.strip())
    return env


def _post_form(url: str, data: dict[str, str], client_id: str, client_secret: str | None) -> dict:
    body = urllib.parse.urlencode(data).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if client_secret:
        basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {basic}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc


def _api_json(url: str, access_token: str, payload: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {access_token}"}
    data = None
    method = "GET"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
        method = "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc


def run_oauth_flow(
    client_id: str,
    client_secret: str | None,
    redirect_uri: str,
    open_browser: bool = True,
) -> dict:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    state = secrets.token_urlsafe(16)

    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 8080

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "error" in q:
                result["error"] = q["error"][0]
            elif "code" in q:
                result["code"] = q["code"][0]
                result["state"] = q.get("state", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h3>X authentication complete. You may close this window.</h3></body></html>"
            )

        def log_message(self, format, *args):
            return

    server = http.server.HTTPServer((host, port), Handler)
    print(f"Please visit this URL to authorize X:\n{url}", flush=True)
    if open_browser:
        webbrowser.open(url)

    while not result:
        server.handle_request()
    server.server_close()

    if "error" in result:
        sys.exit(f"OAuth error: {result['error']}")
    if result.get("state") != state:
        sys.exit("OAuth error: state mismatch.")

    token_data = _post_form(
        TOKEN_URL,
        {
            "code": result["code"],
            "grant_type": "authorization_code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
        client_id,
        client_secret,
    )
    token_data["obtained_at"] = int(time.time())
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    return token_data


def get_access_token(env: dict[str, str], force_auth: bool = False, open_browser: bool = True) -> str:
    client_id = env.get("X_CLIENT_ID", "").strip()
    client_secret = env.get("X_CLIENT_SECRET", "").strip() or None
    redirect_uri = env.get("X_REDIRECT_URI", "http://localhost:8080/callback").strip()
    if not client_id:
        sys.exit("error: X_CLIENT_ID missing in .env")

    if force_auth or not TOKEN_FILE.exists():
        tok = run_oauth_flow(client_id, client_secret, redirect_uri, open_browser=open_browser)
        return tok["access_token"]

    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    expires_at = tok.get("obtained_at", 0) + tok.get("expires_in", 7200) - 60
    if time.time() >= expires_at and tok.get("refresh_token"):
        tok = _post_form(
            TOKEN_URL,
            {
                "refresh_token": tok["refresh_token"],
                "grant_type": "refresh_token",
                "client_id": client_id,
            },
            client_id,
            client_secret,
        )
        tok["obtained_at"] = int(time.time())
        TOKEN_FILE.write_text(json.dumps(tok, indent=2), encoding="utf-8")
    return tok["access_token"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Post to X (Twitter) via OAuth 2.0 PKCE.")
    parser.add_argument("--auth", action="store_true", help="Run OAuth 2.0 login flow")
    parser.add_argument("--whoami", action="store_true", help="Print authenticated X user")
    parser.add_argument("--no-browser", action="store_true", help="Print auth URL without opening browser")
    parser.add_argument("--text", help="Tweet text (max 280 chars)")
    parser.add_argument("--reply-to", help="Tweet ID to reply to (for thread/link in reply)")
    parser.add_argument("--dry-run", action="store_true", help="Preview post without sending")
    args = parser.parse_args()

    env = load_env()

    if args.dry_run:
        print("=== X DRY RUN ===")
        if args.reply_to:
            print(f"[reply_to={args.reply_to}]")
        print(args.text or "")
        return

    if args.auth or args.whoami:
        token = get_access_token(env, force_auth=args.auth, open_browser=not args.no_browser)
        me = _api_json(API_ME_URL, token)
        user = me.get("data", {})
        print(f"Authenticated X account: @{user.get('username')} ({user.get('name')}, id={user.get('id')})")
        return

    if not args.text:
        sys.exit("error: pass --text, --whoami, or --auth")

    token = get_access_token(env)
    payload: dict = {"text": args.text}
    if args.reply_to:
        payload["reply"] = {"in_reply_to_tweet_id": args.reply_to}
    resp = _api_json(API_TWEETS_URL, token, payload=payload)
    tid = resp.get("data", {}).get("id")
    print(f"Posted to X! Tweet ID: {tid}")
    if tid:
        print(f"  URL: https://x.com/i/web/status/{tid}")


if __name__ == "__main__":
    main()

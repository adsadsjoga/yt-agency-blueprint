#!/usr/bin/env python3
"""tiktok_upload.py — Authenticate and upload 9:16 vertical videos to TikTok via Content Posting API.

Usage:
  python tools/tiktok_upload.py --auth --no-browser
  python tools/tiktok_upload.py --whoami
  python tools/tiktok_upload.py --episode test-01-short --mode inbox --dry-run
  python tools/tiktok_upload.py --episode test-01-short --mode inbox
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
TOKEN_FILE = ROOT / "auth" / "tiktok_token.json"
OAUTH_STATE_FILE = ROOT / "auth" / ".tiktok_oauth_state.json"

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/?fields=open_id,union_id,avatar_url,display_name"
INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"

SCOPES = "user.info.basic,user.info.profile,user.info.stats,video.list,video.upload,video.publish"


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


def _post_form(url: str, data: dict[str, str]) -> dict:
    body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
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
        headers["Content-Type"] = "application/json; charset=UTF-8"
        data = json.dumps(payload).encode("utf-8")
        method = "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc


def build_auth_url(client_key: str, redirect_uri: str) -> str:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = hashlib.sha256(verifier.encode("ascii")).hexdigest()
    state = secrets.token_urlsafe(16)
    OAUTH_STATE_FILE.write_text(
        json.dumps({"verifier": verifier, "state": state, "redirect_uri": redirect_uri}),
        encoding="utf-8",
    )
    params = {
        "client_key": client_key,
        "scope": SCOPES,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_redirect_url(client_key: str, client_secret: str, redirect_full_url: str) -> dict:
    if not OAUTH_STATE_FILE.exists():
        sys.exit("error: run --print-auth-url first.")
    saved = json.loads(OAUTH_STATE_FILE.read_text(encoding="utf-8"))
    q = urllib.parse.parse_qs(urllib.parse.urlparse(redirect_full_url).query)
    if "error" in q:
        sys.exit(f"TikTok OAuth error: {q.get('error_description', q['error'])[0]}")
    code = q.get("code", [""])[0]
    if not code:
        sys.exit("error: no ?code= parameter found in URL.")
    token_data = _post_form(
        TOKEN_URL,
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": saved["redirect_uri"],
            "code_verifier": saved["verifier"],
        },
    )
    if "access_token" not in token_data:
        sys.exit(f"TikTok token error: {token_data}")
    token_data["obtained_at"] = int(time.time())
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    OAUTH_STATE_FILE.unlink(missing_ok=True)
    return token_data


def run_oauth_flow(
    client_key: str,
    client_secret: str,
    redirect_uri: str,
    open_browser: bool = True,
) -> dict:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = hashlib.sha256(verifier.encode("ascii")).hexdigest()
    state = secrets.token_urlsafe(16)

    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 8081

    params = {
        "client_key": client_key,
        "scope": SCOPES,
        "response_type": "code",
        "redirect_uri": redirect_uri,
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
                result["error"] = q.get("error_description", q["error"])[0]
            elif "code" in q:
                result["code"] = q["code"][0]
                result["state"] = q.get("state", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h3>TikTok authentication complete. You may close this window.</h3></body></html>"
            )

        def log_message(self, format, *args):
            return

    server = http.server.HTTPServer((host, port), Handler)
    print(f"Please visit this URL to authorize TikTok:\n{url}", flush=True)
    if open_browser:
        webbrowser.open(url)

    while not result:
        server.handle_request()
    server.server_close()

    if "error" in result:
        sys.exit(f"TikTok OAuth error: {result['error']}")
    if result.get("state") != state:
        sys.exit("TikTok OAuth error: state mismatch.")

    token_data = _post_form(
        TOKEN_URL,
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "code": result["code"],
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    if "access_token" not in token_data:
        sys.exit(f"TikTok token error: {token_data}")
    token_data["obtained_at"] = int(time.time())
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    return token_data


def get_access_token(env: dict[str, str], force_auth: bool = False, open_browser: bool = True) -> str:
    client_key = env.get("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = env.get("TIKTOK_CLIENT_SECRET", "").strip()
    redirect_uri = env.get("TIKTOK_REDIRECT_URI", "http://localhost:8081/callback").strip()
    if not client_key or not client_secret:
        sys.exit("error: TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET missing in .env")

    if force_auth or not TOKEN_FILE.exists():
        tok = run_oauth_flow(client_key, client_secret, redirect_uri, open_browser=open_browser)
        return tok["access_token"]

    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    expires_at = tok.get("obtained_at", 0) + tok.get("expires_in", 86400) - 120
    if time.time() >= expires_at and tok.get("refresh_token"):
        tok = _post_form(
            TOKEN_URL,
            {
                "client_key": client_key,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
                "refresh_token": tok["refresh_token"],
            },
        )
        tok["obtained_at"] = int(time.time())
        TOKEN_FILE.write_text(json.dumps(tok, indent=2), encoding="utf-8")
    return tok["access_token"]


def find_short_video(slug: str) -> Path | None:
    """Locate the newest rendered vertical MP4 across flat, shorts/, or nested /short folders."""
    clean = slug.strip().strip("/\\").replace("\\", "/")
    if clean.startswith("episodes/"):
        clean = clean[len("episodes/"):]
    candidates_dirs = [
        ROOT / "episodes" / clean,
        ROOT / "episodes" / clean / "short",
        ROOT / "episodes" / "shorts" / clean,
    ]
    finals: list[Path] = []
    others: list[Path] = []
    for d in candidates_dirs:
        if not d.is_dir():
            continue
        for pat in ("renders/*_final.mp4", "*.mp4", "renders/*.mp4"):
            for p in d.glob(pat):
                if not p.is_file():
                    continue
                low = p.name.lower()
                if "preview" in low or "_raw" in low or ".hf-transaction-" in low:
                    continue
                (finals if low.endswith("_final.mp4") else others).append(p)
    ranked = sorted(finals or others, key=lambda p: p.stat().st_mtime, reverse=True)
    return ranked[0] if ranked else None


def resolve_caption(slug: str, explicit_caption: str) -> str:
    if explicit_caption.strip():
        return explicit_caption.strip()
    clean = slug.strip().strip("/\\").replace("\\", "/")
    if clean.startswith("episodes/"):
        clean = clean[len("episodes/"):]
    for d in (ROOT / "episodes" / clean, ROOT / "episodes" / clean / "short", ROOT / "episodes" / "shorts" / clean):
        pj = d / "publish.json"
        if pj.is_file():
            try:
                data = json.loads(pj.read_text(encoding="utf-8"))
                cap = data.get("tiktokCaption") or data.get("title") or ""
                if cap:
                    return str(cap).strip()
            except Exception:
                pass
    sq = ROOT / "ops" / "social_queue.json"
    if sq.is_file():
        try:
            for it in json.loads(sq.read_text(encoding="utf-8")).get("items", []):
                if it.get("platform") == "tiktok" and (it.get("episodeSlug") in (clean, f"shorts/{clean}")):
                    if it.get("caption") or it.get("text"):
                        return str(it.get("caption") or it.get("text")).strip()
        except Exception:
            pass
    try:
        import yt_upload
        ep_dir = yt_upload.resolve_episode_dir(slug)
        rel_slug = ep_dir.relative_to(ROOT / "episodes").as_posix() if ep_dir.exists() and (ROOT / "episodes") in ep_dir.parents else clean
        pack = yt_upload.parse_upload_packs(ROOT / "ops" / "UPLOAD_PACKS.md", rel_slug, ep_dir.name)
        if pack.get("description"):
            return str(pack["description"]).strip()
    except Exception:
        pass
    return ""


def upload_video(
    token: str,
    video_path: Path,
    caption: str,
    mode: str = "inbox",
    privacy: str = "SELF_ONLY",
) -> str:
    size = video_path.stat().st_size
    init_url = INBOX_INIT_URL if mode == "inbox" else DIRECT_INIT_URL
    max_single = 64 * 1024 * 1024
    if size <= max_single:
        chunk_size = size
        total_chunks = 1
    else:
        chunk_size = 16 * 1024 * 1024
        total_chunks = max(1, size // chunk_size)

    payload: dict[str, object] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }
    }
    if mode == "publish":
        payload["post_info"] = {
            "title": caption[:2200],
            "privacy_level": privacy,
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        }

    init_resp = _api_json(init_url, token, payload=payload)
    data = init_resp.get("data", {})
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id")
    if not upload_url:
        sys.exit(f"TikTok init failed: {init_resp}")

    video_bytes = video_path.read_bytes()
    for idx in range(total_chunks):
        start = idx * chunk_size
        end = size if idx == total_chunks - 1 else (idx + 1) * chunk_size
        part = video_bytes[start:end]
        req = urllib.request.Request(
            upload_url,
            data=part,
            headers={
                "Content-Type": "video/mp4",
                "Content-Length": str(len(part)),
                "Content-Range": f"bytes {start}-{end - 1}/{size}",
            },
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            if resp.status not in (200, 201, 206):
                sys.exit(f"TikTok PUT upload failed with HTTP {resp.status} (chunk {idx + 1}/{total_chunks})")

    print(f"Uploaded to TikTok ({mode})! publish_id={publish_id}")
    return str(publish_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload 9:16 videos to TikTok.")
    parser.add_argument("--auth", action="store_true", help="Run TikTok OAuth login")
    parser.add_argument("--print-auth-url", action="store_true", help="Print OAuth URL for manual redirect copy-paste")
    parser.add_argument("--code-url", help="Full redirected URL containing ?code=...")
    parser.add_argument("--whoami", action="store_true", help="Verify connected TikTok profile")
    parser.add_argument("--no-browser", action="store_true", help="Print OAuth URL without opening browser")
    parser.add_argument("--episode", help="Episode slug under episodes/")
    parser.add_argument("--video", type=Path, help="Explicit MP4 path")
    parser.add_argument("--caption", default="", help="Post caption (for direct publish mode)")
    parser.add_argument("--mode", choices=["inbox", "publish"], default="inbox")
    parser.add_argument("--privacy", choices=["SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS"], default="SELF_ONLY")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    env = load_env()

    if args.print_auth_url:
        ck = env.get("TIKTOK_CLIENT_KEY", "").strip()
        ru = env.get("TIKTOK_REDIRECT_URI", "http://127.0.0.1:8765/callback").strip()
        print(build_auth_url(ck, ru))
        return

    if args.code_url:
        ck = env.get("TIKTOK_CLIENT_KEY", "").strip()
        cs = env.get("TIKTOK_CLIENT_SECRET", "").strip()
        tok = exchange_redirect_url(ck, cs, args.code_url.strip())
        info = _api_json(USER_INFO_URL, tok["access_token"])
        user = info.get("data", {}).get("user", {})
        print(f"Authenticated TikTok: {user.get('display_name')} (open_id={user.get('open_id')})")
        return

    if args.auth or args.whoami:
        token = get_access_token(env, force_auth=args.auth, open_browser=not args.no_browser)
        info = _api_json(USER_INFO_URL, token)
        user = info.get("data", {}).get("user", {})
        print(f"Authenticated TikTok: {user.get('display_name')} (open_id={user.get('open_id')})")
        return

    video_path = args.video or (find_short_video(args.episode) if args.episode else None)
    caption = resolve_caption(args.episode, args.caption) if args.episode else args.caption
    if args.dry_run:
        print("=== TIKTOK DRY RUN ===")
        print(f"Video  : {video_path}")
        print(f"Mode   : {args.mode} ({args.privacy})")
        print(f"Caption: {caption}")
        return

    if not video_path or not video_path.exists():
        sys.exit(f"error: short video not found: {video_path}")

    token = get_access_token(env)
    upload_video(token, video_path, caption, mode=args.mode, privacy=args.privacy)


if __name__ == "__main__":
    main()

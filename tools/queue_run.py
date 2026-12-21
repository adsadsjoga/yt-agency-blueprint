#!/usr/bin/env python3
"""queue_run.py — Execute due items from ops/social_queue.json safely.

Usage:
  python tools/queue_run.py --dry-run          # Preview all due items (default)
  python tools/queue_run.py --execute          # Publish due items and update queue
  python tools/queue_run.py --summary          # Group pending items by platform and manual vs API mode
  python tools/queue_run.py --reconcile        # Compare overdue queue items against [x] items in ops/CALENDAR.md
  python tools/queue_run.py --execute --id ep001-x-launch-hook
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE_PATH = ROOT / "ops" / "social_queue.json"
CALENDAR_PATH = ROOT / "ops" / "CALENDAR.md"


def parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def run_x_post(text: str, reply_to: str | None = None, execute: bool = False) -> str | None:
    cmd = [sys.executable, str(ROOT / "tools" / "x_post.py"), "--text", text]
    if reply_to:
        cmd.extend(["--reply-to", reply_to])
    if not execute:
        cmd.append("--dry-run")

    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr.strip(), file=sys.stderr)
        raise RuntimeError(f"x_post.py failed with code {proc.returncode}")

    m = re.search(r"Tweet ID:\s*(\S+)", proc.stdout)
    return m.group(1) if m else None


def print_summary(items: list[dict], now: datetime) -> None:
    """Group pending/scheduled/inbox items by platform and execution channel."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        if it.get("status") in ("posted", "published", "skipped"):
            continue
        grouped[it.get("platform", "unknown")].append(it)

    print(f"=== QUEUE SUMMARY ({now.date().isoformat()} UTC) ===")
    mode_map = {
        "youtube": "API dedicada (yt_upload.py / Studio)",
        "x": "API (x_post.py) ou Manual (se créditos esgotados)",
        "instagram": "Meta Graph API / Business Suite",
        "tiktok": "Inbox Manual (app TikTok) / tiktok_upload.py",
        "facebook": "Manual opcional (Meta Business Suite)",
    }
    for plat in ("youtube", "instagram", "tiktok", "x", "facebook"):
        plist = grouped.get(plat, [])
        if not plist:
            continue
        due_cnt = sum(1 for it in plist if not it.get("scheduledFor") or parse_iso(it["scheduledFor"]) <= now)
        print(f"\n[{plat.upper()}] {len(plist)} pendentes ({due_cnt} vencidos/hoje) — Modo: {mode_map.get(plat, 'Manual')}")
        for it in plist[:12]:
            print(f"  - {it['id']} | {it.get('status')} | {it.get('scheduledFor', 'sem data')} | lane={it.get('lane', 'base')}")
        if len(plist) > 12:
            print(f"  ... +{len(plist) - 12} itens")


def print_reconcile(items: list[dict], now: datetime) -> None:
    """Cross-check social_queue.json items against [x] entries in ops/CALENDAR.md."""
    checked_ids: set[str] = set()
    if CALENDAR_PATH.is_file():
        for line in CALENDAR_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("- [x]"):
                for match in re.findall(r"`([a-z0-9-]+)`", line):
                    checked_ids.add(match)

    mismatches = []
    overdue = []
    for it in items:
        st = it.get("status")
        if st in ("posted", "published", "skipped"):
            continue
        iid = it.get("id", "")
        if iid in checked_ids:
            mismatches.append((iid, it.get("platform"), st, it.get("scheduledFor")))
        elif it.get("scheduledFor") and parse_iso(it["scheduledFor"]) < now:
            overdue.append((iid, it.get("platform"), st, it.get("scheduledFor")))

    print(f"=== RECONCILE (CALENDAR.md [x] vs social_queue.json) ===")
    print(f"Marcados [x] no CALENDAR.md mas ainda abertos na fila: {len(mismatches)}")
    for iid, plat, st, sched in mismatches:
        print(f"  [SYNC] {iid} ({plat}) status={st} sched={sched}")
    print(f"\nVencidos na fila sem [x] no CALENDAR.md: {len(overdue)}")
    for iid, plat, st, sched in overdue[:20]:
        print(f"  [OVERDUE] {iid} ({plat}) status={st} sched={sched}")
    if len(overdue) > 20:
        print(f"  ... +{len(overdue) - 20} vencidos")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run due items in ops/social_queue.json")
    parser.add_argument("--execute", action="store_true", help="Actually publish (default is dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    parser.add_argument("--today", action="store_true", help="Print actionable daily checklist grouped by lane (base/extra/test)")
    parser.add_argument("--summary", action="store_true", help="Group pending items by platform and manual vs API execution")
    parser.add_argument("--reconcile", action="store_true", help="Detect mismatches between ops/CALENDAR.md [x] and ops/social_queue.json")
    parser.add_argument("--lane", choices=["base", "extra", "test"], help="Filter by lane")
    parser.add_argument("--id", help="Run only a specific queue item ID")
    args = parser.parse_args()

    execute = args.execute and not args.dry_run
    data = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    changed = False

    if args.summary:
        print_summary(data.get("items", []), now)
        return
    if args.reconcile:
        print_reconcile(data.get("items", []), now)
        return

    if args.today:
        today_str = now.date().isoformat()
        ch_cfg_p = ROOT / "channel.json"
        ch_label = "CHANNEL"
        if ch_cfg_p.is_file():
            try:
                ch_label = str(json.loads(ch_cfg_p.read_text(encoding="utf-8")).get("name", "CHANNEL")).upper()
            except Exception:
                pass
        print(f"=== {ch_label} DAILY CHECKLIST ({today_str} UTC) ===")
        for lane_name in ("base", "extra", "test"):
            if args.lane and args.lane != lane_name:
                continue
            lane_items = []
            for it in data.get("items", []):
                if it.get("status") in ("posted", "published", "skipped"):
                    continue
                if it.get("lane", "base") != lane_name:
                    continue
                sched = it.get("scheduledFor", "")
                if not sched or parse_iso(sched).date().isoformat() <= today_str:
                    lane_items.append(it)
            label = "TEST (OFF-CALENDAR)" if lane_name == "test" else lane_name.upper()
            print(f"\n--- LANE: {label} ({len(lane_items)} items due/pending) ---")
            for it in lane_items:
                fn = it.get("function", "-")
                fmt = it.get("format", it.get("kind", "-"))
                print(f"[{it.get('status')}] {it['id']} | {it.get('platform')}/{it.get('kind')} | fn={fn} | fmt={fmt} | sched={it.get('scheduledFor')}")
                if it.get("assetPath"):
                    print(f"   asset: {it['assetPath']}")
                if it.get("stickerUrl"):
                    print(f"   sticker: {it.get('stickerLabel', 'LINK')} -> {it['stickerUrl']}")
                if it.get("pollQuestion"):
                    print(f"   poll: {it['pollQuestion']}")
                if it.get("text"):
                    preview = it["text"].replace("\n", " ")[:110]
                    print(f"   text: {preview}...")
                if it.get("replyText"):
                    rprev = it["replyText"].replace("\n", " ")[:110]
                    print(f"   reply: {rprev}")
        return

    for item in data.get("items", []):
        if args.id and item.get("id") != args.id:
            continue
        if args.lane and item.get("lane", "base") != args.lane:
            continue

        status = item.get("status")
        platform = item.get("platform")
        sched_raw = item.get("scheduledFor")
        due = True if not sched_raw else parse_iso(sched_raw) <= now

        if status in ("published", "skipped"):
            continue
        if platform == "facebook":
            print(f"[SKIP] {item['id']} (facebook): em pendência — postagem manual opcional via PUBLISH_KIT.md")
            continue
        if status == "blocked_auth":
            print(f"[BLOCKED_AUTH] {item['id']} ({platform}): aguardando OAuth/Meta SMS — pule ou poste manualmente.")
            continue
        if status == "blocked_billing":
            print(f"[BLOCKED_BILLING] {item['id']} ({platform}): {item.get('note', 'créditos esgotados')} — poste manualmente ou adicione créditos.")
            continue
        if status == "uploaded_inbox":
            print(f"[INBOX] {item['id']} ({platform}): já está no inbox ({item.get('externalId')}); publique no app ou aguarde Direct Post.")
            continue
        if status not in ("draft", "scheduled"):
            continue
        if not due and not args.id:
            print(f"[FUTURE] {item['id']} ({platform}): agendado para {sched_raw}")
            continue

        print(f"\n>>> [{'EXECUTE' if execute else 'DRY-RUN'}] {item['id']} ({platform} / {item.get('kind')})")
        if platform == "x":
            tid = run_x_post(item["text"], execute=execute)
            if item.get("replyText"):
                run_x_post(item["replyText"], reply_to=tid, execute=execute)
            if execute and tid:
                item["status"] = "published"
                item["externalId"] = tid
                item["publishedAt"] = datetime.now(timezone.utc).isoformat()
                changed = True
        else:
            print(f"[INFO] Plataforma '{platform}' ainda requer comando dedicado (yt_upload.py / tiktok_upload.py).")

    if execute and changed:
        data["updatedAt"] = datetime.now(timezone.utc).isoformat()
        QUEUE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("\nops/social_queue.json atualizado.")


if __name__ == "__main__":
    main()

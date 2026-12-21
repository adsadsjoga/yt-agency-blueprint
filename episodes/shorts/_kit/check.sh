#!/bin/bash
# Usage: _kit/check.sh <reel-dir>  -> runs hyperframes check --json and prints a short summary
cd "$1" || exit 1
HF_CLI="${HYPERFRAMES_CLI:-$HOME/.claude/skills/hyperframes/scripts/plugin-cli.mjs}"
if [ -f "$HF_CLI" ]; then
  node "$HF_CLI" check --json 2>/dev/null > .hyperframes/last-check.json
else
  npx hyperframes check --json 2>/dev/null > .hyperframes/last-check.json
fi
PYTHONIOENCODING=utf-8 python - .hyperframes/last-check.json <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print("ok:", d.get("ok"), "| errors:", d.get("errorCount", d.get("summary", {}).get("errorCount")), "| warnings:", d.get("warningCount", d.get("summary", {}).get("warningCount")))
seen = set()
def walk(o, p=""):
    if isinstance(o, dict):
        if ("code" in o or "rule" in o) and ("message" in o or "severity" in o):
            key = (o.get("code") or o.get("rule"), str(o.get("message"))[:120])
            if key in seen: return
            seen.add(key)
            print(f"[{o.get('severity')}] {o.get('code') or o.get('rule')} @{o.get('time', o.get('t',''))} {o.get('selector') or o.get('elementId') or o.get('element') or ''} :: {str(o.get('message'))[:260]}")
            return
        for k, v in o.items(): walk(v, p + "/" + k)
    elif isinstance(o, list):
        for v in o: walk(v, p)
walk(d)
PY

#!/bin/bash
# run hyperframes check in a reel dir and summarize errors/warnings
cd "$1"; mkdir -p .hyperframes
HF_CLI="${HYPERFRAMES_CLI:-$HOME/.claude/skills/hyperframes/scripts/plugin-cli.mjs}"
if [ -f "$HF_CLI" ]; then node "$HF_CLI" check --json 2>/dev/null > .hyperframes/check-last.json; else npx hyperframes check --json 2>/dev/null > .hyperframes/check-last.json; fi
python - <<'PY'
import json
d=json.load(open('.hyperframes/check-last.json'))
print("ok:",d.get("ok"))
def walk(o,path=""):
    if isinstance(o,dict):
        if "severity" in o and o.get("severity") in ("error","warning"):
            print(o["severity"], o.get("code"), "|", (o.get("message") or "")[:220].replace("\n"," "), "|", o.get("selector") or o.get("file") or "", o.get("time") or o.get("at") or "")
        for k,v in o.items(): walk(v,path+"."+k)
    elif isinstance(o,list):
        for v in o: walk(v,path)
walk(d)
PY

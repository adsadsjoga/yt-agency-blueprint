"""Align script.txt tokens to whisper words.json timings -> script-words.json.
Every script token gets a start/end; replace blocks (e.g. 'twelve hundred' vs '1200')
share their block's time span by character length."""
import json, re, sys, difflib
script_path, words_path, out_path = sys.argv[1:4]
sw = open(script_path, encoding="utf-8").read().split()
w = json.load(open(words_path, encoding="utf-8"))
w = w.get("words", w) if isinstance(w, dict) else w
ww = [(x.get("word", x.get("text", "")).strip(), float(x["start"]), float(x["end"])) for x in w]
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
a = [norm(s) for s in sw]; b = [norm(x[0]) for x in ww]
out = [None] * len(sw)
sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
for tag, i1, i2, j1, j2 in sm.get_opcodes():
    if tag == "equal":
        for k in range(i2 - i1):
            out[i1 + k] = (ww[j1 + k][1], ww[j1 + k][2])
    elif tag in ("replace", "delete") and i2 > i1:
        if j2 > j1:
            t0, t1 = ww[j1][1], ww[j2 - 1][2]
        else:
            t0 = ww[j1 - 1][2] if j1 > 0 else 0.0
            t1 = ww[j1][1] if j1 < len(ww) else t0 + 0.3
        L = [max(1, len(s)) for s in sw[i1:i2]]; tot = sum(L); t = t0
        for k, l in enumerate(L):
            d = (t1 - t0) * l / tot; out[i1 + k] = (t, t + d); t += d
res = [{"id": f"w{i}", "text": s, "start": round(o[0], 3), "end": round(o[1], 3)} for i, (s, o) in enumerate(zip(sw, out))]
json.dump(res, open(out_path, "w", encoding="utf-8"), indent=1)
bad = [(tag, sw[i1:i2], [x[0] for x in ww[j1:j2]]) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]
print(len(res), "tokens; non-equal blocks:", len(bad))
for x in bad: print(" ", x)

#!/usr/bin/env python3
"""slop_check: flag the tells that make text read as machine-written.

Usage:
  slop_check.py FILE [FILE ...]        check files
  cat draft.txt | slop_check.py -      check stdin
  slop_check.py --spoken script.md     only spoken lines (VO:, NAME:) of a production script
  slop_check.py --json FILE            machine-readable output
  slop_check.py --max-score 6 FILE     exit 1 if any file scores above 6
  slop_check.py --docs FILE            docs mode: ignore "quoted examples" and `code`
  slop_check.py --self-test            sanity check the checker

Skip lines on purpose: end a line with <!-- slop:ignore -->, or wrap a block in
<!-- slop:off --> ... <!-- slop:on -->.

Score 0 is clean. Each flag adds its weight. It finds tells, not taste:
a clean score removes obvious machine marks, it doesn't make writing good.

The default kill list (../assets/kill-list.txt) is extended by ./.creator/kill-list.txt
or the file in $CREATOR_KILL_LIST. Lines there use: category | phrase | fix.
Un-ban a default entry with: allow | phrase
Python 3.9+, standard library only.
"""
import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_LIST = HERE / "kill-list.txt"
WEIGHTS = {"word": 2, "phrase": 2, "opener": 3, "closer": 3, "hedge": 1, "filler": 1, "hype": 2}

# "VO: line", "NARRATOR (whispering): line", "**SAM:** line"
SPEAKER_RE = re.compile(r"^\s*(?:\*\*)?([A-Z][A-Z0-9 _'.-]{0,24})(?:\*\*)?\s*(?:\([^)]*\))?\s*:(?:\*\*)?\s*(.*)$")
NON_SPOKEN = {
    "VISUAL", "VISUALS", "ON-SCREEN", "ONSCREEN", "ON SCREEN", "SFX", "MUSIC", "TEXT", "SHOT",
    "CUT", "NOTE", "NOTES", "CAMERA", "B-ROLL", "BROLL", "TRANSITION", "GFX", "TITLE",
    "THUMBNAIL", "LOWER THIRD", "SUPER", "CAPTION", "ACTION", "INT", "EXT", "SCENE", "BEAT",
}
STOP = set("""a an the and or but so of to in on at for with by from is are was were be been it its it's
this that these those i you he she we they them his her our your their my me us as if then than not no
do does did have has had will would can could just there here what who when where how why all""".split())

NEG_PARALLEL = [
    re.compile(r"\b(?:it's|it is|this is|that's|that is)\s+not\s+(?:just\s+|only\s+|about\s+)?[^.!?;\n]{1,60}?[.;,:—–-]+\s*(?:it's|it is|this is|that's|it was|but)\b", re.I),
    re.compile(r"\bnot\s+(?:just|only|merely)\s+[^.!?\n]{1,60}?,?\s+but(?:\s+also)?\b", re.I),
    re.compile(r"\b(?:isn't|aren't|wasn't)\s+(?:just\s+)?(?:about\s+)?[^.!?;\n]{1,50}?[.;,:—–-]+\s*(?:it's|they're|it was|but)\b", re.I),
]
TRIPLET = re.compile(r"\b[\w'-]+,\s+[\w'-]+,?\s+and\s+[\w'-]+\b")
WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def load_kill_list(paths):
    entries, allow, seen = [], set(), set()
    for p in paths:
        if not p or not Path(p).is_file():
            continue
        for raw in Path(p).read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [x.strip() for x in line.split("|")]
            if len(parts) == 1:
                cat, phrase, fix = "word", parts[0], ""
            else:
                cat, phrase, fix = parts[0].lower(), parts[1], (parts[2] if len(parts) > 2 else "")
            if cat == "allow":
                allow.add(phrase.lower())
                continue
            if phrase.lower() in seen:
                continue
            seen.add(phrase.lower())
            pat = re.escape(phrase.lower()).replace(r"\ ", r"\s+")
            entries.append((cat, phrase, fix, re.compile(r"(?<![\w'])" + pat + r"(?![\w'])", re.I)))
    return [e for e in entries if e[1].lower() not in allow]


def extract(text, spoken_only, docs=False):
    """Return [(line_no, text)] of checkable prose. Blank entries mark paragraph breaks."""
    out, in_code, in_front, off = [], False, False, False
    for i, raw in enumerate(text.replace("’", "'").splitlines(), 1):
        s = raw.strip()
        if "slop:off" in s:
            off = True
            continue
        if "slop:on" in s:
            off = False
            continue
        if off or "slop:ignore" in s:
            continue
        if i == 1 and s == "---":
            in_front = True
            continue
        if in_front:
            in_front = s != "---"
            continue
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not s:
            out.append((i, ""))
            continue
        if s.startswith(("#", "|", "<!--", "---")):
            continue
        s = re.sub(r"^>\s*", "", s)
        m = SPEAKER_RE.match(s)
        if m and m.group(1).strip().upper() in NON_SPOKEN:
            continue
        if m:
            content = m.group(2)
        elif spoken_only:
            continue
        else:
            content = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", s)
        content = re.sub(r"\[[^\]]*\]", " ", content)      # audio tags, directions, grades
        content = re.sub(r"\([^)]*\)\s*$", " ", content)    # trailing parentheticals
        if docs:
            content = re.sub(r'"[^"]*"|\u201c[^\u201d]*\u201d|`[^`]*`', " ", content)
        content = re.sub(r"[*_`]", "", content)
        if content.strip():
            out.append((i, content.strip()))
    return out


def split_sentences(lines):
    paras, cur = [], []
    for _, t in lines:
        if t:
            cur.append(t)
        elif cur:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    result = []
    for p in paras:
        sents = [s.strip() for s in re.split(r"(?<=[.!?…])[\"')\]]*\s+(?=[A-Z0-9\"'(])", " ".join(p.split())) if s.strip()]
        result.append(sents)
    return result


def check(text, kill, spoken_only=False, docs=False):
    lines = extract(text, spoken_only, docs)
    flags = []

    def flag(line, kind, what, fix, weight):
        flags.append({"line": line, "kind": kind, "what": what, "fix": fix, "weight": weight})

    for ln, t in lines:
        if not t:
            continue
        for cat, phrase, fix, rx in kill:
            for _ in rx.finditer(t):
                flag(ln, cat, phrase, fix, WEIGHTS.get(cat, 2))
        for rx in NEG_PARALLEL:
            for m in rx.finditer(t):
                flag(ln, "move", "not-X-but-Y: " + m.group(0)[:60], "say the real thing straight", 3)

    paras = split_sentences(lines)
    sents = [s for p in paras for s in p]
    lengths = [len(WORD.findall(s)) for s in sents]
    words = [w.lower() for s in sents for w in WORD.findall(s)]
    n_words = len(words)
    body = " ".join(sents)

    dashes = body.count("—") + body.count(" -- ") + body.count(" – ")
    allowed = max(1, n_words // 100)
    if dashes > allowed:
        flag(0, "dash", f"{dashes} em dashes in {n_words} words", "use periods and commas; keep one or two", dashes - allowed)

    short_q = 0
    for p in paras:
        for a, b in zip(p, p[1:]):
            if a.endswith("?") and len(WORD.findall(a)) <= 4 and not b.endswith("?"):
                short_q += 1
                if short_q > 1:
                    flag(0, "move", f'self-answered question: "{a} {b[:30]}"', "state it; keep one at most", 2)

    if len(lengths) >= 8:
        mean = statistics.mean(lengths)
        sd = statistics.pstdev(lengths)
        if mean and sd / mean < 0.35:
            flag(0, "rhythm", f"sentence lengths too even (avg {mean:.1f}, spread {sd:.1f})", "mix short punches with longer lines", 3)

    limit = 25 if spoken_only else 35
    for s, n in zip(sents, lengths):
        if n > limit:
            flag(0, "long", f"{n}-word sentence: \"{s[:50]}...\"", "split it; one breath per line", 1)

    triplets = len(TRIPLET.findall(body))
    allowed_t = 1 + n_words // 250
    if triplets > allowed_t:
        flag(0, "habit", f"{triplets} 'X, Y and Z' lists", "use two items, or one strong one", triplets - allowed_t)

    tri = Counter(
        " ".join(words[i:i + 3]) for i in range(len(words) - 2)
        if not all(w in STOP for w in words[i:i + 3])
    )
    for gram, c in tri.most_common(5):
        if c >= 3:
            flag(0, "repeat", f'"{gram}" x{c}', "say it once, unless it's a deliberate refrain", 1)

    if n_words >= 80:
        long_words = sum(1 for w in words if len(w) >= 13)
        if long_words / n_words > 0.025:
            flag(0, "words", f"{long_words} very long words", "swap for short ones", 2)

    multi = [p for p in paras if len(p) >= 2]
    if len(multi) >= 3:
        mic = sum(1 for p in multi if len(WORD.findall(p[-1])) <= 4)
        if mic / len(multi) >= 0.6:
            flag(0, "habit", f"{mic}/{len(multi)} paragraphs end on a mic-drop line", "let some paragraphs just end", 2)

    score = sum(f["weight"] for f in flags)
    stats = {
        "words": n_words,
        "sentences": len(sents),
        "avg_len": round(statistics.mean(lengths), 1) if lengths else 0,
        "spread": round(statistics.pstdev(lengths), 1) if lengths else 0,
        "per_100_words": round(score * 100 / n_words, 1) if n_words else 0,
    }
    return {"score": score, "stats": stats, "flags": flags}


def report(name, r):
    s = r["stats"]
    print(f"{name}  score {r['score']}  ({s['words']} words, {s['sentences']} sentences, "
          f"avg {s['avg_len']}, spread {s['spread']}, {s['per_100_words']}/100w)")
    for f in sorted(r["flags"], key=lambda x: (x["line"], x["kind"])):
        where = f"L{f['line']}" if f["line"] else "  -"
        fix = f"  -> {f['fix']}" if f["fix"] else ""
        print(f"  {where:<5} {f['kind']:<7} {f['what']}{fix}")
    if not r["flags"]:
        print("  clean")


SLOP = ("In today's fast-paced world, creators must navigate an ever-evolving landscape. "
        "It's not just about views, it's about connection. Let's dive in. The result? A vibrant "
        "tapestry of stories that truly resonate. The impact? Profound. Ultimately, it's a testament "
        "to the power of authenticity.")
CLEAN = ("In 1919 a steel tank in Boston split open. Two million gallons of molasses came out as a wave. "
         "It was taller than a house and faster than a man could run. Twenty-one people died. "
         "The company had painted the tank brown. Why brown? Because it leaked, and brown hid the leaks.")


def main():
    ap = argparse.ArgumentParser(description="Flag machine-writing tells in text.")
    ap.add_argument("files", nargs="*", help="files to check, or - for stdin")
    ap.add_argument("--spoken", action="store_true", help="only check spoken lines (VO:, NAME:)")
    ap.add_argument("--json", action="store_true", help="print JSON")
    ap.add_argument("--docs", action="store_true", help='ignore "quoted" examples and `code` (for docs about writing)')
    ap.add_argument("--max-score", type=int, default=None, help="exit 1 if a file scores above this")
    ap.add_argument("--kill-list", default=None, help="extra kill list file")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    lists = [DEFAULT_LIST, Path.cwd() / ".creator" / "kill-list.txt", os.environ.get("CREATOR_KILL_LIST"), a.kill_list]
    kill = load_kill_list(lists)
    if not kill:
        print(f"warning: no kill list found at {DEFAULT_LIST}", file=sys.stderr)

    if a.self_test:
        bad, good = check(SLOP, kill)["score"], check(CLEAN, kill)["score"]
        ok = bad >= 10 and good <= 3
        print(f"self-test: slop sample {bad}, clean sample {good} -> {'ok' if ok else 'FAILED'}")
        sys.exit(0 if ok else 1)

    if not a.files:
        ap.print_help()
        sys.exit(2)

    results, failed = {}, False
    for f in a.files:
        if f == "-":
            name, text = "stdin", sys.stdin.read()
        else:
            p = Path(f)
            if not p.is_file():
                print(f"error: {f} not found", file=sys.stderr)
                sys.exit(2)
            name, text = f, p.read_text(encoding="utf-8")
        r = check(text, kill, a.spoken, a.docs)
        results[name] = r
        if a.max_score is not None and r["score"] > a.max_score:
            failed = True
        if not a.json:
            report(name, r)
    if a.json:
        print(json.dumps(results, indent=2))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

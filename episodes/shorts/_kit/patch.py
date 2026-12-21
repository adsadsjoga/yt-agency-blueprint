"""patch helper: from patch import sub; sub(reel, file, (old, new), ...) - every old text must exist"""
import glob
def sub(reel, f, *ps):
    p = glob.glob(f"reel-{reel}-*/src/{f}")[0]; s = open(p, encoding="utf-8").read()
    for a, b in ps:
        assert a in s, (reel, f, a)
        s = s.replace(a, b)
    open(p, "w", encoding="utf-8", newline="\n").write(s)

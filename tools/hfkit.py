"""hfkit.py - shared builder for My YouTube Channel HyperFrames episodes.

Colours and fonts come from channel.json (single source of truth), so a palette
change after the Google Flow tests is: edit channel.json, re-run the episode's
build.py, re-render.

Used by episodes/<ep>/build.py:
    from hfkit import Episode
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANNEL = json.loads((ROOT / "channel.json").read_text(encoding="utf-8"))
GSAP = "https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"


def tokens_css():
    c = CHANNEL["theme"]["colors"]
    f = CHANNEL["theme"]["fonts"]
    font_face = ""
    if f.get("display") == "Space Grotesk":
        font_face = "@font-face { font-family: 'Space Grotesk'; src: url('assets/fonts/SpaceGrotesk.ttf'); font-weight: 300 700; }\n"
    return f"""
{font_face}:root {{
  --bg: {c['bg']}; --surface: {c['surface']}; --paper-tech: {c['paperTech']};
  --text-primary: {c['textPrimary']}; --text-on-light: {c['textOnLight']};
  --accent-primary: {c['accentPrimary']}; --accent-secondary: {c['accentSecondary']};
  --grid-line: color-mix(in srgb, {c['accentPrimary']} 12%, transparent);
  --font-display: '{f['display']}', sans-serif; --font-mono: '{f['mono']}', monospace; --font-body: '{f['body']}', sans-serif;
}}
.mono {{ font-family: var(--font-mono); font-variant-numeric: tabular-nums; }}
.disp {{ font-family: var(--font-display); }}
"""


def fmt(t):
    return f"{t:.3f}".rstrip("0").rstrip(".") if t else "0"


def _norm(text):
    return re.sub(r"[^\w'-]", "", text).lower()


class Words:
    """Word anchors from assets/script-words.json, so scene and SFX times follow
    the narration instead of hand-typed seconds. Change the voice, re-run
    tts + align_words, re-run build.py: everything anchored moves with it.

    Key syntax (case and punctuation ignored):
        "multiplies"        the only "multiplies" in the script (error if not unique)
        "Saturn Five#2"     2nd occurrence of the phrase "Saturn Five"
        "came home:end"     end of the phrase instead of its start
        "eight ^kilometers" match the phrase, anchor on the word marked ^
    """

    def __init__(self, words_json):
        self.words = json.loads(Path(words_json).read_text(encoding="utf-8"))
        self.toks = [_norm(w["text"]) for w in self.words]

    def find(self, key):
        edge = "start"
        if key.endswith(":end"):
            key, edge = key[:-4], "end"
        nth = None
        if "#" in key:
            key, n = key.rsplit("#", 1)
            nth = int(n)
        parts = key.split()
        mark = next((j for j, x in enumerate(parts) if x.startswith("^")), None)
        seq = [_norm(x.lstrip("^")) for x in parts]
        hits = [i for i in range(len(self.toks) - len(seq) + 1) if self.toks[i:i + len(seq)] == seq]
        if not hits:
            raise KeyError(f'word anchor "{key}" not found in the script')
        if nth is None and len(hits) > 1:
            raise KeyError(f'word anchor "{key}" occurs {len(hits)} times: use "{key}#1" .. "{key}#{len(hits)}" or a longer phrase')
        if nth is not None and not 1 <= nth <= len(hits):
            raise KeyError(f'word anchor "{key}#{nth}": only {len(hits)} occurrence(s)')
        i = hits[(nth or 1) - 1]
        if mark is not None:
            return self.words[i + mark], edge
        return self.words[i] if edge == "start" else self.words[i + len(seq) - 1], edge

    def t(self, key, offset=0.0):
        """Narration time (s) of an anchor, plus an optional offset."""
        w, edge = self.find(key)
        return round(w[edge] + offset, 3)

    def sub_at(self, js):
        """Replace at("key") / at("key", 0.3) in scene JS with at(<narration seconds>)."""
        def rep(m):
            return f"at({fmt(self.t(m.group(1), float(m.group(2) or 0)))})"
        return re.sub(r'at\("([^"]+)"(?:\s*,\s*(-?[\d.]+))?\)', rep, js)


class Episode:
    def __init__(self, folder, width, height, duration):
        self.dir = Path(folder)
        self.w, self.h, self.duration = width, height, duration
        self.scenes = []   # (id, start, dur, track, kind)
        self.audio = []    # dicts
        (self.dir / "compositions").mkdir(exist_ok=True)

    # ---------- scenes ----------
    def scene(self, sid, start, end, css, html, js, track=1, kind="graphics"):
        dur = round(end - start, 3)
        doc = f"""<template>
  <style>
{tokens_css()}
#root {{ position: absolute; inset: 0; overflow: hidden; background: var(--bg); color: var(--text-primary); font-family: var(--font-body); }}
{css}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="{self.w}" data-height="{self.h}">
{html}
  </div>
  <script>
    (function () {{
      const tl = gsap.timeline({{ paused: true }});
      const D = {dur};
      const q = (s) => document.querySelector(s);
      const nf = (v, d = 0) => Number(v).toLocaleString("en-US", {{ minimumFractionDigits: d, maximumFractionDigits: d }});
{js}
      window.__timelines["{sid}"] = tl;
    }})();
  </script>
</template>
"""
        (self.dir / "compositions" / f"{sid}.html").write_text(doc, encoding="utf-8")
        self.scenes.append((sid, start, dur, track, kind))

    # ---------- audio ----------
    def add_audio(self, aid, src, start, volume=1.0, track=10, duration=None, fade_in=None, fade_out=None, media_start=None):
        self.audio.append(dict(id=aid, src=src, start=start, volume=volume, track=track,
                               duration=duration, fade_in=fade_in, fade_out=fade_out, media_start=media_start))

    def sfx(self, aid, name, hit_at, peak, volume=0.5, track=12):
        """Place an effect so its measured peak lands one frame after hit_at."""
        src = None
        for ext in ("", ".mp3", ".ogg", ".wav"):
            cand = f"assets/sfx/{name}{ext}"
            if (self.dir / cand).is_file():
                src = cand
                break
        if src is None:
            raise FileNotFoundError(f"SFX '{name}' not found under {self.dir / 'assets' / 'sfx'}")
        import subprocess
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(self.dir / src)], capture_output=True, text=True).stdout.strip())
        start = round(max(0, hit_at + 1 / 30 - peak), 3)
        self.add_audio(aid, src, start, volume, track, duration=round(min(d, self.duration - start), 3))

    # ---------- captions ----------
    def captions(self, words_json, merges, max_words=3, y_bottom=None, font_px=74, max_width=None,
                 fixes=None, lead=0.0, sid="captions", style="vertical", warp=None):
        """warp: optional fn(film_time) -> film_time, e.g. to open a gap for a channel intro."""
        words = json.loads(Path(words_json).read_text(encoding="utf-8"))
        for k, (s, e) in (fixes or {}).items():
            for w in words:
                if w["id"] == k:
                    w["start"], w["end"] = s, e
        # merge spoken phrases into their display form ("twelve hundred" -> "1,200")
        toks, i = [], 0
        while i < len(words):
            hit = None
            for seq, disp in merges:
                n = len(seq)
                got = [re.sub(r"[^\w'-]", "", w["text"]).lower() for w in words[i:i + n]]
                if got == [s.lower() for s in seq]:
                    last = words[i + n - 1]["text"][-1]
                    hit = (n, disp + (last if last in ".,?!" and not disp.endswith(last) else ""))
                    break
            if hit:
                n, disp = hit
                toks.append({"text": disp, "start": words[i]["start"] + lead, "end": words[i + n - 1]["end"] + lead})
                i += n
            else:
                w = words[i]
                toks.append({"text": w["text"], "start": w["start"] + lead, "end": w["end"] + lead})
                i += 1
        if warp:
            for t in toks:
                t["start"], t["end"] = warp(t["start"]), warp(t["end"])
        groups, cur = [], []
        for j, t in enumerate(toks):
            cur.append(t)
            nxt = toks[j + 1] if j + 1 < len(toks) else None
            brk = (t["text"][-1] in ".?!,;:" or nxt is None or len(cur) >= max_words
                   or (nxt and nxt["start"] - t["end"] >= 0.15))
            if brk:
                groups.append(cur)
                cur = []
        items, js = [], []
        for g_i, g in enumerate(groups):
            st = max(0.15, g[0]["start"] - 0.05)
            nxt_st = groups[g_i + 1][0]["start"] - 0.05 if g_i + 1 < len(groups) else g[-1]["end"] + 0.6
            en = min(max(g[-1]["end"] + 0.25, st + 0.5), nxt_st) if g_i + 1 < len(groups) else nxt_st
            dur = round(en - st, 3)
            spans = " ".join(f'<span id="cw{g_i}_{k}" class="cw">{t["text"]}</span>' for k, t in enumerate(g))
            items.append(f'<div id="cg{g_i}" class="clip cg" data-start="{fmt(st)}" data-duration="{fmt(dur)}" data-track-index="0"><div id="cgi{g_i}" class="cgi">{spans}</div></div>')
            fi = round(min(0.14, dur / 3), 3)
            fo = round(min(0.1, dur / 3), 3)
            js.append(f'tl.fromTo("#cgi{g_i}", {{opacity: 0, y: 14}}, {{opacity: 1, y: 0, duration: {fi}, ease: "power2.out"}}, {fmt(st)});')
            for k, t in enumerate(g):
                js.append(f'tl.set("#cw{g_i}_{k}", {{color: "var(--accent-primary)"}}, {fmt(max(st, t["start"]))});')
                js.append(f'tl.set("#cw{g_i}_{k}", {{color: "var(--text-primary)"}}, {fmt(max(st + 0.01, t["end"]))});')
            js.append(f'tl.to("#cgi{g_i}", {{opacity: 0, duration: {fo}, ease: "power2.in"}}, {fmt(en - fo)});')
        mw = max_width or (768 if style == "vertical" else 1500)
        yb = y_bottom if y_bottom is not None else (self.h - 1248 if style == "vertical" else 110)
        css = f"""
#root {{ background: transparent; }}
.cg {{ position: absolute; left: 0; right: 0; bottom: {yb}px; text-align: center; overflow: visible; }}
.cgi {{ display: inline-block; max-width: {mw}px; font-family: var(--font-body); font-weight: 800; font-size: {font_px}px; line-height: 1.12;
  color: var(--text-primary); letter-spacing: -0.01em; text-shadow: 0 3px 0 rgba(0,0,0,.55), 0 0 26px rgba(0,0,0,.85); }}
""" + (".cgi { background: rgba(7,9,13,.78); padding: 6px 22px 10px; border-radius: 10px; }\n" if style != "vertical" else "")
        fit = f"""
      document.querySelectorAll(".cgi").forEach((el) => {{
        if (window.__hyperframes && window.__hyperframes.fitTextFontSize) {{
          const r = window.__hyperframes.fitTextFontSize(el.textContent, {{ fontFamily: "{CHANNEL['theme']['fonts'].get('body', 'Inter')}", fontWeight: 800, maxWidth: {mw}, baseFontSize: {font_px}, minFontSize: 44, step: 2 }});
          if (r && r.fontSize) el.style.fontSize = r.fontSize + "px";
        }}
      }});"""
        end = self.duration
        self.scene(sid, 0, end, css, "\n".join(items), fit + "\n" + "\n".join("      " + x for x in js), track=3, kind="captions")
        return groups

    # ---------- root ----------
    def write_root(self, title, extra_css=""):
        hosts = []
        for sid, st, dur, track, kind in self.scenes:
            hosts.append(f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" '
                         f'data-start="{fmt(st)}" data-duration="{fmt(dur)}" data-track-index="{track}" data-track-kind="{kind}" '
                         f'data-width="{self.w}" data-height="{self.h}"></div>')
        auds = []
        for a in self.audio:
            attrs = [f'id="{a["id"]}"', f'src="{a["src"]}"', 'class="clip"', f'data-start="{fmt(a["start"])}"',
                     f'data-track-index="{a["track"]}"', f'data-volume="{a["volume"]}"']
            if a["duration"]:
                attrs.append(f'data-duration="{fmt(a["duration"])}"')
            if a["fade_in"]:
                attrs.append(f'data-fade-in="{a["fade_in"]}"')
            if a["fade_out"]:
                attrs.append(f'data-fade-out="{a["fade_out"]}"')
            if a["media_start"]:
                attrs.append(f'data-media-start="{a["media_start"]}"')
            auds.append("      <audio " + " ".join(attrs) + "></audio>")
        doc = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={self.w}, height={self.h}" />
    <title>{title}</title>
    <script src="{GSAP}"></script>
    <style>
{tokens_css()}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {self.w}px; height: {self.h}px; overflow: hidden; background: var(--bg); }}
      #root {{ position: relative; width: 100%; height: 100%; }}
{extra_css}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{fmt(self.duration)}" data-width="{self.w}" data-height="{self.h}">
{chr(10).join(hosts)}
{chr(10).join(auds)}
    </div>
    <script>
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""
        (self.dir / "index.html").write_text(doc, encoding="utf-8")

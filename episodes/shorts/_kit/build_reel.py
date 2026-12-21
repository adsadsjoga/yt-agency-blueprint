"""Build a My YouTube Channel 9:16 reel from src/ into index.html + compositions/.

    python episodes/shorts/_kit/build_reel.py episodes/shorts/reel-04-dam-earth

src/reel.json
  title, duration, colors {bg, ink, a1, a2}
  scenes: [[id, start], ...]        start = seconds or "phrase|offset|occurrence" (word anchor)
  sfx:    [[kind, when, vol?], ...] kind = beep | impact | whoosh; when like a scene start
          (impact/whoosh are placed so their peak lands on `when`; every scene cut gets a whoosh)
src/<scene-id>.html  three parts split by the markers <!--css-->, <!--html-->, <!--js-->.
  The js part gets `tl` (paused timeline), `D` (scene duration), `S0` (scene start), `W` (words)
  and the kit (`K`, `at(phrase, offset, occurrence)` -> local seconds) in scope.
"""
import json, pathlib, re, shutil, sys

KIT = pathlib.Path(__file__).resolve().parent
SHORTS = KIT.parent
AUDIO_SRC = KIT / "audio"
SFX = {  # file, clip length, peak offset, volume
    "beep": ("scan-beep.mp3", 0.144, 0.0, 0.28),
    "whoosh": ("whoosh.mp3", 1.58, 0.508, 0.22),
    "impact": ("impact-boom.mp3", 3.039, 1.514, 0.34),
}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main(reel):
    reel = pathlib.Path(reel).resolve()
    cfg = json.loads((reel / "src" / "reel.json").read_text(encoding="utf-8"))
    sw = reel / "assets" / "script-words.json"  # script-aligned words (preferred anchor source)
    words = json.loads((sw if sw.exists() else reel / "assets" / "words.json").read_text(encoding="utf-8", errors="replace"))
    words = words.get("words", words) if isinstance(words, dict) else words
    W = [{"word": w.get("word", w.get("text", "")), "start": round(w["start"], 3), "end": round(w["end"], 3)} for w in words]
    NW = [norm(w["word"]) for w in W]
    vo_end = W[-1]["end"]

    def at(spec):
        if isinstance(spec, (int, float)):
            return float(spec)
        parts = spec.split("|")
        phrase, off = parts[0], float(parts[1]) if len(parts) > 1 and parts[1] else 0.0
        occ = int(parts[2]) if len(parts) > 2 else 1
        p = [norm(x) for x in phrase.split() if norm(x)]
        seen = 0
        for i in range(len(NW) - len(p) + 1):
            if NW[i:i + len(p)] == p:
                seen += 1
                if seen == occ:
                    return round(W[i]["start"] + off, 3)
        sys.exit(f"anchor not found: {spec}")

    D = cfg["duration"]
    starts = [round(at(s), 3) for _, s in cfg["scenes"]]
    scenes = []
    for i, (sid, _) in enumerate(cfg["scenes"]):
        end = starts[i + 1] if i + 1 < len(starts) else D
        scenes.append((sid, starts[i], round(end - starts[i], 3)))

    kit_js = (KIT / "kit.js").read_text(encoding="utf-8")
    if "three" in cfg.get("libs", []):  # Three.js helpers (K3) for 3D scenes
        kit_js += "\n" + (KIT / "kit3d.js").read_text(encoding="utf-8")
    kit_css = (KIT / "kit.css").read_text(encoding="utf-8")
    theme = reel / "src" / "_theme.css"  # optional per-reel look (fonts, type, credits), appended after kit.css
    if theme.exists():
        kit_css += "\n" + theme.read_text(encoding="utf-8")
    LIBS = {"three": "https://cdn.jsdelivr.net/npm/three@0.147.0/build/three.min.js"}
    libs = "".join(f'\n    <script src="{LIBS[l]}"></script>' for l in cfg.get("libs", []))
    comp = reel / "compositions"
    comp.mkdir(exist_ok=True)
    for sid, s0, dur in scenes:
        src = (reel / "src" / f"{sid}.html").read_text(encoding="utf-8")
        # @@include(name): shared snippet from <reel>/src or _kit/parts
        while "@@include(" in src:
            src = re.sub(r"@@include\(([\w.-]+)\)", lambda k: next(p for p in (reel / "src" / k[1], KIT / "parts" / k[1]) if p.exists()).read_text(encoding="utf-8"), src)
        m = re.match(r"\s*<!--css-->(.*)<!--html-->(.*)<!--js-->(.*)", src, re.S)
        if not m:
            sys.exit(f"{sid}: missing <!--css--> <!--html--> <!--js--> markers")
        css, body, js = m.groups()
        html = f"""<template>
  <style>
{kit_css}
{css.strip()}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="1080" data-height="1920">
{body.strip()}
  </div>
  <script>
    (() => {{
      const W = {json.dumps(W, separators=(",", ":"))};
      const S0 = {s0};
      const D = {dur};
{kit_js}
      const tl = gsap.timeline({{ paused: true }});
{js.strip()}
      window.__timelines["{sid}"] = tl;
    }})();
  </script>
</template>
"""
        (comp / f"{sid}.html").write_text(html, encoding="utf-8")

    # ---- audio ----
    (reel / "assets" / "audio").mkdir(parents=True, exist_ok=True)
    for f, *_ in SFX.values():
        if not (reel / "assets" / "audio" / f).exists():
            shutil.copy2(AUDIO_SRC / f, reel / "assets" / "audio" / f)
    if not (reel / "assets" / "audio" / "bgm.wav").exists():
        shutil.copy2(AUDIO_SRC / "bgm.wav", reel / "assets" / "audio" / "bgm.wav")

    cues = [("whoosh", s0, None) for _, s0, _ in scenes[1:]]
    cues += [(k, at(w), (v[0] if v else None)) for k, w, *v in cfg.get("sfx", [])]
    lanes = {}  # kind -> list of lane end times
    base = {"beep": 3, "whoosh": 6, "impact": 9}
    audio = []
    n = {}
    for kind, t, vol in sorted(cues, key=lambda c: c[1]):
        f, ln, peak, v = SFX[kind]
        st = round(max(0.0, t - peak), 3)
        ends = lanes.setdefault(kind, [])
        lane = next((i for i, e in enumerate(ends) if e <= st), None)
        if lane is None:
            ends.append(0); lane = len(ends) - 1
        ends[lane] = st + ln
        n[kind] = n.get(kind, 0) + 1
        audio.append(f'      <audio id="sfx-{kind}-{n[kind]}" class="clip" src="assets/audio/{f}" data-start="{st}" '
                     f'data-duration="{ln}" data-track-index="{base[kind] + lane}" data-volume="{vol or v}"></audio>')

    c = cfg["colors"]
    hosts = "\n".join(
        f'      <div id="{sid}" class="clip" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html"\n'
        f'        data-start="{s0}" data-duration="{dur}" data-track-index="0" data-track-kind="graphics" '
        f'data-width="1080" data-height="1920" style="z-index: {i + 1}"></div>'
        for i, (sid, s0, dur) in enumerate(scenes))
    index = f"""<!doctype html>
<html
  lang="en"
  data-composition-variables='[
    {{"id":"color-bg","type":"color","label":"Background","default":"{c['bg']}"}},
    {{"id":"color-ink","type":"color","label":"Ink","default":"{c['ink']}"}},
    {{"id":"color-a1","type":"color","label":"Accent 1","default":"{c['a1']}"}},
    {{"id":"color-a2","type":"color","label":"Accent 2","default":"{c['a2']}"}}
  ]'
>
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <title>{cfg['title']}</title>
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>{libs}
    <style>
      :root {{ --color-bg: {c['bg']}; --color-ink: {c['ink']}; --color-a1: {c['a1']}; --color-a2: {c['a2']}; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: var(--color-bg); font-family: "Inter", sans-serif; }}
      #root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{D}" data-width="1080" data-height="1920">
{hosts}

      <audio id="bgm-bed" class="clip" src="assets/audio/bgm.wav" data-start="0" data-duration="{D}" data-track-index="1"
        data-volume="{cfg.get('bgmVolume', 0.12)}" data-fade-in="0.3" data-fade-out="2.0"></audio>
      <!-- English narration, Kokoro am_puck (assets/narration.wav; words.json absolute) -->
      <audio id="vo-main" class="clip" src="assets/narration.wav" data-start="0" data-duration="{round(vo_end + 0.3, 2)}" data-track-index="2" data-volume="1"></audio>
{chr(10).join(audio)}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""
    (reel / "index.html").write_text(index, encoding="utf-8")
    name = reel.name
    tpl = SHORTS / "reel-07-europa-ocean"
    for f in ("hyperframes.json", "package.json"):
        if not (reel / f).exists():
            (reel / f).write_text((tpl / f).read_text(encoding="utf-8").replace("reel-07-europa-ocean", name), encoding="utf-8")
    if not (reel / "meta.json").exists():
        (reel / "meta.json").write_text(json.dumps({"id": name, "name": name, "createdAt": "2026-12-20T00:00:00.000Z"}), encoding="utf-8")
    print(f"{name}: {len(scenes)} scenes, {len(audio)} sfx, {D}s (VO ends {vo_end}s)")
    for sid, s0, dur in scenes:
        print(f"  {sid:22s} {s0:7.2f} +{dur:.2f}")


if __name__ == "__main__":
    main(sys.argv[1])

#!/usr/bin/env python3
"""fila_render.py — Live render queue monitor (auto-discovers HyperFrames projects under episodes/).

Run: python tools/fila_render.py -> open http://127.0.0.1:8212
"""
from __future__ import annotations

import glob
import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPISODES = ROOT / "episodes"
_CFG = json.loads((ROOT / "channel.json").read_text(encoding="utf-8")) if (ROOT / "channel.json").is_file() else {}
CHANNEL_NAME = _CFG.get("name", "YouTube Channel")
PORT = int((_CFG.get("ports") or {}).get("renderQueue", 8212))
VOICE_ID = (_CFG.get("voice") or {}).get("voiceId", "am_puck")
TARGET_LUFS = (_CFG.get("audio") or {}).get("targetLufs", -14.5)


def discover_projects() -> list[tuple[str, Path, Path | None]]:
    found = []
    if not EPISODES.is_dir():
        return found
    for idx in sorted(EPISODES.rglob("index.html")):
        if any(part.startswith((".", "node_modules", "_")) for part in idx.parts):
            continue
        proj = idx.parent
        rel = proj.relative_to(EPISODES).as_posix()
        renders_finals = sorted((proj / "renders").glob("*_final.mp4"), key=lambda p: p.stat().st_mtime, reverse=True) if (proj / "renders").is_dir() else []
        delivery_mp4s = sorted((proj / "delivery").glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True) if (proj / "delivery").is_dir() else []
        mp4 = renders_finals[0] if renders_finals else (delivery_mp4s[0] if delivery_mp4s else None)
        found.append((rel, proj, mp4))
    return found


def project_frames(proj: Path) -> int:
    html = (proj / "index.html").read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'data-duration="([\d.]+)"', html)
    return max(1, round(float(m.group(1)) * 30)) if m else 1


def active_render():
    lock = Path.home() / ".cache" / "hyperframes" / "locks" / "render.lock"
    if not lock.is_file():
        return None
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    frames = 0
    mb = 0.0
    for d in glob.glob(tempfile.gettempdir() + "/hf-render-*"):
        try:
            owner = json.loads(Path(d, "owner.json").read_text(encoding="utf-8"))
            if owner.get("pid") != data.get("pid"):
                continue
            cap = Path(d, "captured-frames")
            if cap.is_dir():
                frames = len(os.listdir(cap))
            vo = Path(d, "video-only.mp4")
            if vo.is_file():
                mb = vo.stat().st_size / 1e6
        except (OSError, ValueError):
            pass
    return os.path.normcase(os.path.normpath(data.get("project", ""))), frames, mb, time.time() - data.get("startedAt", 0) / 1000


def _format_eta(elapsed: float, ratio: float) -> str:
    if ratio <= 0.02 or elapsed <= 5:
        return "calculando previsão..."
    rem = max(0.0, elapsed * (1.0 - ratio) / ratio)
    fin = time.strftime("%H:%M", time.localtime(time.time() + rem))
    if rem < 60:
        return f"~{int(round(rem))}s restantes (prev. {fin})"
    return f"~{rem / 60:.0f} min restantes (prev. {fin})"


def parse_calendar() -> dict[str, dict]:
    """Map episode relative path -> {prio, agenda, yt, mins_left}."""
    cal = ROOT / "ops" / "CALENDAR.md"
    if not cal.is_file():
        return {}
    mapping: dict[str, dict] = {}
    idx = 0
    now_utc = datetime.now(timezone.utc)
    for line in cal.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.startswith("|") or "episodes/" not in line:
            continue
        cols = [c.strip().replace("*", "").replace("`", "") for c in line.split("|")[1:-1]]
        if len(cols) < 7:
            continue
        m_path = re.search(r"episodes/([a-zA-Z0-9_/-]+)", cols[5])
        if not m_path:
            continue
        rel = m_path.group(1).strip("/")
        idx += 1
        st_raw = cols[6].upper()
        if "RE-RENDERIZANDO" in st_raw or "RENDERIZANDO" in st_raw:
            yt = "Renderizando"
        elif "RE-RENDER" in st_raw or "RE-UPLOAD" in st_raw:
            yt = "Re-upload YT"
        elif "PUBLICADO" in st_raw:
            yt = "Publicado YT"
        elif "AGENDADO" in st_raw:
            yt = "Agendado YT"
        elif "PRONTO" in st_raw and "CLAUDE" not in st_raw:
            yt = "Pronto p/ agendar"
        else:
            yt = "Em produção"
        mins_left = None
        m_dt = re.match(r"(\d{2})/(\d{2})", cols[0])
        m_tm = re.match(r"(\d{2}):(\d{2})", cols[3])
        if m_dt and m_tm:
            try:
                day, month = int(m_dt.group(1)), int(m_dt.group(2))
                year = now_utc.year + (1 if now_utc.month == 12 and month == 1 else 0)
                target = datetime(year, month, day,
                                  int(m_tm.group(1)), int(m_tm.group(2)), tzinfo=timezone.utc)
                mins_left = int((target - now_utc).total_seconds() // 60)
            except ValueError:
                pass
        mapping[rel] = {"prio": idx, "agenda": f"{cols[0]} · {cols[3]}", "yt": yt, "mins_left": mins_left}
    return mapping


def _has_any(proj: Path, patterns: tuple[str, ...]) -> bool:
    return any(any(proj.glob(p)) for p in patterns)


def get_state() -> dict:
    act = active_render()
    cal = parse_calendar()
    items = []
    rem_total_sec = 0.0
    for name, proj, mp4 in discover_projects():
        total = project_frames(proj)
        cinfo = cal.get(name, {})
        has_script = _has_any(proj, ("script.txt", "assets/script.txt", "EPISODE_BRIEF.md", "narration.json", "SPEC.md"))
        has_audio = _has_any(proj, ("narration.json", "assets/narration.wav", "assets/words.json", "assets/script-words.json", "assets/audio/*.wav", "audio/*.wav"))
        has_images = _has_any(proj, ("assets/images/*", "s*.jpg", "s*.png", "thumb*.png", "thumb*.jpg"))
        has_html = (proj / "index.html").is_file()
        yt_state = cinfo.get("yt", "")
        yt_done = yt_state in ("Agendado YT", "Publicado YT")
        is_short = name.startswith("shorts/") or name.endswith("/short") or name.startswith("standalone/")

        item = {
            "nome": name,
            "tipo": "Short 9:16" if is_short else "Longo 16:9",
            "seg": round(total / 30, 1),
            "pct": 0,
            "est": "aguardando",
            "det": "HTML montado — aguardando vez na fila de render MP4",
            "prio": cinfo.get("prio", 999),
            "agenda": cinfo.get("agenda", ""),
            "yt": yt_state,
            "mins_left": cinfo.get("mins_left"),
            "steps": {
                "script": has_script,
                "audio": has_audio,
                "images": has_images,
                "html": has_html,
                "mp4": False,
                "yt": yt_done,
            },
        }
        has_tx = (
            (proj / "renders").is_dir()
            and any((time.time() - p.stat().st_mtime) < 600 for p in (proj / "renders").glob("*.hf-transaction-*"))
        )
        if act and os.path.normcase(os.path.normpath(str(proj))) == act[0]:
            frames, mb, elapsed = act[1], act[2], act[3]
            if frames > 0:
                ratio = min(0.99, frames / total)
                prog = f"{frames}/{total} quadros"
            elif mb > 0.2:
                prev_mb = (mp4.stat().st_size / 1e6) if (mp4 and mp4.is_file()) else (total / 30.0 * 0.35)
                est_mb = max(mb * 1.05, prev_mb)
                ratio = min(0.99, mb / est_mb)
                prog = f"~{mb:.0f}/{est_mb:.0f} MB"
            else:
                ratio = 0.0
                prog = "iniciando..."
            if ratio > 0.02 and elapsed > 5:
                rem_total_sec += max(0.0, elapsed * (1.0 - ratio) / ratio)
            pct = min(99, int(100 * ratio))
            eta = _format_eta(elapsed, ratio)
            item.update(
                pct=pct,
                est="renderizando" if ratio < 0.99 else "finalizando",
                det=f"{prog} · {elapsed / 60:.1f} min decorridos · {eta}",
            )
        elif has_tx:
            item.update(pct=5, est="renderizando", det="transação HyperFrames ativa em renders/")
        elif mp4 and mp4.is_file() and mp4.stat().st_size > 100_000:
            mp4_mtime = mp4.stat().st_mtime
            stale_files = [proj / "index.html", proj / "assets/audio/bgm.wav"]
            for sub in ("compositions", "scenes"):
                if (proj / sub).is_dir():
                    stale_files.extend((proj / sub).glob("*.html"))
            stale = any(f.is_file() and f.stat().st_mtime > mp4_mtime for f in stale_files)
            if stale:
                rem_total_sec += (total / 30.0) * 2.5
                item.update(pct=0, est="re-render", det=f"HTML/áudio editado depois de {mp4.name} — precisa re-renderizar")
            else:
                item["steps"]["mp4"] = True
                item.update(pct=100, est="pronto", det=f"{mp4.name} ({mp4.stat().st_size / 1e6:.1f} MB)")
        items.append(item)
    order = {"renderizando": 0, "finalizando": 0, "re-render": 1, "aguardando": 2, "pronto": 3}
    items.sort(key=lambda x: (order.get(x["est"], 9), x["prio"], x["nome"]))
    seq = 0
    for it in items:
        if it["est"] != "pronto":
            seq += 1
            it["seq"] = seq
        else:
            it["seq"] = None
    return {"hora": time.strftime("%H:%M:%S"), "fila_min": round(rem_total_sec / 60), "itens": items}


HTML_TEMPLATE = """<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Fila de Render · __CHANNEL_NAME__</title><style>
*{box-sizing:border-box;margin:0}
body{background:#07090D;color:#F1F5F9;font:14px/1.45 system-ui,-apple-system,sans-serif;padding:24px;max-width:1360px;margin:auto}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:14px}
h1{font-size:22px;color:#38BDF8;letter-spacing:-0.01em}
.sub{color:#94A3B8;font-size:13px;margin-top:4px}
.legend{background:#0F172A;border:1px solid #1E293B;border-radius:10px;padding:12px 14px;margin-bottom:16px;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px 18px;font-size:12px;color:#CBD5E1}
.legend b{color:#38BDF8;font-weight:600}
.leg-row{display:flex;gap:8px;align-items:flex-start}
.dot{width:9px;height:9px;border-radius:50%;margin-top:4px;flex-shrink:0}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:16px}
.grp{display:flex;flex-wrap:wrap;gap:6px;background:#0F172A;padding:4px;border-radius:8px;border:1px solid #1E293B}
button,select,input{background:#0F172A;color:#E2E8F0;border:1px solid #334155;border-radius:6px;padding:6px 11px;font:13px system-ui}
button{cursor:pointer;border:none;background:transparent;color:#94A3B8}
button:hover{color:#F1F5F9;background:#1E293B}
button.active{background:#38BDF8;color:#07090D;font-weight:700}
input{min-width:210px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:12px}
.card{background:#0F172A;border:1px solid #1E293B;border-left:4px solid #475569;border-radius:10px;padding:13px 14px;display:flex;flex-direction:column;gap:9px}
.card.on{border-left-color:#F97316;background:#131B2E}
.card.rr{border-left-color:#FACC15}
.card.ok{border-left-color:#38BDF8;opacity:.88}
.ch{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.title{font-weight:700;font-size:14px;color:#F8FAFC;word-break:break-word}
.seq{background:#1E293B;color:#38BDF8;font:700 12px monospace;padding:2px 7px;border-radius:5px;white-space:nowrap}
.badges{display:flex;flex-wrap:wrap;gap:5px}
.tag{padding:2px 7px;border-radius:4px;font-size:11px;background:#1E293B;color:#CBD5E1;white-space:nowrap}
.tag.u{background:#451A03;color:#FDBA74}
.tag.crit{background:#7F1D1D;color:#FCA5A5;font-weight:600}
.tag.yt{border:1px solid #334155;background:#07090D}
.tag.tp{color:#38BDF8}
.prog{display:grid;grid-template-columns:1fr 44px;gap:10px;align-items:center}
.b{height:8px;background:#1E293B;border-radius:4px;overflow:hidden}
.b i{display:block;height:100%;background:#F97316}
.ok .b i{background:#38BDF8}
.rr .b i{background:#FACC15;width:100%!important}
.p{text-align:right;font:600 12px monospace;color:#E2E8F0}
.steps{display:grid;grid-template-columns:repeat(6,1fr);gap:4px}
.st{font-size:11px;text-align:center;padding:3px 2px;border-radius:4px;background:#07090D;color:#475569;border:1px solid #1E293B}
.st.done{color:#38BDF8;border-color:#0369A1;background:#082F49}
.st.cur{color:#FDBA74;border-color:#C2410C;background:#431407;font-weight:700}
.det{font-size:12px;color:#94A3B8}
.empty{color:#64748B;padding:24px;text-align:center;grid-column:1/-1}
</style>
<div class="top">
  <div><h1>Fila de Render · __CHANNEL_NAME__</h1><p class="sub" id="r">carregando...</p></div>
  <button id="leg-btn" style="border:1px solid #334155;background:#0F172A;color:#E2E8F0" onclick="showLeg=!showLeg;document.getElementById('leg').style.display=showLeg?'grid':'none'">Ocultar guia das etapas</button>
</div>
<div class="legend" id="leg">
  <div class="leg-row"><span class="dot" style="background:#38BDF8"></span><div><b>Etapas do vídeo (esq → dir):</b> <b>1. Roteiro</b> (script/SPEC) → <b>2. Voz</b> (__VOICE_ID__) → <b>3. Img</b> (fotos/capas) → <b>4. HTML</b> (montagem HyperFrames) → <b>5. MP4</b> (render __TARGET_LUFS__ LUFS) → <b>6. YT</b> (agendado/publicado).</div></div>
  <div class="leg-row"><span class="dot" style="background:#F97316"></span><div><b>Status da fila (#1, #2... = ordem de render):</b> <b>Renderizando</b> (fazendo MP4 agora) · <b>Re-render</b> (HTML/áudio editado depois do MP4) · <b>Aguardando</b> (HTML pronto, esperando vez) · <b>Pronto</b> (MP4 final ok).</div></div>
</div>
<div class="controls">
  <div class="grp" id="f-est">
    <button class="active" onclick="setEst('pendentes',this)">Pendentes</button>
    <button onclick="setEst('renderizando',this)">Renderizando</button>
    <button onclick="setEst('re-render',this)">Re-render</button>
    <button onclick="setEst('aguardando',this)">Aguardando</button>
    <button onclick="setEst('pronto',this)">Prontos</button>
    <button onclick="setEst('todos',this)">Todos</button>
  </div>
  <div class="grp" id="f-tipo">
    <button class="active" onclick="setTipo('todos',this)">Todos formatos</button>
    <button onclick="setTipo('Longo 16:9',this)">Longos 16:9</button>
    <button onclick="setTipo('Short 9:16',this)">Shorts 9:16</button>
  </div>
  <select id="ord" onchange="render()">
    <option value="fila">Ordenar: Sequência da Fila (#1, #2...)</option>
    <option value="cal">Ordenar: Calendário (P1, P2...)</option>
  </select>
  <input id="q" placeholder="Buscar episódio ou reel..." oninput="render()">
</div>
<div class="grid" id="l"></div>
<script>
let fEst='pendentes',fTipo='todos',showLeg=true,last=null;
function setEst(v,b){fEst=v;document.querySelectorAll('#f-est button').forEach(x=>x.classList.remove('active'));b.classList.add('active');render();}
function setTipo(v,b){fTipo=v;document.querySelectorAll('#f-tipo button').forEach(x=>x.classList.remove('active'));b.classList.add('active');render();}
const STEP_META=[['script','Roteiro','script.txt / SPEC.md'],['audio','Voz','Narração __VOICE_ID__ / áudio'],['images','Img','Fotos, cenas e capa'],['html','HTML','Montagem HyperFrames'],['mp4','MP4','Vídeo final __TARGET_LUFS__ LUFS'],['yt','YT','Agendado / publicado no YouTube']];
function render(){if(!last)return;const d=last;
const ok=d.itens.filter(x=>x.est=='pronto').length;
const rr=d.itens.filter(x=>x.est=='re-render').length;
const ag=d.itens.filter(x=>x.est=='aguardando').length;
const on=d.itens.filter(x=>x.est=='renderizando'||x.est=='finalizando').length;
const eta=d.fila_min>0?` · fila estimada ~${d.fila_min} min`:'';
r.textContent=`${on} renderizando · ${rr} re-render · ${ag} aguardando · ${ok} prontos${eta} · ${d.hora}`;
const term=document.getElementById('q').value.trim().toLowerCase();
const ord=document.getElementById('ord').value;
let vis=d.itens.filter(x=>{
  if(fEst=='pendentes'&&x.est=='pronto')return false;
  else if(fEst!='pendentes'&&fEst!='todos'&&!(fEst=='renderizando'?(x.est=='renderizando'||x.est=='finalizando'):x.est==fEst))return false;
  if(fTipo!='todos'&&x.tipo!=fTipo)return false;
  if(term&&!x.nome.toLowerCase().includes(term))return false;
  return true;
});
if(ord=='cal')vis=[...vis].sort((a,b)=>(a.prio-b.prio)||a.nome.localeCompare(b.nome));
l.innerHTML=vis.length?vis.map(x=>{
  const crit=x.est!='pronto'&&x.mins_left!==null&&x.mins_left<=90;
  const alt=crit?` · ⚠ ${x.mins_left>0?x.mins_left+'m':'agora'}`:'';
  const seqBadge=x.seq?`<span class="seq" title="Posição na fila de render">#${x.seq}</span>`:`<span class="seq" style="color:#38BDF8">OK</span>`;
  const tg=x.agenda?`<span class="tag ${crit?'crit':x.prio<=3?'u':''}">P${x.prio} · ${x.agenda}${alt}</span>`:'';
  const yt=x.yt?`<span class="tag yt">${x.yt}</span>`:'';
  const cls=x.est=='pronto'?'ok':x.est=='re-render'?'rr':x.est=='aguardando'?'f':'on';
  const stHtml=STEP_META.map(([k,lbl,tip])=>{
    const done=x.steps&&x.steps[k];
    const cur=!done&&((k=='mp4'&&(x.est=='renderizando'||x.est=='finalizando'||x.est=='re-render'))||(k=='yt'&&x.est=='pronto'));
    return `<div class="st ${done?'done':cur?'cur':''}" title="${tip}">${lbl}</div>`;
  }).join('');
  return `<div class="card ${cls}"><div class="ch"><span class="title">${x.nome} <span style="color:#64748B;font-weight:400">(${x.seg}s)</span></span>${seqBadge}</div><div class="badges"><span class="tag tp">${x.tipo}</span>${tg}${yt}</div><div class="prog"><div class="b"><i style="width:${x.pct}%"></i></div><span class="p">${x.pct}%</span></div><div class="steps">${stHtml}</div><div class="det"><b>${x.est}</b> · ${x.det}</div></div>`;
}).join(''):'<p class="empty">Nenhum vídeo encontrado com esses filtros.</p>';}
async function poll(){try{last=await(await fetch('/dados')).json();render();}catch(e){r.textContent='Reconectando...'}setTimeout(poll,3000)}poll()</script></html>"""


HTML = (
    HTML_TEMPLATE
    .replace("__CHANNEL_NAME__", CHANNEL_NAME)
    .replace("__VOICE_ID__", str(VOICE_ID))
    .replace("__TARGET_LUFS__", str(TARGET_LUFS))
)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        is_json = self.path == "/dados"
        body = (json.dumps(get_state()) if is_json else HTML).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ("application/json" if is_json else "text/html") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Render monitor ({CHANNEL_NAME}) listening on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

#!/usr/bin/env python3
"""deep_comment_audit.py — Extrai por canal:
1) Comentário mais curtido (espectador, excluindo autopromoção do canal)
2) Comentário com mais respostas/menções (via yt-dlp threads)
3) Sinais explícitos de idade, geração, profissão, hobbies e país do público.

Uso:
  python research/deep_comment_audit.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMMENTS_DIR = ROOT / "comments"
OUT_FILE = ROOT / "DEEP_COMMENT_AND_AGE_REPORT.md"

HEADER_RE = re.compile(r"^# (.+)$")
META_RE = re.compile(r"^- Canal: `([^`]+)` \| (?:Aba|Formato): `([^`]+)` \| Views: `([^`]+)`")
URL_RE = re.compile(r"^- URL: (\S+)")
COMMENT_RE = re.compile(r"^\d+\. \*\*\[(\d+) likes\] ([^:]+):\*\* (.+)$")

AGE_SIGNALS = [
    ("16-24 (Estudantes / Gen Z)", [
        r"\bmidterm\b", r"\bsemester\b", r"\bcollege\b", r"\buniversity\b", r"\bschool\b",
        r"\bclass\b", r"\bhomework\b", r"\bbefore gta 6\b", r"\bksp\b", r"\bkerbal\b",
        r"\bspaceflight simulator\b", r"\bouter wilds\b", r"\bace combat\b", r"\bstellaris\b",
        r"\bminecraft\b", r"\bturn(?:ing)? adult\b", r"\bhigh school\b", r"\btextbook\b",
    ]),
    ("25-44 (Millennials / Engenheiros & Profissionais Ativos)", [
        r"\bengineer here\b", r"\bas an? [a-z ]*engineer\b", r"\bi work (?:at|in|on)\b",
        r"\bmy (?:son|daughter|kid|wife|husband)\b", r"\b35 year-old\b", r"\bmillennial\b",
        r"\bcleanroom\b", r"\btake(?:s|ing)? .* to work\b", r"\bjunior engineers\b",
        r"\bmy job\b", r"\bcolleague\b", r"\bmortgage\b", r"\bemployer\b", r"\bmanager\b",
        r"\bi was (?:1[0-6]|8|9) .* (?:9/11|columbia|2001|2003|199\d)\b",
    ]),
    ("45-70+ (Gen X / Boomers / Veteranos & Aposentados)", [
        r"\bretir(?:ed|ing)\b", r"\b30\+ years\b", r"\b27 years\b", r"\b25 years\b",
        r"\b20 years\b", r"\bveteran\b", r"\bformer (?:satellite|fuel|soviet|dod)\b",
        r"\bgrandpa\b", r"\bgrandma\b", r"\b196[0-9]\b", r"\b197[0-9]\b", r"\b198[0-9]\b",
        r"\bat 56\b", r"\bover 40 years\b", r"\bi remember .* (?:70s|80s|1968|197\d|198\d)\b",
        r"\bwhen i was .* in the (?:70s|80s|60s)\b", r"\bksc\b.*'87",
    ]),
]

PERSONA_SIGNALS = [
    ("Engenheiros / Cientistas / Técnicos", [
        r"\bengineer\b", r"\bphysicist\b", r"\bprofessor\b", r"\btechnician\b",
        r"\bcleanroom\b", r"\bsemiconductor\b", r"\bsatellite\b", r"\baerospace\b",
        r"\btherm(?:al)?\b", r"\bmechanical\b", r"\bchemical\b", r"\bnuclear\b",
        r"\bsystem administrator\b", r"\bplanner\b", r"\bmechanic\b",
    ]),
    ("Veteranos Militares / Aviação / Espaço (NASA/USAF/Navy)", [
        r"\bnasa\b", r"\busaf\b", r"\broyal navy\b", r"\bdod\b", r"\bsr-71\b",
        r"\bksc\b", r"\bgoddard\b", r"\bjsc\b", r"\bames\b", r"\bveteran\b",
        r"\bsubmariner?\b", r"\bair traffic controller\b", r"\bpilot\b",
    ]),
    ("Gamers de Simulação & Sci-Fi", [
        r"\bksp\b", r"\bkerbal\b", r"\bace combat\b", r"\bouter wilds\b",
        r"\bstellaris\b", r"\bspaceflight simulator\b", r"\bcnc generals\b", r"\bminecraft\b",
    ]),
    ("Professores / Estudantes / Autodidatas", [
        r"\bprofessor\b", r"\bstudent\b", r"\bmidterm\b", r"\bcollege\b",
        r"\btextbook\b", r"\btrain their\b", r"\bteach\b", r"\barmchair\b",
    ]),
]


def parse_existing_files() -> dict[str, list[dict]]:
    by_channel: dict[str, list[dict]] = defaultdict(list)
    for p in sorted(COMMENTS_DIR.glob("*.md")):
        lines = p.read_text(encoding="utf-8").splitlines()
        title, canal, fmt, views, url = "", "", "", "", ""
        comments = []
        for line in lines:
            if not title and HEADER_RE.match(line):
                title = HEADER_RE.match(line).group(1).strip()
            elif META_RE.match(line):
                m = META_RE.match(line)
                canal, fmt, views = m.group(1), m.group(2), m.group(3)
            elif URL_RE.match(line):
                url = URL_RE.match(line).group(1)
            elif COMMENT_RE.match(line):
                m = COMMENT_RE.match(line)
                comments.append({
                    "likes": int(m.group(1)),
                    "author": m.group(2).strip(),
                    "text": m.group(3).strip(),
                })
        if canal and url:
            by_channel[canal].append({
                "file": p.name,
                "title": title,
                "canal": canal,
                "fmt": fmt,
                "views": views,
                "url": url,
                "comments": comments,
            })
    return by_channel


def fetch_threads(video: dict) -> dict:
    cmd = [
        "yt-dlp", "-J", "--skip-download", "--no-warnings", "--write-comments",
        "--extractor-args", "youtube:comment_sort=top;max_comments=160,15,100,15",
        video["url"],
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=110)
    if p.returncode != 0 or not p.stdout.strip():
        return {"video": video, "error": p.stderr.strip()[-200:]}
    data = json.loads(p.stdout)
    cs = data.get("comments") or []
    uploader_id = (data.get("uploader_id") or "").lower()
    roots = {}
    replies = defaultdict(list)
    for c in cs:
        parent = c.get("parent") or "root"
        if parent == "root":
            roots[c["id"]] = c
        else:
            # Map nested replies to top root if possible
            top_id = c["id"].split(".")[0]
            replies[top_id].append(c)

    # Filter viewer comments (skip channel's own pinned sponsor comment)
    viewer_roots = [
        c for c in roots.values()
        if (c.get("author") or "").lower() != uploader_id
        and not c.get("author_is_uploader")
    ]
    if not viewer_roots:
        viewer_roots = list(roots.values())

    most_liked = max(viewer_roots, key=lambda c: c.get("like_count") or 0, default=None)
    most_replied = max(
        viewer_roots,
        key=lambda c: (len(replies.get(c["id"], [])), c.get("like_count") or 0),
        default=None,
    )
    return {
        "video": video,
        "most_liked": most_liked,
        "most_replied": most_replied,
        "reply_count": len(replies.get(most_replied["id"], [])) if most_replied else 0,
        "total_fetched": len(cs),
        "all_comments": cs,
    }


def main() -> None:
    by_channel = parse_existing_files()

    # Pick 1 top Long video (prefer videos over shorts, or first available) per channel
    targets = []
    for canal in sorted(by_channel):
        vids = by_channel[canal]
        longs = [v for v in vids if v["fmt"] == "videos"]
        targets.append(longs[0] if longs else vids[0])

    print(f"Auditando threads de respostas em {len(targets)} canais...", flush=True)
    results = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(fetch_threads, v): v["canal"] for v in targets}
        for fut in as_completed(futs):
            canal = futs[fut]
            try:
                results[canal] = fut.result()
                print(f"  ok {canal}", flush=True)
            except Exception as exc:
                results[canal] = {"video": next(v for v in targets if v["canal"] == canal), "error": str(exc)}
                print(f"  erro {canal}: {exc}", file=sys.stderr)

    # Mine age & persona signals across ALL existing files + newly fetched threads
    all_texts = []
    for canal, vids in by_channel.items():
        for v in vids:
            for c in v["comments"]:
                all_texts.append((canal, v["title"], c["likes"], c["author"], c["text"]))
    for canal, res in results.items():
        for c in res.get("all_comments", []):
            all_texts.append((canal, res["video"]["title"], c.get("like_count") or 0, c.get("author", ""), c.get("text", "")))

    # Deduplicate by (canal, author, prefix)
    seen = set()
    unique_texts = []
    for item in all_texts:
        key = (item[0], item[3], item[4][:60])
        if key not in seen:
            seen.add(key)
            unique_texts.append(item)

    age_hits: dict[str, list[tuple]] = defaultdict(list)
    persona_counts: Counter[str] = Counter()
    for canal, title, likes, author, text in unique_texts:
        low = text.lower()
        for bucket, pats in AGE_SIGNALS:
            if any(re.search(pat, low) for pat in pats):
                age_hits[bucket].append((likes, canal, author, text[:220]))
        for p_name, pats in PERSONA_SIGNALS:
            if any(re.search(pat, low) for pat in pats):
                persona_counts[p_name] += 1

    lines = [
        "# Auditoria Completa de Comentários, Menções & Perfil Etário (25 Canais)\n\n",
        f"> Base analisada: **{len(by_channel)} canais**, **{sum(len(v) for v in by_channel.values())} vídeos/Shorts** salvos e **{len(unique_texts)} comentários únicos** (incluindo threads de respostas).\n\n",
        "---\n\n",
        "## 1. Quem É o Público e Qual a Idade (Evidências Reais nos Comentários)\n\n",
        "### Distribuição por Faixa Etária Detectada\n\n",
        "| Faixa Etária | Sinais Detectados | Perfil Dominante | Exemplos Reais |\n",
        "| :--- | ---: | :--- | :--- |\n",
    ]
    for bucket, _ in AGE_SIGNALS:
        hits = sorted(age_hits[bucket], reverse=True)
        ex = " / ".join(f"`{h[1]}` ({h[0]} likes): \"{h[3][:95]}...\"" for h in hits[:2]) if hits else "—"
        desc = {
            "16-24 (Estudantes / Gen Z)": "Universitários de STEM, alunos de ensino médio/graduação e gamers de simulação (KSP, Outer Wilds, Ace Combat)",
            "25-44 (Millennials / Engenheiros & Profissionais Ativos)": "Núcleo principal: engenheiros ativos, devs, técnicos de indústria, analistas e pais jovens",
            "45-70+ (Gen X / Boomers / Veteranos & Aposentados)": "Segunda camada fortíssima: veteranos da NASA/USAF/Marinha, ex-técnicos de 25–35 anos de carreira e aposentados",
        }[bucket]
        lines.append(f"| **{bucket}** | `{len(hits)}` comentários | {desc} | {ex} |\n")

    lines.append("\n### Perfis Profissionais & Interesses Recorrentes\n\n")
    for p_name, cnt in persona_counts.most_common():
        lines.append(f"- **{p_name}:** `{cnt}` menções diretas detectadas.\n")

    lines.append("\n---\n\n## 2. Canal por Canal: Comentário Mais Curtido vs. Mais Respondido/Mencionado\n\n")
    for canal in sorted(results):
        res = results[canal]
        v = res["video"]
        lines.append(f"### `{canal}` — [{v['title']}]({v['url']}) (`{v['views']}` views)\n")
        if res.get("error"):
            lines.append(f"- *Erro ao buscar threads ao vivo:* `{res['error']}`\n")
            if v["comments"]:
                top = max(v["comments"], key=lambda x: x["likes"])
                lines.append(f"- **Mais curtido (cache local):** **[{top['likes']:,} likes] {top['author']}:** {top['text'][:240]}\n\n")
            continue
        ml = res.get("most_liked")
        mr = res.get("most_replied")
        rc = res.get("reply_count", 0)
        if ml:
            txt = (ml.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
            lines.append(f"- **Mais curtido:** **[{(ml.get('like_count') or 0):,} likes] {ml.get('author')}:** {txt[:260]}{'...' if len(txt) > 260 else ''}\n")
        if mr:
            txt2 = (mr.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
            lines.append(f"- **Mais respondido/mencionado (`{rc}` respostas capturadas na thread | {(mr.get('like_count') or 0):,} likes):** **{mr.get('author')}:** {txt2[:260]}{'...' if len(txt2) > 260 else ''}\n")
        lines.append("\n")

    OUT_FILE.write_text("".join(lines), encoding="utf-8")
    print(f"Relatorio salvo em: {OUT_FILE}", flush=True)


if __name__ == "__main__":
    main()

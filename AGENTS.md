---
title: AGENTS — Operação no Antigravity
tags: [agents, antigravity]
---

# Instruções de Workspace (Antigravity)

> **Economia de Tokens:** Comece sempre lendo [[00_INDEX]] e [[HANDOFF]]. Se o canal ainda estiver em setup inicial (`status: "onboarding"` em `channel.json`), leia `.agents/skills/channel-onboarding/SKILL.md`.

1. **Fonte técnica única:** `channel.json`. Nunca misture credenciais ou ativos de outros canais.
2. **Constituição & Organograma:** Regras editoriais em [[CHANNEL_CHARTER]] e papéis em [[AGENCY_ORG]].
3. **Preservação de Skills:** Se a operadora já tiver skills próprias (em `_import/.agents/skills` ou `~/.agents/skills`), **preserve e integre** em vez de apagar.
4. **Validação CLI obrigatória antes de produzir vídeo:**
   ```powershell
   python tools/title.py --title "<Title>"
   python tools/hookscore.py <path>/script.txt
   python tools/slop_check.py <path>/script.txt
   python tools/fact_check.py <path>/script.txt
   python tools/preflight.py <playlist>/<slug>
   python tools/audit_state.py
   ```
5. **Modo de Estúdio (`studio.runner` em `channel.json`):**
   - `"antigravity"` *(padrão deste Blueprint)*: o próprio **Antigravity** executa também o papel de Estúdio HyperFrames (`CLAUDE.md` / skills `hyperframes*` / `media-use`), criando/editando `index.html` e `compositions/*.html`, rodando `check`, `snapshot` e `render` após aprovação no Portão 3.
   - `"claude-code"`: edição HTML/HyperFrames e render MP4 delegados ao Claude Code via `HANDOFF.md`.
6. **Segurança & Saúde:** Credenciais ficam isoladas em `auth/` e `.env` (protegidos por `.gitignore`). Rode `python tools/doctor.py` e `python tools/audit_state.py` antes de envios. Nunca publicar `--privacy public` ou renderizar MP4 final sem aprovação explícita da operadora.

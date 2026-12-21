---
title: Estúdio HyperFrames — Guia Técnico de Vídeo
tags: [studio, hyperframes]
---

# Guia Técnico do Estúdio HyperFrames

> **Leia primeiro:** [[00_INDEX]], [[CHANNEL_CHARTER]] e [[HANDOFF]].
> **Quem executa este guia:**
> - Se `studio.runner == "antigravity"` em `channel.json` *(padrão deste Blueprint)*: o próprio **Antigravity** executa esta etapa após aprovação no Portão 2/3.
> - Se `studio.runner == "claude-code"`: o **Claude Code** executa via `HANDOFF.md`.

## 1. Regras do Canal (`channel.json`)
- **Identidade única:** ler `name`, `handle`, `language`, `playlists`, `theme.colors`, `theme.fonts`, `voice` e `audio.targetLufs` sempre de `channel.json` e `CHANNEL_CHARTER.md`.
- **Idioma dos vídeos:** conforme `channel.json -> language`. Comunicação interna com a operadora em **Português (PT-BR)**.

## 2. Regras Técnicas & Retenção
- **Zero Vinheta:** abertura imediata no **Frame 0** (salvo decisão explícita da operadora na Matriz de Onboarding).
- **Safe Zones:** Shorts `9:16` dentro de `x: 120..888, y: 288..1248` (`channel.json -> rules.safeZoneShorts`); Longos `16:9` com canto inferior direito (`150×150 px`) livre.
- **Áudio:** mixagem final no alvo `audio.targetLufs` (`-14.5 LUFS`) e teto `audio.truePeakCeiling` (`-1.0 dBTP`) via `python tools/master_delivery.py`. Nunca usar sons de `ops/sons-banidos/`.
- **Música de fundo:** usar faixa distinta por episódio com energia audível também em celulares (`highpass=f=600`, medir e enviar amostra antes do render final quando aplicável).
- **Tela Final Padrão (`16:9`, últimos `15–20 s`):** usar o molde em `templates/endscreen-long.html` adaptado aos tokens do `channel.json`.
- **Fechamento Padrão em Shorts (`9:16`, últimos `3–4 s`):** usar o molde em `templates/endcard-short.html` dentro da safe zone.

## 3. Skills de Vídeo Recomendadas
- Núcleo HyperFrames: `hyperframes`, `hyperframes-cli`, `hyperframes-registry`, `media-use`
- Diagramas/animações/3D: `svg-animation`, `gsap-core`, `gsap-timeline`, `gsap-plugins`, `gsap-utils`, `gsap-performance`, e `threejs-cinematic-scenes` (quando instalada para 3D)
- Apoio: `humanizer`, `ten-animation-styles`, `tools/slop_check.py`, `tools/fact_check.py`

## 4. Portão de Validação & Entrega
1. `npx hyperframes check --json` (`0` erros).
2. `npx hyperframes snapshot --review` / `--at ...` para inspecionar quadros antes do render final.
3. Documentar em `REVIEW.md` e aguardar **OK da operadora** antes de gerar o MP4 final (`npm run render` + `python tools/master_delivery.py`).
4. Atualizar `HANDOFF.md`, `ops/CALENDAR.md` e `ops/tasks.json` após concluir o `*_final.mp4`, deixando pronto para `python tools/yt_upload.py`.

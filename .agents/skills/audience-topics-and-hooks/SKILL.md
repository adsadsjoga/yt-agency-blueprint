---
name: audience-topics-and-hooks
description: >-
  Propose episode ideas, correlated topic clusters, Long/Short hooks, scripts,
  titles, and thumbnails calibrated during channel onboarding from real channel
  analytics and competitor outliers.
---

# Audience Topics, Hooks & Script Strategy

> **Nota de Onboarding:** Preencha os clusters, formatos e fórmulas vencedoras deste nicho após rodar `channel-onboarding` (`fetch_competitors.py` + `yt_sync.py`).

## Workflow
1. Escolha um cluster validado pelos dados do canal (`ops/ANALYTICS_LOG.md`) e dos concorrentes (`ops/COMPETITOR_FREQUENCY.md`).
2. Desenhe **Título + Thumbnail como uma unidade** (`title.py >= 90`, `0–4` palavras na capa sem repetir palavras do título).
3. Estruture o roteiro com abertura imediata no Frame 0, Open Loop e entregas claras de valor ao longo do vídeo.
4. Valide antes de produzir voz/vídeo:
   ```powershell
   python tools/title.py --title "<Title>"
   python tools/hookscore.py <path>/script.txt
   python tools/slop_check.py <path>/script.txt
   python tools/fact_check.py <path>/script.txt
   ```

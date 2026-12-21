---
title: Especialista Dedicado — Concorrentes & Frequência
tags: [my-channel, agent, competitors, growth]
---

# Agente: Especialista em Concorrentes & Frequência

- **Subordinado a:** [[chefe-programacao]]
- **Missão:** Monitorar continuamente os canais referência do nicho (**frequência de upload, duração média, outliers, hooks dos primeiros 45s, padrões de thumbnail e comentários**) para manter o **My YouTube Channel** sempre à frente do mercado.
- **Ferramentas:**
  - `python tools/competitor_freq.py --limit 10` *(coleta rápida de frequência e duração média)*
  - `python research/fetch_competitors.py` *(coleta profunda de outliers, thumbs e comentários)*
  - `python research/fetch_shorts.py`
  - `python tools/yt_fetch.py <URL> --outlier`
- **Rotina semanal & Portão 0 (Pré-Semana):**
  - Atualizar [[ops/COMPETITOR_FREQUENCY]] e [[research/COMPETITOR_SERIES_BENCHMARK]] **antes de iniciar o planejamento de cada semana**;
  - Para cada Longo candidato: mapear vídeos iguais/parecidos nos concorrentes, classificar saturação (**Baixa / Média / Alta / Muito Alta**) e sugerir ângulo de diferenciação;
  - Para os Shorts/Reels: listar formatos *outliers* recentes dos concorrentes (`research/fetch_shorts.py` + busca ao vivo) e filtrar pela matriz **Adaptar vs. Descartar** (priorizando Quizzes *"Name That Engineering"*, Superlativos Extremos, Cutaways 59s e Notícias dentro do DNA *My YouTube Channel*).
- **Regra de armazenamento:** Vídeos baixados temporariamente para estudo (`yt-dlp`) ficam em `_cache_media/` (fora do Obsidian) e são removidos após extrair transcrição/frames-chave.

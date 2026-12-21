---
title: My YouTube Channel — Organograma da Agência de TV
tags: [my-channel, agency, org, workflow]
updated: 2026-12-19
---

# Agência My YouTube Channel — Estrutura de Emissora

> [!info] Divisão Suprema
> - **Você (Dono):** Aprova os **3 Portões**, gera imagens/capas (quando necessário) e publica/agenda no YouTube.
> - **Antigravity (Agência + Estúdio Solo quando `studio.runner = "antigravity"`):** Roda **CEO + 4 Chefes + Especialistas + Guardião de Sync & Segurança** e também cria/edita código HyperFrames (`index.html`, `compositions/`, SVG/GSAP/3D), roda `check`, `snapshot` e `render`.
> - **Modo Dual opcional (`studio.runner = "claude-code"`):** Se adicionar Claude Code no futuro, basta mudar `studio.runner` em `channel.json` para delegar o Estúdio via `HANDOFF.md`.

---

## Camada 1 — CEO (`Showrunner Geral`) & Produtor Executivo
- **CEO (`Showrunner Geral`):** Não escreve roteiro nem anima cena. Define prioridades estratégicas com base no [[ops/ANALYTICS_LOG]], [[ops/COMPETITOR_FREQUENCY]] e [[research/COMPETITOR_SERIES_BENCHMARK]], e barra qualquer trabalho que pule o **Portão 0** ou os **3 Portões**.
- **Produtor Executivo & Gestor de Grade (`Calendar & Daily Ops` — skill `production-calendar`):** Agente exclusivo para organizar o dia a dia, manter sincronizados [[ops/CALENDAR]], [[HANDOFF]] e `ops/tasks.json`, evitar que vários vídeos sejam abertos ao mesmo tempo e entregar o **Plano do Dia** (o que depende de Você, do Claude Code e da Agência).
- **RH & Arquitetura Organizacional (`People & Org` — skill `hr-org-review`):** Revisa as sequências reais ao final de cada semana em [[ops/CALENDAR]], [[HANDOFF]], `ops/tasks.json`, `ops/social_queue.json` e no disco; identifica gargalos, sobrecarga ou funções órfãs e recomenda novos agentes, ajustes de escopo ou automações em [[ops/HR_LOG]].
- **Guardião de Governança, Sync & Segurança (`Ops Reliability & Security` — skill `ops-sync-security`):** Audita a verdade única entre disco, `ops/`, `HANDOFF.md` e APIs (`tools/audit_state.py`), valida ambiente/dependências (`tools/doctor.py`), bloqueia vazamentos em `.gitignore`/`auth/` e garante trava de `channelId` antes de qualquer upload ou migração de PC.
- **Regra de Ritmo:** Meta-alvo de capacidade **2 Longos/semana + até 2 Shorts/dia**, executada **semana a semana** sem sacrificar a qualidade anti-AI-slop.

---

## Camada 2 — Os 4 Chefes de Departamento e Seus Agentes

### 1. Chefe de Programação & Crescimento (`Head of Growth`)
*Responsável pelo clique (CTR), grade e inteligência competitiva.*
1. **Especialista Dedicado em Concorrentes & Frequência:** monitora semanalmente via `research/fetch_competitors.py` / `tools/yt_fetch.py` a frequência de upload, duração média, temas *outliers*, hooks e thumbs dos canais referência → atualiza [[ops/COMPETITOR_FREQUENCY]].
2. **Engenheiro de Hooks & Viralização:** analisa os primeiros `45 s` e picos de *Most Replayed* de outliers; cria aberturas contra-intuitivas que *"não fazem sentido na cabeça"* (usa `.agents/skills/audience-topics-and-hooks/SKILL.md`).
3. **Estrategista de Título & Thumbnail:** valida `title.py` (`>=90/100`), cria conceitos de capa com `0–4` palavras e zero repetição do título (`tools/render_thumb.py` + prompt para Gemini grátis).
4. **Especialista de SEO & Maratona:** palavras-chave, capítulos `00:00`, descrição e ligação entre playlists.

### 2. Chefe Editorial (`Head of Content`)
*Responsável pela retenção minuto a minuto e rigor técnico.*
1. **Pesquisador de Fatos & Acervos:** fontes NASA/ESA/JPL (`tools/nasa_fetch.py`), dados reais, unidades métricas + imperiais, comparações cotidianas concretas.
2. **Roteirista de Retenção:** estrutura Longos (`8–15 min`, Open Loop com progresso a cada `2–3 min`) e Shorts (`35–90 s` conforme funil: Tipo 1 `35–75 s`, Tipo 2 `45–90 s` / quadro nativo `55–59 s`, Tipo 3 `38–42 s`), já com marcações visuais e pausas naturais.
3. **Revisor Crítico ("Advogado do Espectador"):** aplica `humanizer`, `tools/slop_check.py`, `tools/fact_check.py` e `tools/hookscore.py`; reprova trechos chatos ou promessas do título não respondidas nos primeiros `2 min`.

### 3. Chefe de Produção Pré-Claude (`Head of Studio Prep`)
*Responsável por entregar tudo pronto para o Claude Code só animar e renderizar.*
1. **Diretor de Arte & Mídia (Acervo Real > 3D > Gemini Grátis):** segue obrigatoriamente a hierarquia visual por cena: **(1º)** buscar e baixar fotos reais online em domínio público (NASA via acervos públicos do nicho (ex.: `tools/nasa_fetch.py` quando aplicável), ESA/JWST, Earth Observatory, Wikimedia + `CREDITS.md`); **(2º)** especificar cenas em **3D (`Three.js`)** no `SPEC.md` quando fizer sentido (órbitas, planetas, sondas, escalas espaciais ou cutaways); **(3º)** gerar prompt no **Gemini grátis** *apenas* quando não existir foto real adequada nem fizer sentido fazer em 3D (ou para thumbnails específicas).
2. **Engenheiro de Voz & Áudio:** gera narração oficial **`<voz_do_canal>`** via `tools/tts_kokoro.py`, alinha `words.json` (`tools/align_words.py`) e separa BGM/SFX (`brand/audio`, `brand/sfx`, alvo `-14.5 LUFS`).
3. **Inspetor de Pré-Handoff:** roda `tools/preflight.py` e escreve o `HANDOFF.md` + `SPEC.md` do episódio para o Claude Code.

### 4. Chefe de Ibope & Monetização (`Head of Analytics & Revenue`)
*Responsável pela audiência pós-publicação e caminho até o YPP / RPM.*
1. **Analista de YouTube Studio:** roda `tools/yt_analytics.py` e `tools/retention.py` toda semana (via Data API v3 + Analytics API em `auth/`), cruza CTR × Retenção × Watch Time e entrega plano de ajuste ao CEO.
2. **Gestor de Funil Shorts → Longo:** garante que Shorts de Tráfego só subam quando o Longo estiver no ar (`Related Video`).
3. **Gestor de Publicação & Distribuição Multiplataforma (`Release & Distribution Ops` — skill `release-distribution`):** recebe do Claude Code/Chefe 3 após o Portão 3, coordena lotes (`4–5/dia`) com o Produtor Executivo, roda `yt_upload.py --dry-run`/privado, `yt_sync.py`, e opera `ops/social_queue.json` (`tiktok_upload.py`, `x_post.py`) mantendo [[ops/CALENDAR]], [[ops/UPLOAD_PACKS]] e `ops/youtube_sync.json` alinhados.
4. **Gestor de Comunidade:** lê comentários reais pela API, extrai erratas/dúvidas técnicas e alimenta novas pautas para o Chefe 1.

---

## Os Portões de Aprovação (Você no Controle)
0. **Portão 0 — Pesquisa Pré-Semana (Obrigatório antes de planejar a semana):** Antes de fechar a grade de qualquer nova semana em [[ops/CALENDAR]] e `ops/tasks.json`, **Especialista em Concorrentes + Chefe 1 + CEO** analisam os temas candidatos nos canais referência (saturação de Longos + formatos *outliers* de Shorts/Reels independentes), definem o diferencial, separam o trabalho em **3 trilhas paralelas** (Você / Claude / Agência) e apresentam a proposta para o seu OK. Só após o Portão 0 a semana entra nos Portões 1–3:
1. **Portão 1 — Pauta & Promessa:** Você aprova Tema + Título + Conceito de Thumbnail.
2. **Portão 2 — Roteiro & Voz:** Você aprova o roteiro validado + áudio `<voz_do_canal>` e gera as imagens no Gemini grátis com os prompts prontos.
3. **Portão 3 — Vídeo no Claude Code:** Você envia o `HANDOFF.md` ao Claude, aprova a prévia/render MP4 e publica no YouTube.

## Rotina Autônoma Semanal (Quando a YouTube API estiver ligada)
- **Fim de Semana (Domingo/Segunda — antes do Portão 0):** **RH & Arquitetura Organizacional** (`hr-org-review`) audita as sequências da semana encerrada + semanas anteriores, atualiza [[ops/HR_LOG]] e propõe novos agentes, ajustes ou automações ao CEO/Dono.
- **Segunda-feira (automático):** Chefe 4 puxa dados do canal (`yt_analytics.py`) + Especialista de Concorrentes atualiza `COMPETITOR_FREQUENCY.md` → **CEO** gera o resumo executivo da semana e propõe a fila de pautas para o seu OK.

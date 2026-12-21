---
title: Channel HQ — Sala de Comando
tags: [youtube-agency, index, obsidian]
---

# Sala de Comando — Leia Primeiro

> [!info] Economia de Tokens & Onboarding
> Se este canal ainda está em **Onboarding**, comece executando `.agents/skills/channel-onboarding/SKILL.md` (Portão -1).
> Em operação normal, leia apenas este índice e os arquivos ligados ao seu papel.

## 1. Documentos Centrais
- [[START_HERE]] — Guia de instalação no Windows + passo a passo inicial.
- [[PROMPT_ONBOARDING]] — Prompt Mestre de Ativação para colar no Antigravity após clonar o repositório.
- [[CHANNEL_CHARTER]] — Constituição do canal (público, playlists, voz, paleta, duração e regras de retenção).
- [[AGENCY_ORG]] — Organograma completo: Dono → CEO → 4 Chefes → Especialistas + Guardião de Sync & Segurança.
- [[AGENTS]] — Regras operacionais do Antigravity (suporta `studio.runner = "antigravity"` ou `"claude-code"`).
- [[CLAUDE]] — Regras do Estúdio HyperFrames (usado pelo Antigravity no modo solo ou pelo Claude Code).
- [[HANDOFF]] — Fila ativa de produção/renderização de vídeos.
- `channel.json` — Tokens técnicos lidos pelos scripts Python (`tools/`).

## 2. Diretoria & Agentes (`agents/`)
- [[agents/ceo]] — CEO (`Showrunner Geral`)
- [[agents/rh-organizacional]] — RH & Arquitetura Organizacional (`People & Org`)
- [[agents/guardiao-sync-seguranca]] — Guardião de Governança, Sync & Segurança (`Ops Reliability & Security`)
- [[agents/chefe-programacao]] — Chefe 1 (`Head of Growth`)
- [[agents/especialista-concorrentes]] — Especialista em Concorrentes & Frequência
- [[agents/chefe-editorial]] — Chefe 2 (`Head of Content`)
- [[agents/chefe-producao]] — Chefe 3 (`Head of Studio Prep`)
- [[agents/chefe-ibope]] — Chefe 4 (`Head of Analytics & Revenue`)
- [[agents/gestor-publicacao]] — Gestor de Publicação & Distribuição Multiplataforma

## 3. Operação & Inteligência (`ops/` e `research/`)
- [[ops/CALENDAR]] — Grade semanal e fila de lançamentos.
- [[ops/UPLOAD_PACKS]] — Catálogo legível de títulos, descrições e tags.
- [[ops/COMPETITOR_FREQUENCY]] — Frequência, duração e padrões dos concorrentes do nicho.
- [[ops/ANALYTICS_LOG]] — Histórico semanal da API do YouTube (`tools/yt_analytics.py`).
- [[ops/HR_LOG]] — Auditorias semanais do RH.
- `ops/tasks.json` & `ops/social_queue.json` — Filas estruturadas.
- `research/competitors.json` & `research/fact_rules.json` — Alvos de pesquisa e checagem do nicho.

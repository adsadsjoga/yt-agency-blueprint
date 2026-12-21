---
title: Channel Charter
tags: [charter, brand, rules]
---

# Constituição do Canal *(Preenchido no Portão -1 / Onboarding)*

> **Status:** Aguardando diagnóstico inicial (`channel-onboarding`).

## 1. Missão & Idioma
- **Objetivo:** Operar focado em **retenção, CTR e watch time** rumo às metas do YPP.
- **Idioma dos vídeos:** **Inglês (`en`)** *(ajustar em `channel.json` se necessário)*.
- **Comunicação interna:** Português (PT-BR).

## 2. Grade & Playlists (`channel.json`)
- Definir séries/playlists validadas após análise dos vídeos atuais e concorrentes.

## 3. Regras de Ouro de Retenção & Estilo
- **Preservar o que já funciona no canal** (definido na Matriz Manter / Adaptar / Substituir).
- **Zero vinheta longa** atrasando o hook inicial.
- **Consistência visual, ritmo e validação:** validar títulos (`tools/title.py`), hooks (`tools/hookscore.py`), texto (`tools/slop_check.py`) e fatos (`tools/fact_check.py`) antes da renderização.

## 4. Identidade Visual & Áudio
- **Fonte técnica única:** `channel.json` (`voice`, `audio.targetLufs`, `theme.colors`, `theme.fonts`).

## 5. Segurança & Drive
- Nunca salvar vídeos ou credenciais em contas Google Drive de outros canais.
- Downloads temporários (`yt-dlp`) ficam em `_cache_media/` (ignorado no `.gitignore`) e devem ser limpos após extração.

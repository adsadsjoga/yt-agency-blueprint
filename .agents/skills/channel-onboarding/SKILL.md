---
name: channel-onboarding
description: Onboarding e diagnóstico de canal existente (Portão -1). Use sempre que a operadora baixar o blueprint pela primeira vez, entregar uma pasta antiga (com vídeos, scripts, CSVs ou skills próprias) ou pedir para você analisar o canal dela, reorganizar pastas/agentes, ensinar como o sistema funciona e traçar o plano de ataque para monetizar no YouTube.
---

# Channel Onboarding — Diagnóstico & Ativação (Portão -1)

Você está assumindo um **canal que já existe** e uma operadora trabalhando em **Windows + Antigravity + HyperFrames** (`studio.runner: "antigravity"`).
Seu objetivo NÃO é apagar o passado dela para impor regras genéricas: é **diagnosticar o que já funciona**, **preservar as skills e acertos dela**, **corrigir os gargalos reais** e **ensiná-la a operar a emissora rumo à monetização (YPP)**.

---

## Ordem Obrigatória de Execução

### Fase 1 — Saúde do PC, Mapeamento de Pastas & Inventário (Sem Estourar Contexto)
1. Rode `python tools/doctor.py` para checar Python, `ffmpeg`, `yt-dlp`, `node`, Chrome/Edge, Kokoro e skills instaladas.
2. **Pergunte à operadora antes de sair supondo:** se ainda não estiver tudo mapeado, peça que ela liste **todas as pastas e documentos principais do projeto atual** (roteiros/textos, pasta de imagens, pasta de vídeos/renders, templates/formas de edição, scripts de publicação, skills próprias e eventual dashboard que ela já use).
3. Para cada pasta informada (ou em `_import/`), rode **primeiro** o scanner leve:
   ```powershell
   python tools/inspect_legacy.py --path <caminho_da_pasta_antiga>
   ```
4. **Regra de Preservação de Skills ("a pessoa também tem skills"):**
   - Leia apenas o cabeçalho/`SKILL.md` das skills descobertas na pasta antiga (ou em `~/.agents/skills/`).
   - **Nunca sobrescreva nem apague skills úteis da operadora.** Classifique cada skill dela em: **Manter como está**, **Integrar no fluxo dos Chefes/Estúdio**, ou **Substituir só se redundante**.
   - Se a pasta antiga contiver credenciais (`client_secret.json`, `token.json`, `.env`), confirme se pertencem ao canal certo antes de movê-las para `auth/`.

### Fase 2 — Coleta de Dados Reais (Cascata: Arquivos Dela → YouTube API → Pedido Pontual)
1. **Primeiro nos arquivos dela:** abra CSVs detectados pelo `inspect_legacy.py` (especialmente exports do YouTube Studio), logs, roteiros, `SPEC`s, thumbnails e históricos de produção para ver **como cada vídeo foi feito** e quais métricas já estão salvas localmente.
2. **Depois no YouTube (API / `yt-dlp`):** se `auth/token.json` estiver conectado (ou após rodar `python tools/yt_upload.py --auth`), execute:
   ```powershell
   python tools/yt_sync.py --with-retention
   python tools/yt_analytics.py
   ```
   Se algum vídeo público precisar de transcrição/heatmap/detalhe extra e não houver API ou faltar histórico:
   ```powershell
   python tools/yt_fetch.py <URL_DO_VIDEO> --outlier --out _cache_media
   ```
3. **Só se faltar CTR / Impressões:** a API do YouTube não expõe CTR/Impressões. Se esses números não existirem nos arquivos dela, peça **apenas** esse export rápido do YouTube Studio (*Analytics → Modo Avançado → Exportar CSV*).

### Fase 3 — Diagnóstico do Canal & Matriz "Manter / Adaptar / Substituir"
Analise os dados cruzados (Top Outliers vs. Flops, curva de retenção 30s/meio/fim, comentários reais, CTR, frequência e tempo de produção) e apresente:
1. **Raio-X do Público & Acertos:** quem realmente assiste ao canal (pelos comentários e vídeos que mais trouxeram inscritos/watch time), quais temas puxam clique e quais derrubam retenção.
2. **Anatomia Completa do Workflow Atual (do Roteiro à Publicação):**
   - **Como escreve o vídeo:** estrutura de roteiro, tom, tamanho, uso de hooks, prompts/skills de texto.
   - **Como edita o vídeo:** ferramentas (`HyperFrames`, `CapCut`, `Premiere`, `DaVinci`, `FFmpeg`, `GSAP`, `Three.js`), uso de imagens/vídeos, ritmo visual e templates.
   - **Como publica:** fluxo de título/descrição/tags, thumbnails, agendamento e plataformas.
   - **Dashboard existente:** verificar se ela já tem algum dashboard/painel (`dashboardsFound` no `inspect_legacy.py`) para **juntar/unificar** com o `tools/dashboard.py` (`tools/abrir_dashboard.bat`).
3. **Matriz de Decisão (para aprovação dela):**
   - **MANTER:** o que já gera clique/retenção ou dá velocidade (ex.: voz atual, estilo de capa vencedor, séries que o público pede, skills dela).
   - **ADAPTAR:** trazer roteiros, metadados (`publish.json` / `UPLOAD_PACKS.md`), checks (`title.py`, `hookscore.py`, `slop_check.py`), dashboard e organização (`CALENDAR.md`, `tasks.json`).
   - **SUBSTITUIR:** apenas os vazamentos comprovados (ex.: abertura lenta matando os 30s, título repetindo texto da capa, ausência de Open Loop, falta de constância).

### Fase 4 — Criar/Consolidar o Novo Projeto & Concorrentes (Após OK da Operadora)
1. Preencha `channel.json` (nome, handle, idioma `en`, nicho, `playlists`, `voice`, `audio`, `theme`, `youtube.channelId`, `"studio": {"runner": "antigravity"}`) e `CHANNEL_CHARTER.md`.
2. **Criar a base do novo projeto a partir do anterior:** puxe/organize informações, roteiros, **imagens**, **vídeos**, templates de edição e episódios ativos para a estrutura do canal (`episodes/`, `brand/`, `ops/`), integrando as **skills preservadas dela** em `.agents/skills/` e unificando qualquer dashboard dela no `tools/dashboard.py`.
3. Levante **8–12 canais concorrentes** do nicho real dela em `research/competitors.json` e rode:
   ```powershell
   python research/fetch_competitors.py --limit 15 --top-videos 2 --comments 25
   python research/fetch_shorts.py --limit 10 --top-shorts 2 --comments 15
   ```
4. Calibre `research/fact_rules.json`, `tools/kill-list.txt` e `.agents/skills/audience-topics-and-hooks/SKILL.md` com os clusters, fórmulas de título e regras de precisão desse nicho.
5. Rode `python tools/audit_state.py` para garantir casa limpa.

### Fase 5 — Ensinar a Operadora & Plano de Ataque para Monetização (YPP)
Entregue em linguagem clara (PT-BR, sem excesso de jargão técnico):
1. **Manual Rápido ("Como Você e Eu Trabalhamos Juntos"):**
   - Quem é cada agente (CEO, Produtor Executivo, 4 Chefes, Guardião de Sync & Segurança, Estúdio HyperFrames dentro do próprio Antigravity).
   - Como ela pede coisas no dia a dia (*"O que fazer hoje?"*, *"Planejar Semana X"*, *"Rodar Portão 1/2/3"*), e como abrir o Dashboard (`tools/abrir_dashboard.bat`).
2. **Plano de Ataque ao YPP (`500`/`1.000` inscritos + `3.000`/`4.000` h ou `3M`/`10M` Shorts):**
   - Os **3–5 pontos de ataque prioritários** (ex.: corrigir gancho dos primeiros 15s, meta de duração `8–12 min` para mid-rolls, cadência realista para ela, funil Shorts → Longo via `Related Video`).
   - Proposta dos **primeiros 2 Longos + primeiros Shorts** já validados nos dados dela e dos concorrentes.

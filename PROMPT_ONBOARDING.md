# Prompt Mestre de Ativação — Copiar e Colar no Antigravity

Copie o bloco abaixo e envie no primeiro chat do Antigravity depois de rodar o `START_HERE.md`:

```text
Oi! Acabei de baixar este Blueprint do GitHub e quero ativar nossa emissora para o meu canal do YouTube que já existe (em inglês, rodando aqui no Windows só com Antigravity + HyperFrames).

Siga obrigatoriamente a skill `.agents/skills/channel-onboarding/SKILL.md` (Portão -1) e os arquivos `00_INDEX.md`, `AGENTS.md` e `AGENCY_ORG.md`:

1. **Checagem & Inventário:** Rode `python tools/doctor.py` e `python tools/inspect_legacy.py` na minha pasta antiga em `_import/` (ou me pergunte o caminho se ainda não estiver lá).
2. **Preservar Minhas Skills & Workflow:** Mapeie as skills que eu já tenho (tanto na minha pasta antiga quanto em `~/.agents/skills/`) e o jeito que eu fazia cada vídeo. Não apague o que já funciona — me mostre o que vale MANTER, ADAPTAR ou SUBSTITUIR.
3. **Coletar Dados Reais do Canal (em ordem):**
   - Primeiro procure nos meus arquivos (CSVs do YouTube Studio, roteiros, thumbnails, notas) tudo o que eu já tenho sobre views, CTR, retenção e produção.
   - Depois puxe os dados completos do meu canal no YouTube via `python tools/yt_sync.py --with-retention` e `python tools/yt_analytics.py` (e `yt_fetch.py` se precisar).
   - Só me peça export CSV do YouTube Studio se CTR/Impressões não estiverem em nenhum arquivo meu.
4. **Diagnóstico & Plano de Ataque:** Me entregue em português claro:
   - Quem é o público real do meu canal e quais são os 3–5 pontos de ataque imediatos para bater nossa meta de monetização (YPP).
   - O diagnóstico de onde estamos perdendo clique (CTR) ou retenção e quais concorrentes devemos estudar em `research/competitors.json`.
   - Um guia prático e simples me ensinando como conversar com você e seus agentes no dia a dia para produzirmos mais vídeos com mais assertividade.
5. **Aprovação antes de reconfigurar:** Só reorganize `channel.json`, `CHANNEL_CHARTER.md`, `research/` e as pastas finais depois que eu validar suas recomendações.
```

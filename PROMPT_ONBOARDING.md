# Prompt Mestre de Ativação — Copiar e Colar no Antigravity

Copie o bloco abaixo e envie no primeiro chat do Antigravity depois de concluir o check do `START_HERE.md`:

```text
Oi! Acabei de baixar este Blueprint do GitHub e quero criar o meu novo projeto de canal do YouTube com base no projeto que eu já faço hoje (em inglês, rodando aqui no Windows só com Antigravity + HyperFrames).

Siga obrigatoriamente a skill `.agents/skills/channel-onboarding/SKILL.md` (Portão -1) e os arquivos `00_INDEX.md`, `AGENTS.md` e `AGENCY_ORG.md`:

1. **Perguntar Todas as Pastas & Documentos Principais:**
   - Antes de tudo, me pergunte quais são **todas as pastas e documentos principais** do projeto que estou fazendo hoje (onde ficam roteiros, imagens, vídeos/renders, templates ou formas de edição, regras de publicação, skills próprias e se eu já tenho algum dashboard).
   - Se eu já tiver colocado tudo em `_import/` ou te passar os caminhos, rode `python tools/doctor.py` e `python tools/inspect_legacy.py --path <caminho>` em cada pasta.

2. **Puxar Tudo e Entender Meu Jeito de Trabalhar (do Roteiro à Publicação):**
   - Mapeie **como eu escrevo** os roteiros e títulos, **como eu edito** os vídeos (ferramentas, imagens, vídeos, estilos visuais, ritmo) e **como eu publico**.
   - Verifique **todas as skills que eu já tenho** (nas pastas antigas e em `~/.agents/skills/`). Não apague o que já funciona — me mostre o que vale MANTER, ADAPTAR ou SUBSTITUIR.
   - Verifique se eu já tenho algum **dashboard/painel** e me proponha como **juntar tudo** dentro do dashboard deste projeto (`tools/dashboard.py` + `tools/abrir_dashboard.bat`).

3. **Coletar Dados Reais do Canal (em ordem):**
   - Primeiro procure nos meus arquivos (CSVs do YouTube Studio, roteiros, thumbnails, notas) tudo o que eu já tenho sobre views, CTR, retenção e produção.
   - Depois puxe os dados completos do meu canal no YouTube via `python tools/yt_sync.py --with-retention` e `python tools/yt_analytics.py` (e `yt_fetch.py` se precisar).
   - Só me peça export CSV do YouTube Studio se CTR/Impressões não estiverem em nenhum arquivo meu.

4. **Diagnóstico & Plano de Ataque:** Me entregue em português claro:
   - Quem é o público real do meu canal e quais são os 3–5 pontos de ataque imediatos para bater nossa meta de monetização (YPP).
   - O diagnóstico de onde estamos perdendo clique (CTR) ou retenção e quais concorrentes devemos estudar em `research/competitors.json`.
   - Um guia prático me ensinando como conversar com você e seus agentes no dia a dia para produzirmos mais vídeos com mais assertividade.

5. **Criar o Novo Projeto com Base no Anterior (Após Meu OK):**
   - Só depois que eu confirmar suas recomendações, puxe todas as informações, imagens, vídeos, estilos de edição, skills preservadas e dashboard para estruturar este novo projeto (`channel.json`, `CHANNEL_CHARTER.md`, `episodes/`, `brand/`, `research/` e `tools/dashboard.py`).
```

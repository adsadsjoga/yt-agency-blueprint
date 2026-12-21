# Estilo: Short — Reconstructed Comment Card (`9:16`)

- **Formatos-alvo:** `resposta-comentario`
- **Componente base:** [templates/components/comment-card.html](../templates/components/comment-card.html)
- **Referências-chave:** *Unyx* (`Responding to your Comments part 16` — numeração de série), *Greg Hogg* (reconstrução gráfica do comentário sem sticker nativo), `@framelab_aistudio` (citação/negação no topo).

> **Decisão Arquitetural:** Grandes canais de educação/tech não dependem do sticker nativo do YouTube/IG porque ele reduz legibilidade e força presença em câmera. No `@SpaceEngineering`, **reconstruímos o card do comentário em HTML/SVG** no terço superior, mantendo controle total de tipografia, contraste e identidade *faceless*.

## 1. Estrutura Temporal (`25–45 s`)
- **`0:00–0:02` Frame 0:** Card do comentário reconstruído já visível no terço superior (`y: 288–500`), com tag discreta de série (`REPLY · PART 01`) e a pergunta/objeção real legível em `2 s`.
- **`0:02–0:35` Resposta Visual embaixo (`y: 520–1020`):** O card permanece fixo no topo (ou reduz suavemente após `4 s`), enquanto embaixo rodam provas visuais, citações de Sêneca/Epiteto e diagramas a cada `2–3 s`.
- **Fechamento:** Ponte explícita para o vídeo longo onde o tema é aprofundado (*Related Video* no YT).

## 2. Regras de Roteiro & Voz
- Ler/resumir a pergunta real nos primeiros `3 s` sem *"Fulano perguntou nos comentários..."* — ir direto à tensão da pergunta.
- Numerar como série (`Part 1`, `Part 2`...) para treinar o público a comentar esperando o próximo episódio.

## 3. Direção Visual & HyperFrames
- Card em `#E8EEF5 (var(--paper-tech))` (sobre fundo `#07090D (var(--bg))` ou `#0F172A (var(--surface))`) com sombra dura, avatar genérico/monograma, `@handle` real ou anonimizado, e palavra-chave destacada em `#F97316 / #38BDF8`.
- Legenda falada abaixo (`y: 1040–1248`).

## 4. Áudio (`BGM` + `SFX`)
- `SFX` sutil de notificação/pop na entrada do card no frame `0` + trilha mínima sob a resposta.

## 5. CTA & Proibições
- **Comenta sua dúvida + Subscribe / Related Video** (aponta para o Long).
- Proibido usar print pixelado/borrado de celular — sempre renderizar pelo componente vetorial/HTML.

# Estilo: Long — Continuous Object / L2 (`16:9`)

- **Formatos-alvo:** `L2` (Continuous Object / Visual Metaphor)
- **Referências-chave:** *Kurzgesagt* (`AI Just Crossed the Terrifying Line`), *Johnny Harris* (`How One River Built Egypt`), *Nick Kasmik* (`Someone your age died today`).

## 1. Estrutura Temporal
1. **`0:00–0:12` Apresentação do Objeto-Âncora:** O objeto visual central (ex.: grade de 4.000 semanas, clepsidra/relógio vazando, linha do tempo, mapa de Roma) entra já nos primeiros `10 s` estabelecendo a escala do problema.
2. **Atos (`0:45–85%`):** O vídeo inteiro navega **dentro do mesmo objeto** (zoom in, pan lateral, camadas ligando/desligando). Cada capítulo revela uma nova camada ou zoom do objeto, nunca trocando para cenas desconexas.
3. **Fechamento:** Zoom-out final revelando o objeto completo transformado (sensação de sistema fechado).

## 2. Regras de Roteiro & Voz
- Cada capítulo precisa referenciar explicitamente o estado atual do objeto (*"Olhe para o último terço da grade..."*).
- Quantificar com **ícones repetidos** (`1 ícone = N dias/horas`) em vez de gráficos corporativos padrão — mais legível em mobile e fácil em SVG.

## 3. Direção Visual & HyperFrames
- **Execução enxuta (sem gargalo de animação artesanal):** usar **SVG vetorial (`spotkit` + `DrawSVG` + `MorphSVG`)** e câmera virtual em CSS/GSAP (`scale` + `translate`) sobre um único `<svg>` ou canvas mestre.
- Paleta restrita: `#0F172A (var(--surface))` / `#07090D (var(--bg))` no fundo, `#E8EEF5 (var(--paper-tech))` nos traços, `#F97316 / #38BDF8` apenas para marcar o ponto ativo/alerta.

## 4. Áudio (`BGM` + `SFX`)
- Tema musical recorrente associado ao objeto; retorna em variação cada vez que a câmera faz zoom-out/transição de ato.
- `SFX` de construção/camada (`tick`, `gear`, `slide`) sincronizado às transformações do objeto.

## 5. Proibições
- Não abandonar o objeto-âncora no meio do vídeo para virar slideshow genérico de B-roll.
- Não criar ilustrações frame-a-frame pesadas que quebrem a cadência semanal.

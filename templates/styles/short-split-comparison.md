# Estilo: Short — Split-Comparison & Tier List (`9:16`)

- **Formatos-alvo:** `tier-list`, `antes-depois`, `pessimo-bom-excelente`
- **Template / Componente:** [templates/components/tier-grid.html](../templates/components/tier-grid.html)
- **Referências-chave:** `Conner Ardman` (`4,1M`, grade `S→F` fixa), `ThePrimeagen` (`10s` gráfico único), `Coding Jesus` (recorte de nicho no título), `@tanishq_design` (chip `"1/10"` no frame 0), `@ryyzeacdemy` (`SLOP / DECENT / AMAZING`), `@design.techie` (`Before 👎`), `@allanpeters` (split 3 faixas).

## 1. Estrutura Temporal (`10–45 s`)
- **Variante `tier-list` (`25–45 s` ou `10 s` loop):**
  - Frame 0: Grade `S / A / B / C / F` já visível à esquerda + primeiro item polêmico entrando nos primeiros `2–3 s` (começar com um hábito popular caindo no `Tier F` gera comentários imediatos).
  - Ritmo: `~2–4 s` por item deslizando até sua linha e permanecendo visível (progresso acumulado).
  - Especificar recorte no título (*"Stoic Habits Tier List for Night Owls"*).
- **Variante `pessimo-bom-excelente` (`20–35 s`):**
  - 3 rótulos horizontais no topo (`WORSE / BETTER / STOIC` ou `ANXIOUS / COMMON / STOIC`) já visíveis no frame 0 + chip de série (`1/10`) no canto superior esquerdo.
- **Variante `antes-depois` (`15–30 s`):**
  - Carimbo visual (`BEFORE ✕` em `#F97316 / #38BDF8` / vermelho vs. `AFTER ✓`) acima de cards emoldurados com bastante respiro (nunca esticados).

## 2. Regras de Roteiro & Voz
- Justificativa de **1 frase curta** por item (`~155 wpm`).
- Evitar neutralidade morna: tomar posição clara no ranking para gerar concordância/discordância nos comentários.

## 3. Direção Visual & HyperFrames
- Todo o grid e rótulos dentro de `x: 120..888, y: 288..1248`.
- Cores dos tiers alinhadas ao tema escuro (`#07090D (var(--bg))`) com `#F97316 / #38BDF8` para `S-Tier` e `#E8EEF5 (var(--paper-tech))` para texto.

## 4. Áudio (`BGM` + `SFX`)
- `SFX` de `snap` / carimbo a cada encaixe na grade ou troca de nível; trilha rítmica discreta.

## 5. CTA & Proibições
- `tier-list`: **Comenta seu rank + Like**.
- `pessimo-bom-excelente`: **Like no seu nível + Follow**.
- `antes-depois`: **Subscribe/Follow + Related Video / Pergunta**.
- Proibido usar talking head (adaptar 100% *faceless* com ícones, gravuras e cards).

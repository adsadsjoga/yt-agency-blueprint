# Estilo: Long — Pseudo-3D Dark Documentary (`16:9`)

- **Formatos-alvo:** Documentários investigativos, biografias sombrias (ex.: *Sêneca sob Nero*, *As Sombras de Roma*), `3d-true-crime` / `3d-brand-explainer` adaptados.
- **Referências-chave:** *LEMMiNO* (`Jack the Ripper`, `Kennedy`), *fern* (`iPhone Battery`, `Worst Sponsor`), *MagnatesMedia* (`Most Wanted Woman`).

## 1. Estrutura Temporal
1. **`0:00–0:15` Cold Open:** Fundo `#07090D (var(--bg))` quase preto, objeto físico ou documento em perspectiva 3D girando/flutuando lentamente; narração em tom confidencial/grave sem música nos primeiros `3–5 s`.
2. **Corpo (`4–6 s` por plano contínuo):** Em vez de cortes rápidos, a **câmera virtual em movimento lento e contínuo** (`dolly` / `pan` suave) substitui o corte, passeando entre documentos, mapas e bustos inclinados no espaço.
3. **Destaque de Evidência:** Usar **máscara de luz radial** iluminando apenas o trecho relevante do documento (estilo *fern*), em vez de retângulo sólido de marca-texto.

## 2. Regras de Roteiro & Voz
- Ritmo levemente mais pausado (`~135–145 wpm`), com silêncios curtos (`0,4–0,6 s`) usados como pontuação dramática antes de revelações.
- Estrutura narrativa estilo *MagnatesMedia*: abrir no clímax fora de ordem → retornar à linha cronológica.

## 3. Direção Visual & HyperFrames (Versão Leve — Sem Gargalo de Blender)
- Implementar via **CSS 3D (`perspective`, `transform-style: preserve-3d`, `translateZ`)** + camadas de parallax + gradiente radial animado em GSAP.
- Texto técnico/citação posicionado **dentro do plano 3D** (inclinado junto à mesa/documento), não chapado por cima da tela.
- Paleta restrita: `#07090D (var(--bg))` + `#E8EEF5 (var(--paper-tech))` + `#F97316 / #38BDF8` como luz pontual/rim light.

## 4. Áudio (`BGM` + `SFX`)
- Drone grave / ambiência de sala + reverb sutil; stinger grave nas revelações de ato.
- Zero SFX cartunesco ou pop agudo.

## 5. Proibições
- Nunca usar render 3D pesado que atrase a entrega semanal; manter tudo em camadas 2.5D/CSS 3D leves.
- Nunca iluminar a cena inteira igualmente — preservar contraste claro-escuro.

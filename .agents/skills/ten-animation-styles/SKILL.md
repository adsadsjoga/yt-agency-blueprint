---
name: ten-animation-styles
description: Use when creating 9:16 (1080x1920) code-drawn animated Shorts/Reels or visual parables in any of the 10 deterministic styles: Soft 3D, Flat Cartoon, Line Art, Halftone, 16-bit Pixel Art, Ink Silhouette, Vintage Comic, 8-bit Sprite, Paper Cutout, or 90s Low Poly.
---

# 10 Animation Styles — Deterministic Code-Drawn Video Skill

Use this skill to produce `1080×1920` (9:16) code-drawn animated videos (10s explainers or `24–38s` documentary Shorts/Reels) in HyperFrames or pure HTML/Canvas/SVG + GSAP.

## Core Architecture & Deterministic Rules

Every frame is a pure function of timeline time `t` (seconds), e.g. `prog(t, 4.6, 6.0)` interpolating `0 -> 1`.

### Mandatory Rules (All Styles)
**Do:**
- **Frame 0 Hook:** Show both hook text and character on frame 0.
- **Safe Zone:** Keep all key text between `320 px` and `1248 px` height and away from the right edge (social app UI buttons).
- **Copy Pacing:** Max ~5 words per line; keep the final line on screen for at least `2 s`.
- **Anticipation:** Telegraph actions (e.g., crouch before jumping).
- **One-Sentence Story:** Summarize the whole visual arc in 1 sentence; structure into **3 beats**: Situation (`0–30%`), Turn (`30–70%`), Result (`70–100%`).
- **Still-Frame QA First:** Inspect 6 key timestamps (e.g. `0, 2.2, 3.8, 6.2, 7.4, 9.8` for 10s) and fix overlaps before rendering MP4; then inspect a 4 fps motion strip (`0.25 s` steps) to catch abrupt sky/background jumps or clipping.

**Don't:**
- **Never draw behind text** (characters/props must not pass behind captions).
- **Never use `Math.random()` or `Date.now()`** — use seeded PRNG so every render is identical.
- **Never repeat in captions what the image already shows.**
- **Never mix style rules** (e.g., no soft shadows in Flat Cartoon).
- **Never render final MP4 just to spot layout bugs** — check still frames first.

### Channel Integration (`channel.json`)
- Adapt palette and fonts to `channel.json` (`theme.colors` and `theme.fonts`) — pick styles that match the channel's niche in `CHANNEL_CHARTER.md` (for example, `03-line-art`, `01-soft-3d`, or `09-paper-cutout` for technical diagrams; `06-ink-silhouette` or `07-vintage-comic` for historical/philosophical parables).
- Before delivery: verify accuracy via `python tools/fact_check.py`, `python tools/slop_check.py`, `npx hyperframes check --json --safe-zone shorts`, and `python tools/master_delivery.py` (using `audio.targetLufs` from `channel.json`).

---

## The 10 Styles

### 1. Soft 3D (Clay) — *Tier 4 (Luz + Câmera + Profundidade)*
- **Rule:** No outlines. Volume comes strictly from light.
- **How:** Build from spheres and capsules (no sharp corners). One warm key light, weak ambient light, soft shadows. Matte material with subtle clay-like bump/relief. Camera follows the protagonist.
- **Don't:** Don't place supporting characters behind the protagonist's silhouette; don't use glossy/plastic specular; don't over-crank bump (looks dirty).
- **Base Prompt:** *Estilo soft 3D de massinha: formas arredondadas, material fosco, luz quente, sombra suave, cores pastel, sem contorno.*

### 2. Flat Cartoon — *Tier 2 (Personagem + Atuação)*
- **Rule:** Uniform black outline, flat fills, zero shadows.
- **How:** Limit to ~6 strong colors. Draw limbs as a thick black stroke with a colored stroke layered on top. Drive emotion via eye/pupil size and direction.
- **Don't:** Don't let raised arms/props cover the eyes (layer behind head if needed); don't vary stroke width wildly; don't use gradients or shadows.
- **Base Prompt:** *Estilo flat cartoon: contorno preto grosso e uniforme, cores chapadas, sem sombra, fundo amarelo, olhos grandes.*

### 3. Line Art — *Tier 1 (Poucas Cores, Baixo Risco)*
- **Rule:** White strokes only on pure black background, no fills (except tiny points like pupils).
- **How:** Draw strokes progressively (`stroke-dashoffset`) at the start to hook attention. Morph shapes by matching point counts and interpolating each vertex. Add subtle hand-drawn boil (~10 Hz seeded jitter).
- **Don't:** Don't use too few points on straight corners (curves turn beds/rooms into blobs); don't fill shapes with white; don't overdo jitter (eye strain).
- **Base Prompt:** *Estilo line art: traço branco fino sobre preto, sem preenchimento, linha que se desenha sozinha e treme levemente.*

### 4. Halftone — *Tier 3 (Técnica Extra de Textura)*
- **Rule:** No gray values. Only black dots (larger = darker) on light background.
- **How:** Render grayscale into an offscreen buffer, convert to an angled halftone dot grid (print look). Draw crisp black outlines on top of dots. Place text on a solid, flat banner/strip.
- **Don't:** Don't use identical gray levels on adjacent overlapping parts (arm merges into torso); don't make dots too tiny (social compression blurs them); don't write text directly over dots.
- **Base Prompt:** *Estilo halftone em preto e branco: sombras feitas só de pontos regulares em grade inclinada, contorno preto grosso, texto em tarja lisa.*

### 5. 16-bit Pixel Art — *Tier 3 (Técnica Extra de Textura)*
- **Rule:** Small pixels, multi-tone sprites (3 tones), dithered gradients.
- **How:** Render at `270×480` and scale up with nearest-neighbor (`imageSmoothingEnabled = false`). Parallax background layers (far = slow, near = fast). Transition day/night via ordered dithering, not alpha transparency.
- **Don't:** Don't make the hero too tiny (use ~6× effective scale rather than 4×); don't put light text on light sky without dark outline; don't snap mountains/horizon in 1 frame while sky fades; don't use sub-pixel coordinates (round to integer pixels).
- **Base Prompt:** *Estilo pixel art 16-bit: cena em baixa resolução ampliada sem suavização, céu em pontilhado, fundo em camadas, sprites com três tons.*

### 6. Ink Silhouette — *Tier 1 (Poucas Cores, Baixo Risco)*
- **Rule:** Solid black silhouettes, cream paper (`#F0ECE1`), single red/amber accent.
- **How:** Reserve the accent color exclusively for what matters (e.g., time/sand). Design strong side-profile silhouettes (nose, beard, hand readable by outline alone). Use thin paper-colored lines to separate overlapping folds/beard from body. Move slowly and deliberately.
- **Don't:** Don't overlap two black shapes without a thin light separator line; don't add a second accent color; don't use front-facing heads (read as blobs in silhouette).
- **Base Prompt:** *Estilo ink silhouette: preto sólido sobre papel creme, um único acento vermelho na areia, personagem de perfil, movimento lento.*

### 7. Vintage Comic — *Tier 3 (Técnica Extra de Textura)*
- **Rule:** 3-panel page layout, ink hatching, faded/muted colors, paper grain.
- **How:** Use the page panels as the timeline (1 panel per beat). Shade with parallel hatching lines, never gray fills. Offset color fills ~6 px outside the ink line (misregistration) for authentic print age. Put captions in yellow/cream boxes.
- **Don't:** Don't let caption boxes cover the character; don't leave future panels blank (show faint pencil sketch until activated); don't use pure saturated colors (mix a touch of brown).
- **Base Prompt:** *Estilo quadrinho antigo: página de 3 quadros, nanquim com hachuras, cores desbotadas fora de registro, grão de papel, legendas em caixas amarelas.*

### 8. 8-bit Sprite — *Tier 2 (Personagem + Atuação)*
- **Rule:** Chunky blocks, <= 10 colors, white background, stepped/choppy motion.
- **How:** Render on a `108×192` grid scaled `10×` (nearest-neighbor). Define sprites as character-mapped ASCII grids. Animate run cycles with 2 poses at `12 fps`.
- **Don't:** Don't copy recognizable IP (e.g., red cap + blue overalls = Mario; use original laurel/beard/toga/stone); don't smooth-tween movement; don't write long words without counting grid pixels first.
- **Base Prompt:** *Estilo sprite 8-bit: grade de 108x192 ampliada, até 10 cores, fundo branco, corrida de 2 poses, personagem original sem semelhança com jogos conhecidos.*

### 9. Paper Cutout — *Tier 2 (Personagem + Atuação)*
- **Rule:** No outlines. Short directional drop shadows separate paper layers.
- **How:** Cut shapes with straight polygon segments (scissor-cut look). Give every piece a short shadow in the same light direction. Overlay a subtle paper fiber texture across the whole frame at the end. Show passage of time via seasonal color shifts.
- **Don't:** Don't draw mathematically perfect circles; don't start the top background layer right at `y = 0` (leaves black gap at top); don't let moving sun/props cross behind text; don't use long shadows (layers look like they float too far apart).
- **Base Prompt:** *Estilo papel recortado: formas sem contorno com borda de tesoura, sombra curta entre camadas, textura de fibra, cores quentes.*

### 10. 90s Low Poly — *Tier 4 (Luz + Câmera + Profundidade)*
- **Rule:** Low-polygon 3D, tiny textures, banded sky.
- **How:** Render at `270×480` and scale up without smoothing. Snap projected vertices to an integer grid (classic PS1/90s wobble). Use `32×32 px` textures and distance fog.
- **Don't:** Don't give sea and sky the exact same fog color (horizon disappears); don't spawn large particles close to the camera (turn into giant boxes); don't use realistic shadows or smooth curves.
- **Base Prompt:** *Estilo 3D low poly dos anos 90: baixa resolução ampliada, faces chapadas, texturas de 32 px, vértices tremidos, céu em faixas, velocímetro na tela.*

---

## Recommended Starting Order
1. **Start Simple:** `Ink silhouette`, `Line art`
2. **Add Character Acting:** `Flat cartoon`, `Paper cutout`, `8-bit`
3. **Add Texture Pipelines:** `Halftone`, `16-bit`, `Vintage comic`
4. **Full 3D + Camera:** `Soft 3D`, `90s low poly`

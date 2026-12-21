---
name: humanizer
description: >-
  Audit and rewrite English documentary scripts and copy to remove AI writing
  tells (inspired by blader/humanizer & Wikipedia's Signs of AI Writing) while
  preserving technical accuracy and the documentary voice defined in CHANNEL_CHARTER.md.
---

# Humanizer — Documentary Script Polish

Use this skill after drafting `assets/script.txt` (or `EPISODE_BRIEF.md`) and **before** running `tts_kokoro.py` and `slop_check.py`.

## Modes

1. **Audit Mode:** Scan the script line-by-line and list every AI tell found, with the exact line and a concrete rewrite suggestion.
2. **Rewrite Mode (Default):** Rewrite flagged lines directly into natural, spoken English documentary prose while keeping every engineering number, unit, and source claim intact.

## What to Strip or Fix (AI Tells Checklist)

### 1. Structural Tells
- **Negative parallelism:** Remove *"It's not just X, it's Y"*, *"This isn't about X — it's about Y"*, *"Not only X, but also Y"*. State what it *is* directly.
- **Forced triads / rule-of-three padding:** Break up rhythmic three-item lists (`A, B, and C`) added just for cadence unless all three items are physically distinct facts.
- **Overused em-dashes & dramatic fragments:** Replace stacked `—` interruptions with clean, speakable sentence breaks tuned for Kokoro TTS pacing.
- **Formulaic openers & wrap-up closers:** Cut staged scene-setters (*"In an era where..."*, *"Have you ever wondered..."*, *"At the end of the day..."*, *"Only time will tell..."*). Open with a dated, physical fact or engineering constraint.

### 2. Vocabulary & Tone Tells
- **Hype & puffery:** Strip *"revolutionary"*, *"groundbreaking"*, *"game-changer"*, *"mind-blowing"*, *"insane"*, *"unprecedented"*, *"testament to"*, *"delve"*, *"tapestry"*, *"landscape"*, *"symphony"*, *"crucial"*, *"pivotal"*. Replace with measurable physical behavior (thrust, temperature, pressure, mass ratio).
- **Inflated certainty:** Never convert *"models suggest"* or *"data indicates"* into *"scientists proved"* or *"changed everything forever"*.
- **Vague passive fillers:** Prefer active engineering subjects (*"NASA's Diviner radiometer measured..."*, *"SpaceX reinforced the center core..."*).

### 3. Documentary Spoken-Word Rhythm (Kokoro TTS Calibration)
- Read every sentence aloud mentally: target **10–22 words** per sentence on technical explanations, alternating shorter punchy lines (`4–8 words`) so listeners have breathing room.
- Preserve **micro-pauses** between dense quantitative sentences (separate paragraphs where the narrator should pause `~0.5–0.6 s`).
- Preserve **dual units** when relevant to the channel charter (`-210 °C / -346 °F`, `450 kg / 992 lb`, `22,819 kN / 5.13 million lbf`) cleanly and naturally to speak.

## Safeguards (Do Not Break)
- **Zero fact drift:** Never invent numbers, dates, or quotes during rewriting.
- **Leave technical terms intact:** Keep real terms (*delta-v*, *gas-generator cycle*, *permanently shadowed region*, *terrain relative navigation*) — never dumb them down into vague metaphors.
- **Verify with repo linters** right after humanizing:
  ```powershell
  python tools/slop_check.py --spoken episodes/<playlist>/<slug>/assets/script.txt
  python tools/fact_check.py episodes/<playlist>/<slug>/assets/script.txt
  python tools/hookscore.py episodes/<playlist>/<slug>/assets/script.txt
  ```

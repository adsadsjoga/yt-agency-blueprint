# Guia Rápido de Ativação (Windows + Antigravity + HyperFrames)

## 1. Check de Pré-requisitos (O que NÃO vem no Git)
Marque cada item antes de começar:

- [ ] **Skills globais do HyperFrames no Antigravity:** garantir `hyperframes`, `hyperframes-cli`, `hyperframes-registry` e `media-use` instaladas globalmente (`~/.gemini/config/skills/` ou `~/.agents/skills/`). *(As outras 14 skills de agência, roteiro, humanizer, GSAP e SVG já vieram neste repositório em `.agents/skills/`).*
- [ ] **Programas no Windows (no PATH):**
  - [ ] **Python 3.10+** (*Add to PATH*)
  - [ ] **Node.js LTS** (`node` e `npx`)
  - [ ] **FFmpeg / FFprobe**
  - [ ] **yt-dlp** (`pip install yt-dlp` ou via winget)
  - [ ] **Google Chrome** ou **Microsoft Edge**
- [ ] **Dependências Python do projeto:** rodar `pip install -r requirements.txt` na raiz.
- [ ] **Voz local Kokoro *(opcional se usar voz gravada ou ElevenLabs)*:** baixar os modelos para:
  - `%USERPROFILE%\.cache\hyperframes\tts\models\kokoro-v1.0.onnx`
  - `%USERPROFILE%\.cache\hyperframes\tts\voices\voices-v1.0.bin`
  *(Ou definir `KOKORO_MODEL_DIR` no `.env` apontando para outra pasta).*
- [ ] **Credenciais do canal:**
  - [ ] `auth/client_secret.json` (YouTube OAuth — protegido pelo `.gitignore`)
  - [ ] `.env` baseado no `.env.example` *(apenas se usar TikTok, X ou ElevenLabs)*

## 2. Validar o Check Automaticamente (`doctor.py`)
Rode na raiz do projeto e confirme **`0 FAIL(s)`**:
```powershell
python tools/doctor.py
```

## 3. Trazer Seus Dados Antigos & Conectar o YouTube
1. Crie uma pasta `_import/` na raiz deste projeto e coloque dentro dela **uma cópia do projeto/pastas antigas do canal** (vídeos, imagens, roteiros, prompts, templates de edição, planilhas/CSVs do YouTube Studio, dashboard antigo se existir e skills de `.agents/skills/`). *(A pasta `_import/` já está bloqueada no `.gitignore` — nada dela sobe para o GitHub).*
2. Se ainda não autenticou o YouTube, rode:
   ```powershell
   python tools/yt_upload.py --auth
   ```
   *(Para já autorizar YouTube Analytics no mesmo passo: `python tools/yt_sync.py --auth-analytics`).*

## 4. Ativar o Novo Projeto no Antigravity
Abra esta pasta no **Antigravity**, abra [`PROMPT_ONBOARDING.md`](./PROMPT_ONBOARDING.md), copie o prompt inteiro e cole no chat.
O agente vai primeiro perguntar quais são todas as pastas e documentos principais do seu projeto atual, puxar todas as informações, imagens, vídeos, formas de edição, publicação e dashboard, e transformar tudo isso no seu novo projeto pronto para escalar até a monetização.

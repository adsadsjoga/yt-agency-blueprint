# Guia Rápido de Ativação (Windows + Antigravity + HyperFrames)

## 1. Pré-requisitos no Windows
1. **Python 3.10+** (marque *Add to PATH*)
2. **Node.js LTS** (`node` e `npx` no PATH)
3. **FFmpeg / FFprobe** no PATH
4. **yt-dlp** (`pip install yt-dlp` ou via winget)
5. **Google Chrome** ou **Microsoft Edge**
6. Instalar dependências Python do projeto:
   ```powershell
   pip install -r requirements.txt
   ```
7. Instalar/garantir as skills do **HyperFrames** no Antigravity (`hyperframes`, `hyperframes-cli`, `hyperframes-registry`, `media-use`).
8. Se o canal usar voz local **Kokoro**, baixe os modelos para:
   - `%USERPROFILE%\.cache\hyperframes\tts\models\kokoro-v1.0.onnx`
   - `%USERPROFILE%\.cache\hyperframes\tts\voices\voices-v1.0.bin`
   *(Ou aponte `KOKORO_MODEL_DIR` para a pasta onde os salvou; se o canal usar voz própria gravada ou ElevenLabs, este passo é opcional).*

## 2. Checar a Saúde da Máquina
Rode na raiz do projeto:
```powershell
python tools/doctor.py
```

## 3. Trazer Seus Dados Antigos & Conectar o YouTube
1. Crie uma pasta `_import/` na raiz deste projeto e coloque dentro dela **uma cópia da sua pasta antiga do canal** (seus vídeos, roteiros, prompts, planilhas/CSVs do YouTube Studio e suas skills antigas de `.agents/skills/`, se houver). *(A pasta `_import/` já está bloqueada no `.gitignore` — nada dela sobe para o GitHub).*
2. Coloque o `client_secret.json` do seu canal em `auth/client_secret.json` *(também protegido pelo `.gitignore`)* e autentique:
   ```powershell
   python tools/yt_upload.py --auth
   ```
   *(Se quiser já autorizar YouTube Analytics no mesmo passo: `python tools/yt_sync.py --auth-analytics`).*

## 4. Ativar os Agentes no Antigravity
Abra esta pasta no **Antigravity**, abra [`PROMPT_ONBOARDING.md`](./PROMPT_ONBOARDING.md), copie o prompt inteiro e cole no chat.
O agente vai analisar tudo o que você já faz, puxar as métricas reais do seu YouTube, preservar suas skills que funcionam, ajustar o projeto ao seu nicho e te guiar passo a passo até a monetização.

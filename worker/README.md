# Worker de vídeo (roda no seu PC)

Transforma os **jobs de vídeo** da fila em um Reels pronto (1080×1920), com
narração em IA (ElevenLabs), legenda sincronizada palavra a palavra, movimento
nas fotos (Ken Burns) e CTA de WhatsApp. O vídeo final sobe sozinho para o
Supabase e aparece em **/admin/videos**.

O servidor (Vercel) só cria o roteiro e o job. **Quem renderiza é este worker, no
seu computador** — assim o custo é só o do ElevenLabs e usa a sua máquina.

## Como funciona (resumo)
1. O worker pergunta ao Supabase se há algum job `queued`.
2. Pega um, marca `rendering`, baixa as fotos do imóvel.
3. Gera a narração no ElevenLabs **com os tempos de cada palavra**.
4. Encaixa cada cena no trecho da narração que ela cobre.
5. Renderiza os quadros (Chromium) e junta com `ffmpeg`.
6. Sobe `video.mp4`, uma versão leve pro WhatsApp e a capa; marca `done`.
7. Se algo falhar, marca `failed` com a mensagem (sem repetir sozinho).

---

## Instalação no Windows

### 1. Pré-requisitos
- **Python 3.10+** — https://www.python.org/downloads/ (marque *"Add python.exe to PATH"*).
- **ffmpeg** — o jeito mais fácil, no PowerShell:
  ```powershell
  winget install Gyan.FFmpeg
  ```
  Feche e reabra o terminal. Teste: `ffmpeg -version` e `ffprobe -version`.
  (Não precisa instalar o Chrome — o Playwright traz o próprio.)

### 2. Preparar o worker
No PowerShell, dentro da pasta `worker/` deste projeto:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
```

### 3. Configurar as chaves
```powershell
copy .env.example .env
notepad .env
```
Preencha:
- `SUPABASE_URL` e `SUPABASE_SERVICE_ROLE_KEY` — em Supabase → Project Settings →
  API (a `service_role` é **secreta**; nunca suba no git).
- `ELEVENLABS_API_KEY` — em elevenlabs.io → perfil → API Keys.
- `ELEVENLABS_VOICE_ID` — a voz padrão. Em elevenlabs.io → Voices, abra a voz e
  copie o Voice ID. (Pode deixar vazio se cada imobiliária tiver a sua no
  cadastro — campo `voice_id` em `brand_kits`.)

### 4. Rodar
```powershell
python worker.py
```
Deixe a janela aberta. Toda vez que você gerar um roteiro em **/admin/videos**,
em segundos o worker começa a renderizar e o vídeo aparece como *Pronto* com o
link.

Para parar: `Ctrl+C`.

---

## Antes do primeiro vídeo (no Supabase)
1. Rode as migrações `0013_listing_photos.sql` e `0014_videos.sql` (SQL Editor).
2. Em **/admin/fotos**, rode o backfill para baixar as galerias dos imóveis.
3. Em **/admin/videos**, escolha um imóvel com fotos e clique **Gerar roteiro**.

## Custo
- **ElevenLabs:** ~1 crédito por caractere da narração (≈ 400–600 por vídeo).
- **Render:** zero, é a sua máquina.

## Observações
- Primeira execução pode pedir ajuste fino de tempo/visual — é esperado; o motor
  (`render.py`) é o mesmo do seu template, adaptado para ler qualquer imóvel.
- As fontes (Cormorant Garamond + Montserrat) são carregadas do Google Fonts no
  render, então o PC precisa de internet (já precisa, pro ElevenLabs e Supabase).
- Dá para rodar em vários imóveis: o worker processa um job de cada vez, em
  ordem de chegada.

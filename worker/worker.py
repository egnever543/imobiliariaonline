# Worker de vídeo — roda no SEU PC (Windows).
# Loop: busca um job 'queued' no Supabase -> 'rendering' -> baixa fotos ->
# narração no ElevenLabs (com timestamps por palavra) -> alinha as cenas aos
# tempos -> render (render.py) -> sobe MP4+thumb no bucket 'videos' -> 'done'.
# Em erro: marca 'failed' com a mensagem (sem retry automático).
#
# Config via worker/.env (veja .env.example). Rode: python worker.py

import os, sys, json, time, base64, tempfile, subprocess, unicodedata, re, traceback
import requests
from render import render, FPS

# ---------- config ----------
def env(k, default=None, required=False):
    v = os.environ.get(k, default)
    if required and not v:
        print(f"[config] falta a variável {k} no .env"); sys.exit(1)
    return v

# carrega .env simples (sem dependência externa)
def load_env():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

load_env()
SB_URL = env("SUPABASE_URL", required=True).rstrip("/")
SB_KEY = env("SUPABASE_SERVICE_ROLE_KEY", required=True)
EL_KEY = env("ELEVENLABS_API_KEY", required=True)
EL_MODEL = env("ELEVENLABS_MODEL", "eleven_multilingual_v2")
DEFAULT_VOICE = env("ELEVENLABS_VOICE_ID", "")  # fallback se o job/brand não tiver
BUCKET = env("VIDEOS_BUCKET", "videos")
POLL_SECONDS = int(env("POLL_SECONDS", "15"))

HDR = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}


# ---------- Supabase REST ----------
def sb_get(path, params=None):
    r = requests.get(f"{SB_URL}/rest/v1/{path}", headers=HDR, params=params, timeout=30)
    r.raise_for_status()
    return r.json()

def sb_patch(path, params, body):
    h = dict(HDR); h["Prefer"] = "return=representation"
    r = requests.patch(f"{SB_URL}/rest/v1/{path}", headers=h, params=params, json=body, timeout=30)
    r.raise_for_status()
    return r.json()

def claim_job():
    # pega o job mais antigo em 'queued'
    rows = sb_get("video_jobs", {
        "select": "id,listing_id,script,photos_used,voice_id,user_id",
        "status": "eq.queued", "order": "created_at.asc", "limit": "1",
    })
    if not rows:
        return None
    job = rows[0]
    # marca como rendering (trava otimista: só se ainda estiver queued)
    upd = sb_patch("video_jobs", {"id": f"eq.{job['id']}", "status": "eq.queued"},
                   {"status": "rendering", "updated_at": "now()"})
    if not upd:  # outro worker pegou antes
        return None
    return job

def finish(job_id, fields):
    fields["updated_at"] = "now()"
    sb_patch("video_jobs", {"id": f"eq.{job_id}"}, fields)

def get_brand(user_id):
    if not user_id:
        return {}
    try:
        rows = sb_get("brand_kits", {"select": "agency_name,creci,phone,primary_color,voice_id",
                                     "user_id": f"eq.{user_id}", "limit": "1"})
        return rows[0] if rows else {}
    except Exception:
        return {}


# ---------- Storage ----------
def upload(local_path, dest, content_type):
    url = f"{SB_URL}/storage/v1/object/{BUCKET}/{dest}"
    h = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}",
         "Content-Type": content_type, "x-upsert": "true"}
    with open(local_path, "rb") as f:
        r = requests.post(url, headers=h, data=f, timeout=300)
    if r.status_code not in (200, 201):
        # tenta PUT (update) se já existir
        r = requests.put(url, headers=h, data=open(local_path, "rb"), timeout=300)
    r.raise_for_status()
    return dest

def signed_url(dest, expires=60 * 60 * 24 * 30):
    r = requests.post(f"{SB_URL}/storage/v1/object/sign/{BUCKET}/{dest}",
                      headers=HDR, json={"expiresIn": expires}, timeout=30)
    r.raise_for_status()
    token = r.json().get("signedURL") or r.json().get("signedUrl")
    return f"{SB_URL}/storage/v1{token}"


# ---------- ElevenLabs (narração + timestamps) ----------
def tts_with_timestamps(text, voice_id, out_mp3):
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
    h = {"xi-api-key": EL_KEY, "Content-Type": "application/json"}
    body = {"text": text, "model_id": EL_MODEL,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.2}}
    r = requests.post(url, headers=h, json=body, timeout=180)
    r.raise_for_status()
    data = r.json()
    audio_b64 = data.get("audio_base64") or data.get("audio")
    open(out_mp3, "wb").write(base64.b64decode(audio_b64))
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    chars = al.get("characters", [])
    starts = al.get("character_start_times_seconds", [])
    ends = al.get("character_end_times_seconds", [])
    return chars, starts, ends


def words_from_chars(chars, starts, ends):
    """Agrupa caracteres em palavras com [start,end]."""
    words = []
    cur, cs, ce = "", None, None
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append({"t": cur, "s": cs, "e": ce}); cur, cs, ce = "", None, None
        else:
            if not cur:
                cs = s
            cur += ch; ce = e
    if cur:
        words.append({"t": cur, "s": cs, "e": ce})
    return words


def norm(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def build_captions(words, group=4):
    """Quebra as palavras em grupos (legenda karaokê)."""
    caps = []
    for i in range(0, len(words), group):
        g = words[i:i + group]
        if not g:
            continue
        caps.append({"s": g[0]["s"], "e": g[-1]["e"],
                     "w": [{"t": w["t"], "s": w["s"]} for w in g]})
    return caps


def map_shots(shots, narration, words):
    """Mapeia cada cena a uma janela de tempo, pelo 'trecho' na narração."""
    # tokens normalizados da narração, alinhados às palavras
    ntoks = [norm(w["t"]) for w in words]
    nfull = " ".join(ntoks)
    out = []
    cursor = 0  # índice de palavra onde procurar o próximo trecho
    for sh in shots:
        toks = norm(sh.get("trecho", "")).split()
        start_i, end_i = None, None
        if toks:
            # procura a sequência de tokens a partir do cursor
            for i in range(cursor, len(ntoks) - len(toks) + 1):
                if ntoks[i:i + len(toks)] == toks:
                    start_i, end_i = i, i + len(toks) - 1; break
            if start_i is None:  # fallback: acha o 1º token
                for i in range(cursor, len(ntoks)):
                    if ntoks[i] == toks[0]:
                        start_i = i; end_i = min(i + len(toks) - 1, len(ntoks) - 1); break
        if start_i is None:
            start_i = cursor; end_i = min(cursor + 3, len(ntoks) - 1)
        cursor = end_i + 1
        s = words[start_i]["s"]; e = words[min(end_i, len(words) - 1)]["e"]
        out.append({"img_index": sh.get("photo_index", 0), "start": round(s, 3), "end": round(e, 3),
                    "kicker": sh.get("label_kicker", ""), "title": sh.get("label_text", "")})
    # garante monotonicidade e durações mínimas
    for i, sh in enumerate(out):
        if i > 0 and sh["start"] < out[i - 1]["end"]:
            sh["start"] = out[i - 1]["end"]
        if sh["end"] <= sh["start"]:
            sh["end"] = sh["start"] + 1.5
    return out


# ---------- download de fotos ----------
def download_photos(photos, folder):
    paths = []
    for i, p in enumerate(photos):
        u = p.get("url") if isinstance(p, dict) else p
        if not u:
            continue
        try:
            r = requests.get(u, timeout=60)
            r.raise_for_status()
            ext = ".jpg"
            ct = r.headers.get("content-type", "")
            if "png" in ct: ext = ".png"
            elif "webp" in ct: ext = ".webp"
            fp = os.path.join(folder, f"p{i}{ext}")
            open(fp, "wb").write(r.content)
            paths.append(fp)
        except Exception as ex:
            print(f"  foto {i} falhou: {ex}")
            paths.append(None)
    # remove buracos mantendo índice relativo? Não: os photo_index apontam para a
    # lista original. Substitui None por um placeholder da 1ª foto válida.
    first_ok = next((x for x in paths if x), None)
    if not first_ok:
        raise RuntimeError("nenhuma foto pôde ser baixada")
    return [x or first_ok for x in paths]


def audio_duration(mp3):
    try:
        out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                       "format=duration", "-of", "csv=p=0", mp3])
        return float(out.decode().strip())
    except Exception:
        return 0.0


# ---------- processa um job ----------
def process(job):
    jid = job["id"]
    script = job.get("script") or {}
    photos = job.get("photos_used") or []
    brand = get_brand(job.get("user_id"))
    voice = job.get("voice_id") or brand.get("voice_id") or DEFAULT_VOICE
    if not voice:
        raise RuntimeError("sem voice_id (defina ELEVENLABS_VOICE_ID no .env ou no brand_kit)")

    narration = script.get("narration", "")
    shots_in = script.get("shots", [])
    if not narration or len(shots_in) < 2:
        raise RuntimeError("roteiro incompleto")

    work = tempfile.mkdtemp(prefix=f"vid_{jid[:8]}_")
    print(f"[{jid[:8]}] trabalhando em {work}")

    # 1) fotos
    photo_paths = download_photos(photos, work)

    # 2) narração + timestamps
    voice_mp3 = os.path.join(work, "voice.mp3")
    chars, starts, ends = tts_with_timestamps(narration, voice, voice_mp3)
    words = words_from_chars(chars, starts, ends)
    if not words:
        raise RuntimeError("ElevenLabs não devolveu timestamps")
    dur = ends[-1] if ends else audio_duration(voice_mp3)
    cost = int(len(narration))  # ~1 crédito por caractere

    # 3) timeline
    shots = map_shots(shots_in, narration, words)
    captions = build_captions(words)
    narr_end = words[-1]["e"]
    # a última cena cobre até o fim da narração; o cartão de preço entra logo depois
    shots[-1]["end"] = max(shots[-1]["end"], narr_end)
    price_at = narr_end + 0.15
    cta_at = narr_end + 1.4
    total = cta_at + 2.6

    spec = {
        "photos": photo_paths,
        "shots": shots,
        "hook": script.get("hook", ""),
        "hook_end": min(words[0]["s"] + 0.3, 2.2) if words else 2.0,
        "price_card": script.get("price_card", ""),
        "cta": script.get("cta", "Agende sua visita"),
        "price_at": round(price_at, 3),
        "cta_at": round(cta_at, 3),
        "total": round(total, 3),
        "captions": captions,
        "voice": voice_mp3,
        "brand": {"name": brand.get("agency_name", ""), "creci": brand.get("creci", ""),
                  "phone": brand.get("phone", ""), "color": brand.get("primary_color", "")},
    }
    spec_path = os.path.join(work, "spec.json")
    json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False)

    # 4) render
    out_mp4 = os.path.join(work, "video.mp4")
    import asyncio
    asyncio.run(render(spec_path, out_mp4))

    # versão leve p/ WhatsApp (720x1280 ~1Mbps) + thumb
    wpp = os.path.join(work, "video_wpp.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out_mp4, "-vf", "scale=720:1280",
                    "-b:v", "1M", "-c:a", "aac", "-b:a", "128k", wpp], check=True)
    thumb = os.path.join(work, "thumb.jpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(min(1.0, total / 2)), "-i", out_mp4,
                    "-frames:v", "1", "-vf", "scale=540:960", thumb], check=True)

    # 5) upload
    upload(out_mp4, f"{jid}/video.mp4", "video/mp4")
    upload(wpp, f"{jid}/video_wpp.mp4", "video/mp4")
    upload(thumb, f"{jid}/thumb.jpg", "image/jpeg")
    out_url = signed_url(f"{jid}/video.mp4")
    thumb_url = signed_url(f"{jid}/thumb.jpg")

    finish(jid, {"status": "done", "output_url": out_url, "thumb_url": thumb_url,
                 "duration_s": round(total, 1), "cost_credits": cost, "error": None})
    print(f"[{jid[:8]}] pronto ({round(total,1)}s, ~{cost} créditos)")


def main():
    print(f"Worker de vídeo ativo. Supabase={SB_URL}  bucket={BUCKET}  poll={POLL_SECONDS}s")
    print("Aguardando jobs (Ctrl+C para sair)…")
    while True:
        try:
            job = claim_job()
        except Exception as ex:
            print("erro ao buscar job:", ex); time.sleep(POLL_SECONDS); continue
        if not job:
            time.sleep(POLL_SECONDS); continue
        print(f"→ job {job['id']}")
        try:
            process(job)
        except Exception as ex:
            msg = f"{type(ex).__name__}: {ex}"
            print("FALHOU:", msg); traceback.print_exc()
            try:
                finish(job["id"], {"status": "failed", "error": msg[:500]})
            except Exception as e2:
                print("não consegui marcar failed:", e2)


if __name__ == "__main__":
    main()

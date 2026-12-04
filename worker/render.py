# Motor de render do vídeo (genérico, orientado pelo job).
# Lê um "spec" (JSON) + o arquivo de voz, monta o HTML do Reels, captura os
# frames com Playwright (Chromium embutido) e codifica com ffmpeg, muxando a
# narração. Saída: MP4 1080x1920. Adaptado do film_template.py.
#
# Uso: python render.py spec.json saida.mp4
# O spec tem: photos (caminhos locais), shots, hook, price_card, cta, brand,
# captions (palavras com tempo), total, voice (caminho do mp3).

import json, subprocess, os, asyncio, sys
from playwright.async_api import async_playwright

FPS = 30
GOLD = "#E9CF96"

# presets de Ken Burns (posição inicial/final e escala) — ciclados por cena
PRESETS = [
    ("50% 50%", "60% 45%", 1.06, 1.16),
    ("30% 50%", "55% 50%", 1.04, 1.14),
    ("62% 42%", "42% 55%", 1.14, 1.04),
    ("50% 62%", "50% 40%", 1.10, 1.18),
    ("70% 50%", "45% 50%", 1.05, 1.15),
]

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;0,500;1,400&family=Montserrat:wght@500;600&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{width:1080px;height:1920px;overflow:hidden;background:#000;color:#fff;font-family:'Montserrat',sans-serif}
.shot{position:absolute;inset:0;background-size:cover;background-repeat:no-repeat;background-position:50% 50%;opacity:0;will-change:transform,opacity}
#shade{position:absolute;inset:0;z-index:5;background:linear-gradient(180deg,rgba(0,0,0,.55) 0%,rgba(0,0,0,0) 18%,rgba(0,0,0,0) 50%,rgba(0,0,0,.35) 64%,rgba(0,0,0,.80) 100%)}
#vig{position:absolute;inset:0;z-index:6;background:radial-gradient(ellipse 80% 70% at 50% 45%,rgba(0,0,0,0) 55%,rgba(0,0,0,.45) 100%)}
.ov{position:absolute;left:0;right:0;z-index:8;opacity:0}
.hook{position:absolute;top:640px;left:80px;right:80px;text-align:center;font:500 104px/1.04 'Cormorant Garamond';text-shadow:0 8px 40px rgba(0,0,0,.6)}
.hook em,.tag2 em,.q em{font-family:'Cormorant Garamond';font-style:italic;font-weight:400;color:#F1DBA8}
.lab{position:absolute;top:1120px;left:90px;right:90px}
.lab .k{font:600 28px 'Montserrat';letter-spacing:.42em;text-transform:uppercase;color:%GOLD%}
.lab .ln{height:2px;width:120px;background:%GOLD%;margin:22px 0 18px;transform-origin:left}
.lab .t{font:500 92px/1.0 'Cormorant Garamond';text-shadow:0 6px 30px rgba(0,0,0,.6)}
.title{position:absolute;top:620px;left:0;right:0;text-align:center}
.bossa{font:300 220px/0.9 'Cormorant Garamond';letter-spacing:.02em;text-shadow:0 10px 50px rgba(0,0,0,.5)}
.ln2{height:2px;width:200px;background:%GOLD%;margin:44px auto 40px}
.tag2{font:500 60px/1.12 'Cormorant Garamond';padding:0 90px}
.cta{position:absolute;top:640px;left:80px;right:80px;text-align:center;display:flex;flex-direction:column;align-items:center}
.q{font:500 100px/1.02 'Cormorant Garamond';text-shadow:0 8px 40px rgba(0,0,0,.6)}
.btn{margin-top:66px;display:flex;align-items:center;gap:22px;padding:34px 54px;border-radius:999px;background:linear-gradient(180deg,#F6E2A8,#D9AE5C 60%,#B8873A);color:#1A1408;font:600 40px 'Montserrat';box-shadow:0 20px 60px rgba(0,0,0,.45)}
.creci{margin-top:36px;font:500 26px 'Montserrat';letter-spacing:.22em;color:rgba(255,255,255,.8)}
#cap{position:absolute;left:70px;right:70px;top:1540px;text-align:center;z-index:10;font:600 50px/1.25 'Montserrat';text-shadow:0 4px 18px rgba(0,0,0,.85)}
#cap span{display:inline-block;margin:0 9px}#cap span.on{color:#F1DBA8}
""".replace("%GOLD%", GOLD)

JS = """
const ease=x=>{x=Math.min(1,Math.max(0,x));return 1-Math.pow(1-x,3)};
const io=x=>{x=Math.min(1,Math.max(0,x));return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2};
const shots=[...document.querySelectorAll('.shot')], ovs=[...document.querySelectorAll('.ov')];
const lerp=(a,b,k)=>a+(b-a)*k; const pp=s=>s.split(' ').map(v=>parseFloat(v));
window.CTA_AT=window.CTA_AT||1e9;
window.setT=function(t){
 shots.forEach(el=>{const a=+el.dataset.s,b=+el.dataset.e,F=+el.dataset.f;
   const fi=a<0.01?1:io((t-(a-F/2))/F), fo=1-io((t-(b-F/2))/F); const op=Math.min(fi,fo);
   el.style.opacity=op; el.style.display=op<=0.001?'none':'block';
   const k=Math.min(1,Math.max(0,(t-(a-F/2))/((b+F/2)-(a-F/2))));
   const p0=pp(el.dataset.p0),p1=pp(el.dataset.p1); el.style.backgroundPosition=`${lerp(p0[0],p1[0],k)}% ${lerp(p0[1],p1[1],k)}%`;
   el.style.transform=`scale(${lerp(+el.dataset.s0,+el.dataset.s1,k)})`;});
 ovs.forEach(el=>{const a=+el.dataset.i,b=+el.dataset.o; const fi=ease((t-a)/0.7), fo=1-ease((t-(b-0.45))/0.45); const op=Math.min(fi,fo);
   el.style.opacity=op; el.style.transform=`translateY(${(1-fi)*40}px)`;
   el.querySelectorAll('.ln,.ln2').forEach(l=>l.style.transform=`scaleX(${ease((t-a-0.15)/0.8)})`);
   el.querySelectorAll('.btn').forEach(bn=>{const k=ease((t-window.CTA_AT-0.2)/0.5);bn.style.opacity=k;bn.style.transform=`scale(${(0.86+0.14*k)})`});
   el.querySelectorAll('.bossa').forEach(bs=>{const k=ease((t-a)/1.4);bs.style.letterSpacing=`${0.14-0.12*k}em`;bs.style.opacity=k});});
 const c=document.getElementById('cap'); let ch=null; for(const k of window.CAPS){if(t>=k.s-0.05&&t<=k.e+0.1){ch=k;break}}
 c.innerHTML=ch&&t<window.CAPS_END?ch.w.map(w=>`<span class="${t>=w.s?'on':''}">${w.t}</span>`).join(' '):'';
};
"""

WPP_ICON = ("<svg width='46' height='46' viewBox='0 0 24 24' fill='none' stroke='#1A1408' "
            "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'>"
            "<path d='M21 11.5a8.38 8.38 0 0 1-8.5 8.5 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.5 8.5 0 1 1 16.1-3.8z'/></svg>")


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_html(spec, base_dir):
    photos = spec["photos"]  # caminhos locais
    shots = spec["shots"]
    # <div.shot> por cena
    sh = ""
    for i, s in enumerate(shots):
        a, b = s["start"], s["end"]
        pr = PRESETS[i % len(PRESETS)]
        f = 0.3 if (b - a) < 1.6 else 0.6
        idx = min(max(int(s.get("img_index", i)), 0), len(photos) - 1)
        url = "file://" + os.path.abspath(photos[idx]).replace("\\", "/")
        sh += (f"<div class='shot' data-s='{a}' data-e='{b}' data-f='{f}' data-p0='{pr[0]}' "
               f"data-p1='{pr[1]}' data-s0='{pr[2]}' data-s1='{pr[3]}' "
               f"style=\"background-image:url('{url}')\"></div>")

    ov = ""
    # hook
    hk = esc(spec.get("hook", ""))
    ov += f"<div class='ov' data-i='0.15' data-o='{spec['hook_end']}'><div class='hook'>{hk}</div></div>"
    # rótulo por cena
    for s in shots:
        k = esc(s.get("kicker", "")); t = esc(s.get("title", ""))
        if not t:
            continue
        ov += (f"<div class='ov' data-i='{s['start']+0.2}' data-o='{s['end']-0.1}'>"
               f"<div class='lab'><div class='k'>{k}</div><div class='ln'></div><div class='t'>{t}</div></div></div>")
    # cartão de preço
    price = esc(spec.get("price_card", "")); tag = esc(spec.get("cta", "Agende sua visita"))
    ps, pe = spec["price_at"], spec["cta_at"]
    ov += (f"<div class='ov' data-i='{ps}' data-o='{pe}'><div class='title'>"
           f"<div class='bossa'>{price}</div><div class='ln2'></div>"
           f"<div class='tag2'>{tag}</div></div></div>")
    # CTA final
    brand = spec.get("brand", {})
    name = esc(brand.get("name", "")); creci = esc(brand.get("creci", ""))
    foot = " · ".join([x for x in [name.upper(), creci] if x]) or "FALE COMIGO"
    ov += (f"<div class='ov' data-i='{spec['cta_at']}' data-o='{spec['total']+1}'><div class='cta'>"
           f"<div class='q'>Agende sua<br><em>visita</em></div>"
           f"<div class='btn'>{WPP_ICON}<span>Fale comigo no WhatsApp</span></div>"
           f"<div class='creci'>{foot}</div></div></div>")

    caps = json.dumps(spec.get("captions", []))
    cfg = f"window.CAPS={caps};window.CAPS_END={spec['price_at']};window.CTA_AT={spec['cta_at']};"
    return (f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>"
            f"{sh}<div id='shade'></div><div id='vig'></div>{ov}<div id='cap'></div>"
            f"<script>{cfg}{JS}</script></body></html>")


async def render(spec_path, out_path):
    spec = json.load(open(spec_path, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(spec_path))
    html_path = os.path.join(base, "film.html")
    open(html_path, "w", encoding="utf-8").write(build_html(spec, base))

    total = float(spec["total"])
    N = int(total * FPS)
    tmp = os.path.join(base, "tmp"); os.makedirs(tmp, exist_ok=True)
    parts = 4; step = N // parts + 1

    async with async_playwright() as p:
        br = await p.chromium.launch(args=["--no-sandbox"])

        async def seg(k):
            pg = await br.new_page(viewport={"width": 1080, "height": 1920})
            await pg.goto("file://" + html_path.replace("\\", "/"))
            await pg.wait_for_timeout(900)
            f0, f1 = k * step, min(N, (k + 1) * step)
            part = os.path.join(tmp, f"p{k}.mp4")
            ff = subprocess.Popen(
                ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS),
                 "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-r", str(FPS), part], stdin=subprocess.PIPE)
            for f in range(f0, f1):
                await pg.evaluate(f"setT({f/FPS})")
                ff.stdin.write(await pg.screenshot(type="jpeg", quality=92))
            ff.stdin.close(); ff.wait(); await pg.close()

        await asyncio.gather(*[seg(k) for k in range(parts)])
        await br.close()

    listf = os.path.join(tmp, "list.txt")
    open(listf, "w").write("\n".join(f"file 'p{k}.mp4'" for k in range(parts)))
    vmuted = os.path.join(tmp, "v.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listf,
                    "-c", "copy", vmuted], cwd=tmp, check=True)
    # muxa a narração
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", vmuted, "-i", spec["voice"],
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest", out_path], check=True)
    return total


if __name__ == "__main__":
    asyncio.run(render(sys.argv[1], sys.argv[2]))

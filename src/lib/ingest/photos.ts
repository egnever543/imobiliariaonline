// ── Galeria de fotos do anúncio (para gerar vídeo) ────────────────────
// Extrai 6–15 imagens de um anúncio a partir do HTML: JSON-LD image[],
// og:image/twitter:image e <img src|data-src|srcset> (galerias). Descarta
// logos/ícones/mapas, aceita só jpg/png/webp, remove duplicadas e mantém a
// ordem do site. Não baixa as imagens (o filtro por tamanho fica no worker,
// que já normaliza as fotos escolhidas).

export interface Photo {
  url: string;
  order: number;
}

// trechos de URL que indicam que NÃO é foto do imóvel
const BLOCK =
  /(logo|sprite|favicon|avatar|placeholder|\bmapa\b|\bmap\b|whats|facebook|instagram|pixel|banner|selo|marca-?d|icon(?![a-z]))/i;
// extensões de imagem aceitas (foto, não ícone/svg)
const IMG_EXT = /\.(jpe?g|png|webp)(\?|#|$)/i;

function absolutize(u: string, base: string): string | null {
  try {
    return new URL(u.trim(), base).href;
  } catch {
    return null;
  }
}

// "url1 320w, url2 640w" → ["url1", "url2"]
function fromSrcset(s: string): string[] {
  return s.split(",").map((p) => p.trim().split(/\s+/)[0]).filter(Boolean);
}

function collectJsonLdImages(html: string, push: (u?: string | null) => void): void {
  for (const m of html.matchAll(/<script[^>]+application\/ld\+json[^>]*>([\s\S]*?)<\/script>/gi)) {
    let json: unknown;
    try { json = JSON.parse(m[1].trim()); } catch { continue; }
    const walk = (o: unknown): void => {
      if (!o) return;
      if (Array.isArray(o)) { o.forEach(walk); return; }
      if (typeof o === "object") {
        const rec = o as Record<string, unknown>;
        const im = rec.image;
        if (typeof im === "string") push(im);
        else if (Array.isArray(im)) im.forEach((x) => push(typeof x === "string" ? x : (x as { url?: string })?.url));
        else if (im && typeof im === "object") push((im as { url?: string }).url);
        Object.values(rec).forEach(walk);
      }
    };
    walk(json);
  }
}

/** Extrai a galeria de fotos do HTML de um anúncio. */
export function extractPhotos(html: string, baseUrl: string): Photo[] {
  const raw: string[] = [];
  const push = (u?: string | null) => {
    if (!u) return;
    const a = absolutize(u, baseUrl);
    if (a) raw.push(a);
  };

  collectJsonLdImages(html, push);

  // og:image / twitter:image
  for (const m of html.matchAll(/<meta[^>]+(?:property|name)=["'](?:og:image(?::secure_url)?|twitter:image)["'][^>]*>/gi)) {
    push(m[0].match(/content=["']([^"']+)["']/i)?.[1]);
  }

  // <img src | data-src | data-lazy-src | data-original | srcset>
  for (const m of html.matchAll(/<img\b[^>]*>/gi)) {
    const tag = m[0];
    push(tag.match(/\s(?:data-src|data-lazy-src|data-original|src)=["']([^"']+)["']/i)?.[1]);
    const ss = tag.match(/\ssrcset=["']([^"']+)["']/i)?.[1];
    if (ss) fromSrcset(ss).forEach(push);
  }

  // filtra, remove duplicadas (por URL sem querystring) e mantém a ordem
  const seen = new Set<string>();
  const out: Photo[] = [];
  for (const u of raw) {
    if (BLOCK.test(u) || !IMG_EXT.test(u)) continue;
    const key = u.split("?")[0];
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ url: u, order: out.length });
    if (out.length >= 15) break;
  }
  return out;
}

/** Busca o HTML do anúncio e devolve a galeria. Não falha a coleta (retorna []). */
export async function fetchPhotos(url: string, timeoutMs = 12_000): Promise<Photo[]> {
  try {
    const c = new AbortController();
    const t = setTimeout(() => c.abort(), timeoutMs);
    const res = await fetch(url, {
      headers: { "User-Agent": "Mozilla/5.0 (compatible; radar-imobiliario/0.1)" },
      signal: c.signal,
    });
    clearTimeout(t);
    if (!res.ok) return [];
    return extractPhotos(await res.text(), url);
  } catch {
    return [];
  }
}

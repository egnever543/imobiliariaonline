// POST /api/videos/script  { listing_id }
// Lê o imóvel, pede à IA um roteiro de Reels (gancho, narração, cenas, preço,
// CTA), valida com zod e cria um video_job com status 'queued' — pronto para o
// worker renderizar. Protegido pela senha do painel (uso interno).

import { z } from "zod";
import { isAuthorized, unauthorized } from "@/lib/auth";
import { getServiceClient } from "@/lib/supabase/server";
import { llmComplete } from "@/lib/ingest/llm";

export const runtime = "nodejs";
export const maxDuration = 60;

const Shot = z.object({
  photo_index: z.number().int().min(0),
  label_kicker: z.string().max(24),
  label_text: z.string().max(60),
  trecho: z.string(),
});
const Script = z.object({
  hook: z.string(),
  narration: z.string(),
  shots: z.array(Shot).min(4).max(12),
  price_card: z.string(),
  cta: z.string(),
});

const SYSTEM = `Você é um roteirista de Reels imobiliários no Brasil. Recebe os dados de UM imóvel e devolve um roteiro curto para um vídeo vertical de ~25 a 30 segundos.

Regras:
- Responda APENAS com um objeto JSON válido, sem texto em volta e sem cercas de código.
- Tom de corretor de verdade, caloroso e direto, português do Brasil.
- NUNCA invente dados que não estão no imóvel (nada de "piscina" se não foi informado).
- "hook": frase de gancho curta (3 a 6 palavras). Ex.: "Imagina acordar aqui."
- "narration": texto corrido para ~25 s de narração. Escreva NÚMEROS POR EXTENSO para a voz não errar (ex.: "um milhão e trezentos mil reais", "três quartos", "cento e oitenta metros quadrados"). Termine EXATAMENTE com: "Quer agendar uma visita? Toque no botão e fale comigo no WhatsApp."
- "shots": de 4 a 9 cenas. Cada cena tem:
  - "photo_index": índice da foto (0 até N-1, onde N é o número de fotos disponíveis). Ordem sugerida: abertura (fachada) → externa/lazer → interna → quartos → vista/noite.
  - "label_kicker": rótulo curto em CAIXA ALTA (ex.: "LAZER", "INTERNA", "QUARTOS").
  - "label_text": título da cena (ex.: "Sala integrada", "Suíte com closet").
  - "trecho": o pedaço da narração que essa cena cobre (copie o trecho exato da narration).
- "price_card": o preço formatado curto (ex.: "R$ 1,3 mi" ou "R$ 850 mil").
- "cta": chamada final curta (ex.: "Agende sua visita").

Formato exato:
{"hook":string,"narration":string,"shots":[{"photo_index":number,"label_kicker":string,"label_text":string,"trecho":string}],"price_card":string,"cta":string}`;

function stripFences(s: string): string {
  return s.trim().replace(/^```(?:json)?/i, "").replace(/```$/, "").trim();
}

export async function POST(req: Request) {
  if (!isAuthorized(req)) return unauthorized();
  const b = await req.json().catch(() => ({}));
  const listingId = b?.listing_id as string | undefined;
  if (!listingId) return Response.json({ error: "Informe listing_id." }, { status: 400 });

  const db = getServiceClient();
  const { data: listing } = await db
    .from("listings")
    .select("id,title,type,price,area_total_m2,built_area_m2,bedrooms,suites,parking,neighborhood,description,photos")
    .eq("id", listingId).maybeSingle();
  if (!listing) return Response.json({ error: "Imóvel não encontrado." }, { status: 404 });

  const l = listing as Record<string, unknown>;
  const photos = Array.isArray(l.photos) ? (l.photos as { url: string }[]) : [];
  if (photos.length < 3) {
    return Response.json({ error: "Imóvel com poucas fotos (mín. 3). Rode o backfill de fotos primeiro." }, { status: 400 });
  }

  const resumo = {
    tipo: l.type, bairro: l.neighborhood, preco: l.price,
    area_terreno_m2: l.area_total_m2, area_construida_m2: l.built_area_m2,
    quartos: l.bedrooms, suites: l.suites, vagas: l.parking,
    descricao: typeof l.description === "string" ? (l.description as string).slice(0, 1500) : null,
    numero_de_fotos: photos.length,
  };

  const model = process.env.SCRIPT_MODEL || process.env.EXTRACTION_MODEL || "claude-opus-5";
  let parsed: z.infer<typeof Script>;
  let inputTokens = 0, outputTokens = 0;
  try {
    const r = await llmComplete({
      model, system: SYSTEM,
      user: `Dados do imóvel (use só o que está aqui):\n${JSON.stringify(resumo, null, 2)}\n\nHá ${photos.length} fotos (índices 0 a ${photos.length - 1}).`,
      maxTokens: 1500,
    });
    inputTokens = r.inputTokens; outputTokens = r.outputTokens;
    const json = JSON.parse(stripFences(r.text));
    // garante que os photo_index ficam no intervalo válido
    if (Array.isArray(json.shots)) {
      json.shots = json.shots.map((s: { photo_index?: number }) => ({ ...s, photo_index: Math.min(Math.max(Number(s.photo_index) || 0, 0), photos.length - 1) }));
    }
    parsed = Script.parse(json);
  } catch (e) {
    return Response.json({ error: "Falha ao gerar/validar o roteiro: " + (e as Error).message }, { status: 502 });
  }

  const { data: job, error } = await db.from("video_jobs").insert({
    user_id: b?.user_id ?? null,
    listing_id: listingId,
    status: "queued",
    script: parsed,
    photos_used: photos,
    cost_credits: 0,
  }).select("id,status").single();
  if (error) return Response.json({ error: error.message }, { status: 500 });

  return Response.json({ ok: true, job, script: parsed, tokens: { inputTokens, outputTokens } });
}

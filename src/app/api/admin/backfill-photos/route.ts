// POST /api/admin/backfill-photos  { offset?, batch? }
// Preenche a galeria `photos` dos imóveis já coletados (um lote por chamada).
// A tela /admin/fotos chama em sequência até terminar. Protegido pela senha do
// painel.

import { isAuthorized, unauthorized } from "@/lib/auth";
import { getServiceClient } from "@/lib/supabase/server";
import { fetchPhotos } from "@/lib/ingest/photos";

export const runtime = "nodejs";
export const maxDuration = 120;

export async function POST(req: Request) {
  if (!isAuthorized(req)) return unauthorized();
  const b = await req.json().catch(() => ({}));
  const offset = Math.max(0, Number(b?.offset) || 0);
  const batch = Math.min(Math.max(Number(b?.batch) || 25, 1), 50);

  const db = getServiceClient();
  const { data, error } = await db
    .from("listings")
    .select("id,source_url,photos")
    .order("first_seen_at", { ascending: false })
    .range(offset, offset + batch - 1);
  if (error) {
    return Response.json(
      { error: "Não consegui ler `photos` — rode a migração 0013_listing_photos.sql primeiro. (" + error.message + ")" },
      { status: 400 },
    );
  }

  const rows = (data ?? []) as { id: string; source_url: string | null; photos: unknown }[];
  let filled = 0;
  for (const r of rows) {
    const has = Array.isArray(r.photos) && r.photos.length > 0;
    if (has || !r.source_url) continue;
    const photos = await fetchPhotos(r.source_url);
    if (photos.length) {
      await db.from("listings").update({ photos }).eq("id", r.id);
      filled++;
    }
  }

  return Response.json({
    processed: rows.length,
    filled,
    next: offset + batch,
    done: rows.length < batch,
  });
}

// GET /api/videos — jobs de vídeo + imóveis candidatos (com fotos). Admin.

import { isAuthorized, unauthorized } from "@/lib/auth";
import { getServiceClient } from "@/lib/supabase/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!isAuthorized(req)) return unauthorized();
  const db = getServiceClient();

  const { data: jobsRaw } = await db
    .from("video_jobs")
    .select("id,status,script,output_url,thumb_url,duration_s,cost_credits,error,created_at,listing_id,listings(title,type,neighborhood)")
    .order("created_at", { ascending: false })
    .limit(50);
  const jobs = ((jobsRaw ?? []) as Record<string, unknown>[]).map((j) => {
    const lr = j.listings as Record<string, unknown> | Record<string, unknown>[] | null;
    const listing = Array.isArray(lr) ? lr[0] : lr;
    return { ...j, listings: undefined, listing };
  });

  // imóveis com galeria (candidatos a vídeo)
  const { data: listRaw } = await db
    .from("listings")
    .select("id,title,type,neighborhood,price,photos")
    .not("photos", "is", null)
    .order("first_seen_at", { ascending: false })
    .limit(300);
  const listings = ((listRaw ?? []) as Record<string, unknown>[])
    .map((r) => ({
      id: r.id, title: r.title, type: r.type, neighborhood: r.neighborhood, price: r.price,
      photo_count: Array.isArray(r.photos) ? r.photos.length : 0,
    }))
    .filter((r) => r.photo_count >= 3)
    .slice(0, 80);

  return Response.json({ jobs, listings });
}

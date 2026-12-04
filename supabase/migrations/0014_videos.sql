-- 0014_videos.sql — fila de vídeos (jobs) + voz na marca.
-- O app cria o job (roteiro pronto, status 'queued'); o worker no PC pega o
-- job, renderiza e sobe o MP4. Worker usa service-role (ignora RLS).

create table if not exists video_jobs (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid,                         -- dono (null = criado pelo admin)
  listing_id    uuid references listings(id) on delete set null,
  -- queued | scripting | rendering | done | failed
  status        text not null default 'queued',
  script        jsonb,                        -- roteiro gerado pela IA
  photos_used   jsonb not null default '[]'::jsonb,
  voice_id      text,                         -- voz da narração (ElevenLabs)
  output_url    text,                         -- vídeo final (storage)
  thumb_url     text,                         -- miniatura
  duration_s    numeric,
  cost_credits  numeric,                      -- custo (ElevenLabs + IA)
  error         text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);
create index if not exists idx_video_jobs_user   on video_jobs(user_id);
create index if not exists idx_video_jobs_status  on video_jobs(status, created_at);

alter table video_jobs enable row level security;
drop policy if exists "próprios vídeos" on video_jobs;
create policy "próprios vídeos" on video_jobs
  for select using (auth.uid() = user_id);

-- voz preferida na marca do cliente
alter table brand_kits add column if not exists voice_id text;

-- bucket PRIVADO para os vídeos (download por URL assinada)
insert into storage.buckets (id, name, public)
values ('videos', 'videos', false)
on conflict (id) do nothing;

notify pgrst, 'reload schema';

-- 0013_listing_photos.sql — galeria de fotos do anúncio (para gerar vídeo).
-- Hoje cada imóvel guarda só a foto principal (image_url). O vídeo precisa de
-- várias. `photos` é uma lista [{ url, order }] na ordem do site.
alter table listings add column if not exists photos jsonb not null default '[]'::jsonb;

notify pgrst, 'reload schema';

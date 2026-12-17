-- Run this in Supabase SQL Editor if you already ran schema.sql earlier,
-- so pad names preserve exact uppercase/lowercase characters (e.g. RAJ123).

ALTER TABLE public.pads DROP CONSTRAINT IF EXISTS pads_slug_format_chk;
ALTER TABLE public.pads
    ADD CONSTRAINT pads_slug_format_chk CHECK (
        char_length(slug) BETWEEN 1 AND 64
        AND slug ~ '^[A-Za-z0-9_-]+$'
    );

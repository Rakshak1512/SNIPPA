-- SNIPPA Supabase Schema, RLS Policies, Private Storage Bucket & 10-Minute Cleanup Cron
-- Run this script in the Supabase SQL Editor (Dashboard -> SQL Editor -> New query).

-- 1. Extensions
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS pg_cron WITH SCHEMA extensions;
CREATE EXTENSION IF NOT EXISTS pg_net WITH SCHEMA extensions;

-- 2. Tables
CREATE TABLE IF NOT EXISTS public.pads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug text NOT NULL UNIQUE,
    content text NOT NULL DEFAULT '',
    version integer NOT NULL DEFAULT 1,
    password_hash text NULL,
    pw_version integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    CONSTRAINT pads_slug_format_chk CHECK (
        char_length(slug) BETWEEN 1 AND 64
        AND slug ~ '^[A-Za-z0-9_-]+$'
    ),
    CONSTRAINT pads_version_chk CHECK (version >= 1),
    CONSTRAINT pads_pw_version_chk CHECK (pw_version >= 0),
    CONSTRAINT pads_expiry_after_creation_chk CHECK (expires_at > created_at)
);

CREATE TABLE IF NOT EXISTS public.pad_files (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pad_id uuid NOT NULL REFERENCES public.pads(id) ON DELETE CASCADE,
    storage_path text NOT NULL UNIQUE,
    original_filename text NOT NULL,
    mime_type text NOT NULL,
    is_image boolean NOT NULL DEFAULT false,
    is_compressed boolean NOT NULL DEFAULT false,
    original_size bigint NOT NULL,
    stored_size bigint NOT NULL,
    sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    CONSTRAINT pad_files_original_size_chk CHECK (original_size >= 0 AND original_size <= 10485760),
    CONSTRAINT pad_files_stored_size_chk CHECK (stored_size >= 0 AND stored_size <= 10485760),
    CONSTRAINT pad_files_filename_len_chk CHECK (char_length(original_filename) BETWEEN 1 AND 255),
    CONSTRAINT pad_files_expiry_after_creation_chk CHECK (expires_at > created_at)
);

CREATE TABLE IF NOT EXISTS public.pending_storage_deletions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    storage_path text NOT NULL UNIQUE,
    retry_count integer NOT NULL DEFAULT 0,
    last_error text NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    next_retry_at timestamptz NOT NULL DEFAULT now()
);

-- 3. Indexes for performance and expiry cleanup
CREATE INDEX IF NOT EXISTS idx_pads_slug_expires
    ON public.pads (slug, expires_at);

CREATE INDEX IF NOT EXISTS idx_pads_expires_at
    ON public.pads (expires_at);

CREATE INDEX IF NOT EXISTS idx_pad_files_pad_id_created
    ON public.pad_files (pad_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_pad_files_expires_at
    ON public.pad_files (expires_at);

CREATE INDEX IF NOT EXISTS idx_pending_deletions_next_retry
    ON public.pending_storage_deletions (next_retry_at);

-- 4. Immutability & timestamp guard triggers
-- Ensures editing a pad never extends its 24-hour expires_at value.
CREATE OR REPLACE FUNCTION public.enforce_pad_immutability()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.created_at := OLD.created_at;
    NEW.expires_at := OLD.expires_at;
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_pads_immutability ON public.pads;
CREATE TRIGGER trg_pads_immutability
    BEFORE UPDATE ON public.pads
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_pad_immutability();

-- 5. Row Level Security (RLS)
-- Backend uses the Supabase service_role key exclusively; direct anon/authenticated access is denied.
ALTER TABLE public.pads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pad_files ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pending_storage_deletions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Deny direct access to pads" ON public.pads;
CREATE POLICY "Deny direct access to pads"
    ON public.pads
    AS RESTRICTIVE
    FOR ALL
    TO anon, authenticated
    USING (false)
    WITH CHECK (false);

DROP POLICY IF EXISTS "Deny direct access to pad_files" ON public.pad_files;
CREATE POLICY "Deny direct access to pad_files"
    ON public.pad_files
    AS RESTRICTIVE
    FOR ALL
    TO anon, authenticated
    USING (false)
    WITH CHECK (false);

DROP POLICY IF EXISTS "Deny direct access to pending_storage_deletions" ON public.pending_storage_deletions;
CREATE POLICY "Deny direct access to pending_storage_deletions"
    ON public.pending_storage_deletions
    AS RESTRICTIVE
    FOR ALL
    TO anon, authenticated
    USING (false)
    WITH CHECK (false);

-- 6. Private Storage Bucket Setup
INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('snippa-files', 'snippa-files', false, 10485760)
ON CONFLICT (id) DO UPDATE
SET public = false,
    file_size_limit = 10485760;

-- Deny all direct client access to objects in snippa-files
DROP POLICY IF EXISTS "Deny direct storage access for snippa-files" ON storage.objects;
CREATE POLICY "Deny direct storage access for snippa-files"
    ON storage.objects
    AS RESTRICTIVE
    FOR ALL
    TO anon, authenticated
    USING (bucket_id <> 'snippa-files')
    WITH CHECK (bucket_id <> 'snippa-files');

-- 7. Scheduled Cleanup Job (every 10 minutes via pg_cron + pg_net)
-- Replace <BACKEND_BASE_URL> and <CLEANUP_SECRET> before running,
-- or store them in Supabase Vault (recommended for production).
--
-- Example using Supabase Vault:
--   SELECT vault.create_secret('https://your-backend.onrender.com/api/internal/cleanup', 'snippa_cleanup_url');
--   SELECT vault.create_secret('your-cleanup-secret', 'snippa_cleanup_secret');

CREATE OR REPLACE FUNCTION public.trigger_snippa_cleanup()
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions
AS $$
DECLARE
    cleanup_url text;
    cleanup_secret text;
BEGIN
    BEGIN
        SELECT decrypted_secret INTO cleanup_url
        FROM vault.decrypted_secrets
        WHERE name = 'snippa_cleanup_url'
        LIMIT 1;

        SELECT decrypted_secret INTO cleanup_secret
        FROM vault.decrypted_secrets
        WHERE name = 'snippa_cleanup_secret'
        LIMIT 1;
    EXCEPTION
        WHEN undefined_table THEN
            cleanup_url := NULL;
            cleanup_secret := NULL;
    END;

    IF cleanup_url IS NOT NULL AND cleanup_secret IS NOT NULL THEN
        PERFORM net.http_post(
            url := cleanup_url,
            headers := jsonb_build_object(
                'Content-Type', 'application/json',
                'X-Cleanup-Secret', cleanup_secret
            ),
            body := '{"source":"pg_cron"}'::jsonb,
            timeout_milliseconds := 60000
        );
        RETURN;
    END IF;

    INSERT INTO public.pending_storage_deletions (storage_path, retry_count, last_error, next_retry_at)
    SELECT pf.storage_path, 0, 'Queued by pg_cron DB fallback', now()
    FROM public.pad_files pf
    LEFT JOIN public.pads p ON p.id = pf.pad_id
    WHERE pf.expires_at <= now() OR p.expires_at <= now()
    ON CONFLICT (storage_path) DO NOTHING;

    DELETE FROM public.pad_files
    WHERE expires_at <= now();

    DELETE FROM public.pads
    WHERE expires_at <= now();
END;
$$;

-- Unschedule existing job if re-running schema.sql
DO $$
BEGIN
    PERFORM cron.unschedule('snippa-cleanup-every-10m');
EXCEPTION
    WHEN OTHERS THEN NULL;
END;
$$;

SELECT cron.schedule(
    'snippa-cleanup-every-10m',
    '*/10 * * * *',
    $$SELECT public.trigger_snippa_cleanup();$$
);

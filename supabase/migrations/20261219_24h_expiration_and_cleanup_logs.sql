-- SNIPPA Complete 24-Hour Expiration & Cleanup Logging Migration
-- Idempotent migration: safe to run on existing SNIPPA Supabase database.
-- Preserves all existing data; assigns safe 24h expiration timestamps to any legacy rows missing expires_at.

-- 1. Ensure 24-hour expires_at exists on all Drive tables
ALTER TABLE public.folders
    ADD COLUMN IF NOT EXISTS expires_at timestamptz NULL;

ALTER TABLE public.files
    ADD COLUMN IF NOT EXISTS expires_at timestamptz NULL;

ALTER TABLE public.text_snippets
    ADD COLUMN IF NOT EXISTS expires_at timestamptz NULL;

ALTER TABLE public.shared_links
    ADD COLUMN IF NOT EXISTS expires_at timestamptz NULL;

-- Safe backfill for any existing rows without expires_at (preserve existing data)
UPDATE public.folders
SET expires_at = COALESCE(created_at, now()) + interval '24 hours'
WHERE expires_at IS NULL;

UPDATE public.files
SET expires_at = COALESCE(created_at, now()) + interval '24 hours'
WHERE expires_at IS NULL;

UPDATE public.text_snippets
SET expires_at = COALESCE(created_at, now()) + interval '24 hours'
WHERE expires_at IS NULL;

UPDATE public.shared_links
SET expires_at = COALESCE(created_at, now()) + interval '24 hours'
WHERE expires_at IS NULL;

-- Set defaults and NOT NULL constraints so every new item gets created_at + 24h
ALTER TABLE public.folders
    ALTER COLUMN expires_at SET DEFAULT (now() + interval '24 hours'),
    ALTER COLUMN expires_at SET NOT NULL;

ALTER TABLE public.files
    ALTER COLUMN expires_at SET DEFAULT (now() + interval '24 hours'),
    ALTER COLUMN expires_at SET NOT NULL;

ALTER TABLE public.text_snippets
    ALTER COLUMN expires_at SET DEFAULT (now() + interval '24 hours'),
    ALTER COLUMN expires_at SET NOT NULL;

ALTER TABLE public.shared_links
    ALTER COLUMN expires_at SET DEFAULT (now() + interval '24 hours'),
    ALTER COLUMN expires_at SET NOT NULL;

-- Indexes for fast expiration queries
CREATE INDEX IF NOT EXISTS idx_folders_expires_at
    ON public.folders (expires_at);

CREATE INDEX IF NOT EXISTS idx_files_expires_at
    ON public.files (expires_at);

CREATE INDEX IF NOT EXISTS idx_text_snippets_expires_at
    ON public.text_snippets (expires_at);

CREATE INDEX IF NOT EXISTS idx_shared_links_expires_at
    ON public.shared_links (expires_at);

-- 2. Enforce immutable created_at & expires_at on updates (editing never extends 24h timer)
CREATE OR REPLACE FUNCTION public.enforce_item_expiry_immutability()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.created_at := OLD.created_at;
    NEW.expires_at := OLD.expires_at;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_folders_expiry_immutability ON public.folders;
CREATE TRIGGER trg_folders_expiry_immutability
    BEFORE UPDATE ON public.folders
    FOR EACH ROW EXECUTE FUNCTION public.enforce_item_expiry_immutability();

DROP TRIGGER IF EXISTS trg_files_expiry_immutability ON public.files;
CREATE TRIGGER trg_files_expiry_immutability
    BEFORE UPDATE ON public.files
    FOR EACH ROW EXECUTE FUNCTION public.enforce_item_expiry_immutability();

DROP TRIGGER IF EXISTS trg_text_snippets_expiry_immutability ON public.text_snippets;
CREATE TRIGGER trg_text_snippets_expiry_immutability
    BEFORE UPDATE ON public.text_snippets
    FOR EACH ROW EXECUTE FUNCTION public.enforce_item_expiry_immutability();

DROP TRIGGER IF EXISTS trg_shared_links_expiry_immutability ON public.shared_links;
CREATE TRIGGER trg_shared_links_expiry_immutability
    BEFORE UPDATE ON public.shared_links
    FOR EACH ROW EXECUTE FUNCTION public.enforce_item_expiry_immutability();

-- 3. Secure Cleanup Logging Table (never logs content, passwords, hashes, or tokens)
CREATE TABLE IF NOT EXISTS public.cleanup_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id uuid NULL,
    item_type text NOT NULL,
    expires_at timestamptz NULL,
    executed_at timestamptz NOT NULL DEFAULT now(),
    storage_status text NOT NULL,
    db_status text NOT NULL,
    failure_reason text NULL,
    retry_count integer NOT NULL DEFAULT 0,
    CONSTRAINT cleanup_logs_item_type_chk CHECK (
        item_type IN ('pad', 'pad_file', 'file', 'folder', 'text_snippet', 'shared_link', 'orphan_storage')
    ),
    CONSTRAINT cleanup_logs_storage_status_chk CHECK (
        storage_status IN ('deleted', 'missing', 'none', 'failed')
    ),
    CONSTRAINT cleanup_logs_db_status_chk CHECK (
        db_status IN ('deleted', 'preserved_for_retry', 'failed', 'none')
    )
);

CREATE INDEX IF NOT EXISTS idx_cleanup_logs_executed_at
    ON public.cleanup_logs (executed_at DESC);

CREATE INDEX IF NOT EXISTS idx_cleanup_logs_statuses
    ON public.cleanup_logs (storage_status, db_status, executed_at DESC);

ALTER TABLE public.cleanup_logs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Deny direct access to cleanup_logs" ON public.cleanup_logs;
CREATE POLICY "Deny direct access to cleanup_logs"
    ON public.cleanup_logs
    AS RESTRICTIVE
    FOR ALL
    TO anon, authenticated
    USING (false)
    WITH CHECK (false);

-- 4. Update scheduled cleanup function with advisory lock & 5-minute pg_cron schedule
CREATE OR REPLACE FUNCTION public.trigger_snippa_cleanup()
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions
AS $$
DECLARE
    cleanup_url text;
    cleanup_secret text;
    lock_acquired boolean;
BEGIN
    lock_acquired := pg_try_advisory_lock(73829104);
    IF NOT lock_acquired THEN
        RETURN;
    END IF;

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
        PERFORM pg_advisory_unlock(73829104);
        RETURN;
    END IF;

    -- DB fallback when Vault HTTP URL is not configured:
    -- Queue expired Storage paths first, then purge expired DB rows.
    INSERT INTO public.pending_storage_deletions (storage_path, retry_count, last_error, next_retry_at)
    SELECT pf.storage_path, 0, 'Queued by pg_cron DB fallback', now()
    FROM public.pad_files pf
    LEFT JOIN public.pads p ON p.id = pf.pad_id
    WHERE pf.expires_at <= now() OR p.expires_at <= now()
    ON CONFLICT (storage_path) DO NOTHING;

    INSERT INTO public.pending_storage_deletions (storage_path, retry_count, last_error, next_retry_at)
    SELECT f.storage_path, 0, 'Queued by pg_cron DB fallback', now()
    FROM public.files f
    WHERE f.expires_at <= now()
    ON CONFLICT (storage_path) DO NOTHING;

    DELETE FROM public.shared_links WHERE expires_at <= now();
    DELETE FROM public.text_snippets WHERE expires_at <= now();
    DELETE FROM public.files WHERE expires_at <= now();
    DELETE FROM public.folders WHERE expires_at <= now();
    DELETE FROM public.pad_files WHERE expires_at <= now();
    DELETE FROM public.pads WHERE expires_at <= now();

    PERFORM pg_advisory_unlock(73829104);
EXCEPTION
    WHEN OTHERS THEN
        PERFORM pg_advisory_unlock(73829104);
        RAISE;
END;
$$;

DO $$
BEGIN
    PERFORM cron.unschedule('snippa-cleanup-every-10m');
EXCEPTION
    WHEN OTHERS THEN NULL;
END;
$$;

DO $$
BEGIN
    PERFORM cron.unschedule('snippa-cleanup-every-5m');
EXCEPTION
    WHEN OTHERS THEN NULL;
END;
$$;

SELECT cron.schedule(
    'snippa-cleanup-every-5m',
    '*/5 * * * *',
    $$SELECT public.trigger_snippa_cleanup();$$
);

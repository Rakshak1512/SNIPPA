-- Ensure pg_cron cleans expired DB rows and queues their Storage paths even before Vault URLs are configured,
-- and calls the backend Storage cleanup endpoint via pg_net once Vault secrets are present.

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

    -- Fallback when backend URL is not yet in Vault (e.g., local dev):
    -- Queue expired file Storage paths for retry and purge expired DB rows immediately.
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

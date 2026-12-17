-- SNIPPA Profiles & User-Scoped Storage Structure Migration
-- Adds public.profiles with auto-creation trigger on auth.users,
-- updates storage.objects RLS for snippa-files/{user_id}/{category}/...,
-- and ensures snippa-files bucket is private with 50 MB per-file limit.

-- 1. Profiles table
CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email text NOT NULL,
    full_name text NULL,
    storage_quota_bytes bigint NOT NULL DEFAULT 1073741824,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_profiles_email
    ON public.profiles (email);

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users manage own profile" ON public.profiles;
CREATE POLICY "Users manage own profile"
    ON public.profiles
    FOR ALL
    TO authenticated
    USING (auth.uid() = id)
    WITH CHECK (auth.uid() = id);

-- Automatically provision profile row when a Supabase Auth user signs up
CREATE OR REPLACE FUNCTION public.handle_new_user_profile()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, email)
    VALUES (NEW.id, COALESCE(NEW.email, ''))
    ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_auth_user_created_profile ON auth.users;
CREATE TRIGGER trg_auth_user_created_profile
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user_profile();

-- Backfill any existing auth.users into public.profiles
INSERT INTO public.profiles (id, email)
SELECT id, COALESCE(email, '')
FROM auth.users
ON CONFLICT (id) DO NOTHING;

-- 2. Private Storage Bucket (50 MB per-file limit) & {user_id}/{category}/... RLS policies
INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('snippa-files', 'snippa-files', false, 52428800)
ON CONFLICT (id) DO UPDATE
SET public = false,
    file_size_limit = 52428800;

DROP POLICY IF EXISTS "Restrict authenticated storage access to own user folder" ON storage.objects;
DROP POLICY IF EXISTS "Authenticated users read own snippa-files objects" ON storage.objects;
DROP POLICY IF EXISTS "Authenticated users upload own snippa-files objects" ON storage.objects;
DROP POLICY IF EXISTS "Authenticated users update own snippa-files objects" ON storage.objects;
DROP POLICY IF EXISTS "Authenticated users delete own snippa-files objects" ON storage.objects;

CREATE POLICY "Restrict authenticated storage access to own user folder"
    ON storage.objects
    AS RESTRICTIVE
    FOR ALL
    TO authenticated
    USING (
        bucket_id <> 'snippa-files'
        OR (
            (storage.foldername(name))[1] = auth.uid()::text
            AND (storage.foldername(name))[2] IN (
                'images', 'documents', 'videos', 'audio', 'archives', 'other'
            )
        )
    )
    WITH CHECK (
        bucket_id <> 'snippa-files'
        OR (
            (storage.foldername(name))[1] = auth.uid()::text
            AND (storage.foldername(name))[2] IN (
                'images', 'documents', 'videos', 'audio', 'archives', 'other'
            )
        )
    );

CREATE POLICY "Authenticated users read own snippa-files objects"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = auth.uid()::text
    );

CREATE POLICY "Authenticated users upload own snippa-files objects"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = auth.uid()::text
    );

CREATE POLICY "Authenticated users update own snippa-files objects"
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = auth.uid()::text
    )
    WITH CHECK (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = auth.uid()::text
    );

CREATE POLICY "Authenticated users delete own snippa-files objects"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = auth.uid()::text
    );

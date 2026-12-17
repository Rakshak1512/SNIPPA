-- SNIPPA Drive & Storage Integration Migration
-- Run in Supabase SQL Editor (idempotent: safe to run on existing SNIPPA database).

-- 1. Tables
CREATE TABLE IF NOT EXISTS public.folders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    parent_id uuid NULL REFERENCES public.folders(id) ON DELETE CASCADE,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT folders_name_len_chk CHECK (char_length(trim(name)) BETWEEN 1 AND 120)
);

CREATE TABLE IF NOT EXISTS public.files (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    folder_id uuid NULL REFERENCES public.folders(id) ON DELETE CASCADE,
    file_name text NOT NULL,
    mime_type text NOT NULL,
    category text NOT NULL,
    file_size bigint NOT NULL,
    storage_path text NOT NULL UNIQUE,
    sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT files_name_len_chk CHECK (char_length(trim(file_name)) BETWEEN 1 AND 255),
    CONSTRAINT files_size_chk CHECK (file_size >= 0 AND file_size <= 52428800),
    CONSTRAINT files_category_chk CHECK (
        category IN (
            'image',
            'document',
            'spreadsheet',
            'presentation',
            'video',
            'audio',
            'archive',
            'data'
        )
    )
);

CREATE TABLE IF NOT EXISTS public.text_snippets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    folder_id uuid NULL REFERENCES public.folders(id) ON DELETE CASCADE,
    title text NOT NULL,
    content text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT text_snippets_title_len_chk CHECK (char_length(trim(title)) BETWEEN 1 AND 160)
);

CREATE TABLE IF NOT EXISTS public.shared_links (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    token text NOT NULL UNIQUE,
    resource_type text NOT NULL,
    file_id uuid NULL REFERENCES public.files(id) ON DELETE CASCADE,
    folder_id uuid NULL REFERENCES public.folders(id) ON DELETE CASCADE,
    snippet_id uuid NULL REFERENCES public.text_snippets(id) ON DELETE CASCADE,
    password_hash text NULL,
    expires_at timestamptz NULL,
    revoked_at timestamptz NULL,
    access_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT shared_links_resource_type_chk CHECK (
        resource_type IN ('file', 'folder', 'snippet')
    ),
    CONSTRAINT shared_links_target_chk CHECK (
        (resource_type = 'file' AND file_id IS NOT NULL AND folder_id IS NULL AND snippet_id IS NULL)
        OR (resource_type = 'folder' AND folder_id IS NOT NULL AND file_id IS NULL AND snippet_id IS NULL)
        OR (resource_type = 'snippet' AND snippet_id IS NOT NULL AND file_id IS NULL AND folder_id IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS public.file_activity (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid NULL,
    resource_name text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 2. Indexes & Duplicate Prevention
CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_unique_root
    ON public.folders (user_id, lower(name))
    WHERE parent_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_unique_child
    ON public.folders (user_id, parent_id, lower(name))
    WHERE parent_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_folders_user_parent
    ON public.folders (user_id, parent_id, name);

CREATE UNIQUE INDEX IF NOT EXISTS idx_files_unique_root
    ON public.files (user_id, lower(file_name))
    WHERE folder_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_files_unique_folder
    ON public.files (user_id, folder_id, lower(file_name))
    WHERE folder_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_files_user_folder_created
    ON public.files (user_id, folder_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_files_user_category_created
    ON public.files (user_id, category, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_text_snippets_user_folder_updated
    ON public.text_snippets (user_id, folder_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_shared_links_user_created
    ON public.shared_links (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_shared_links_token
    ON public.shared_links (token);

CREATE INDEX IF NOT EXISTS idx_file_activity_user_created
    ON public.file_activity (user_id, created_at DESC);

-- 3. Auto-update updated_at trigger
CREATE OR REPLACE FUNCTION public.touch_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_folders_updated_at ON public.folders;
CREATE TRIGGER trg_folders_updated_at
    BEFORE UPDATE ON public.folders
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_files_updated_at ON public.files;
CREATE TRIGGER trg_files_updated_at
    BEFORE UPDATE ON public.files
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

DROP TRIGGER IF EXISTS trg_text_snippets_updated_at ON public.text_snippets;
CREATE TRIGGER trg_text_snippets_updated_at
    BEFORE UPDATE ON public.text_snippets
    FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- 4. Row Level Security (strict user isolation)
ALTER TABLE public.folders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.files ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.text_snippets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.shared_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.file_activity ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users manage own folders" ON public.folders;
CREATE POLICY "Users manage own folders"
    ON public.folders
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users manage own files" ON public.files;
CREATE POLICY "Users manage own files"
    ON public.files
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users manage own text_snippets" ON public.text_snippets;
CREATE POLICY "Users manage own text_snippets"
    ON public.text_snippets
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users manage own shared_links" ON public.shared_links;
CREATE POLICY "Users manage own shared_links"
    ON public.shared_links
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "Users read and insert own file_activity" ON public.file_activity;
CREATE POLICY "Users read and insert own file_activity"
    ON public.file_activity
    FOR ALL
    TO authenticated
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- 5. Private Storage Bucket (50 MB per-file limit) & User-Scoped Storage Policies
INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('snippa-files', 'snippa-files', false, 52428800)
ON CONFLICT (id) DO UPDATE
SET public = false,
    file_size_limit = 52428800;

DROP POLICY IF EXISTS "Deny direct storage access for snippa-files" ON storage.objects;

DROP POLICY IF EXISTS "Deny anon storage access for snippa-files" ON storage.objects;
CREATE POLICY "Deny anon storage access for snippa-files"
    ON storage.objects
    AS RESTRICTIVE
    FOR ALL
    TO anon
    USING (bucket_id <> 'snippa-files')
    WITH CHECK (bucket_id <> 'snippa-files');

DROP POLICY IF EXISTS "Restrict authenticated storage access to own user folder" ON storage.objects;
CREATE POLICY "Restrict authenticated storage access to own user folder"
    ON storage.objects
    AS RESTRICTIVE
    FOR ALL
    TO authenticated
    USING (
        bucket_id <> 'snippa-files'
        OR (
            (storage.foldername(name))[1] = 'users'
            AND (storage.foldername(name))[2] = auth.uid()::text
        )
    )
    WITH CHECK (
        bucket_id <> 'snippa-files'
        OR (
            (storage.foldername(name))[1] = 'users'
            AND (storage.foldername(name))[2] = auth.uid()::text
        )
    );

DROP POLICY IF EXISTS "Authenticated users read own snippa-files objects" ON storage.objects;
CREATE POLICY "Authenticated users read own snippa-files objects"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = 'users'
        AND (storage.foldername(name))[2] = auth.uid()::text
    );

DROP POLICY IF EXISTS "Authenticated users upload own snippa-files objects" ON storage.objects;
CREATE POLICY "Authenticated users upload own snippa-files objects"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = 'users'
        AND (storage.foldername(name))[2] = auth.uid()::text
    );

DROP POLICY IF EXISTS "Authenticated users update own snippa-files objects" ON storage.objects;
CREATE POLICY "Authenticated users update own snippa-files objects"
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = 'users'
        AND (storage.foldername(name))[2] = auth.uid()::text
    )
    WITH CHECK (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = 'users'
        AND (storage.foldername(name))[2] = auth.uid()::text
    );

DROP POLICY IF EXISTS "Authenticated users delete own snippa-files objects" ON storage.objects;
CREATE POLICY "Authenticated users delete own snippa-files objects"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'snippa-files'
        AND (storage.foldername(name))[1] = 'users'
        AND (storage.foldername(name))[2] = auth.uid()::text
    );

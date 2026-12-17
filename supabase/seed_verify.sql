-- Verification queries for Supabase SQL Editor after running schema.sql and migrations/20261217_drive_storage.sql

-- 1. Confirm all tables & RLS enabled
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
    'pads',
    'pad_files',
    'pending_storage_deletions',
    'profiles',
    'folders',
    'files',
    'text_snippets',
    'shared_links',
    'file_activity'
  )
ORDER BY tablename;

-- 2. Confirm indexes exist
SELECT indexname, tablename
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN (
    'pads',
    'pad_files',
    'pending_storage_deletions',
    'profiles',
    'folders',
    'files',
    'text_snippets',
    'shared_links',
    'file_activity'
  )
ORDER BY tablename, indexname;

-- 3. Confirm private storage bucket exists with 50 MB limit
SELECT id, name, public, file_size_limit
FROM storage.buckets
WHERE id = 'snippa-files';

-- 4. Confirm pg_cron job is scheduled
SELECT jobid, jobname, schedule, command, active
FROM cron.job
WHERE jobname = 'snippa-cleanup-every-10m';

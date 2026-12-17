import { createClient } from '@supabase/supabase-js';

export const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL || '').trim();
export const SUPABASE_ANON_KEY = (import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim();
export const SUPABASE_BUCKET =
  (import.meta.env.VITE_SUPABASE_STORAGE_BUCKET || 'snippa-files').trim() || 'snippa-files';

export const isSupabaseDirectConfigured = Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);

export const supabase = isSupabaseDirectConfigured
  ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
      auth: {
        persistSession: false,
        autoRefreshToken: false,
      },
    })
  : null;

export async function syncSupabaseSession(session) {
  if (!supabase) return false;
  if (!session?.access_token || !session?.refresh_token) {
    await supabase.auth.signOut().catch(() => {});
    return false;
  }
  const { error } = await supabase.auth.setSession({
    access_token: session.access_token,
    refresh_token: session.refresh_token,
  });
  if (error) {
    console.error('Supabase session sync failed:', error);
    return false;
  }
  return true;
}

export async function uploadToSupabaseBucket(storagePath, file, contentType) {
  if (!supabase) {
    throw new Error(
      'Supabase client is not configured (missing VITE_SUPABASE_URL or VITE_SUPABASE_ANON_KEY).'
    );
  }
  const { data, error } = await supabase.storage
    .from(SUPABASE_BUCKET)
    .upload(storagePath, file, {
      contentType: contentType || file?.type || 'application/octet-stream',
      upsert: false,
    });

  if (error) {
    console.error('Supabase upload failed:', error);
    throw error;
  }

  console.log('Uploaded object:', data);
  return data;
}

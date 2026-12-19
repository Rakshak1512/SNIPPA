import { API_BASE_URL, ApiError, resolveApiUrl } from './api.js';
import {
  isSupabaseDirectConfigured,
  supabase,
  SUPABASE_BUCKET,
  syncSupabaseSession,
  uploadToSupabaseBucket,
} from './supabaseClient.js';

const AUTH_STORAGE_KEY = 'snippa-auth-session';

export const DRIVE_MAX_FILE_BYTES = 50 * 1024 * 1024;

export const DRIVE_ALLOWED_ACCEPT = [
  '.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.avif', '.heic',
  '.pdf', '.doc', '.docx', '.txt', '.md', '.rtf',
  '.xls', '.xlsx', '.csv',
  '.ppt', '.pptx',
  '.mp4', '.webm', '.mov', '.avi', '.mkv',
  '.mp3', '.wav', '.ogg', '.m4a',
  '.zip', '.7z', '.rar', '.tar', '.gz',
  '.json', '.xml',
].join(',');

export function getStoredSession() {
  try {
    const raw = localStorage.getItem(AUTH_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setStoredSession(session) {
  try {
    if (session) {
      localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session));
    } else {
      localStorage.removeItem(AUTH_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors
  }
  window.dispatchEvent(new Event('snippa-auth-change'));
}

async function rawRequest(path, { method = 'GET', body, token } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const res = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (res.status === 204) return null;
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json() : null;
  if (!res.ok) {
    const msg =
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || `Request failed (${res.status})`;
    throw new ApiError(msg, res.status, data?.detail);
  }
  return data;
}

async function ensureValidAccessToken() {
  const session = getStoredSession();
  if (!session?.access_token) {
    throw new ApiError('Please sign in to continue.', 401);
  }
  const nowSec = Math.floor(Date.now() / 1000);
  if (session.expires_at && session.expires_at - 30 <= nowSec && session.refresh_token) {
    try {
      const refreshed = await rawRequest('/api/auth/refresh', {
        method: 'POST',
        body: { refresh_token: session.refresh_token },
      });
      setStoredSession(refreshed);
      return refreshed.access_token;
    } catch {
      setStoredSession(null);
      throw new ApiError('Session expired. Please sign in again.', 401);
    }
  }
  return session.access_token;
}

async function authRequest(path, options = {}) {
  const token = await ensureValidAccessToken();
  try {
    return await rawRequest(path, { ...options, token });
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      const session = getStoredSession();
      if (session?.refresh_token) {
        try {
          const refreshed = await rawRequest('/api/auth/refresh', {
            method: 'POST',
            body: { refresh_token: session.refresh_token },
          });
          setStoredSession(refreshed);
          return await rawRequest(path, { ...options, token: refreshed.access_token });
        } catch {
          setStoredSession(null);
        }
      }
    }
    throw err;
  }
}

export const authApi = {
  signup: async (email, password) => {
    const res = await rawRequest('/api/auth/signup', {
      method: 'POST',
      body: { email, password },
    });
    if (res.access_token) {
      setStoredSession(res);
      await syncSupabaseSession(res);
    }
    return res;
  },
  login: async (email, password) => {
    const res = await rawRequest('/api/auth/login', {
      method: 'POST',
      body: { email, password },
    });
    if (res.access_token) {
      setStoredSession(res);
      await syncSupabaseSession(res);
    }
    return res;
  },
  me: () => authRequest('/api/auth/me'),
  logout: () => {
    setStoredSession(null);
    syncSupabaseSession(null);
  },
};

export const driveApi = {
  overview: () => authRequest('/api/drive/overview'),
  listFolders: ({ parentId = null, allFolders = false } = {}) => {
    const params = new URLSearchParams();
    if (allFolders) params.set('all_folders', 'true');
    else if (parentId) params.set('parent_id', parentId);
    const qs = params.toString();
    return authRequest(`/api/drive/folders${qs ? `?${qs}` : ''}`);
  },
  createFolder: (name, parentId = null) =>
    authRequest('/api/drive/folders', {
      method: 'POST',
      body: { name, parent_id: parentId },
    }),
  renameFolder: (folderId, name) =>
    authRequest(`/api/drive/folders/${encodeURIComponent(folderId)}`, {
      method: 'PATCH',
      body: { name },
    }),
  deleteFolder: (folderId) =>
    authRequest(`/api/drive/folders/${encodeURIComponent(folderId)}`, {
      method: 'DELETE',
    }),
  downloadFolderZip: async (folderId, folderName) => {
    const token = await ensureValidAccessToken();
    const res = await fetch(
      `${API_BASE_URL}/api/drive/folders/${encodeURIComponent(folderId)}/download-zip`,
      { headers: { Authorization: `Bearer ${token}` } }
    );
    if (!res.ok) {
      throw new ApiError('Failed to download folder ZIP.', res.status);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${folderName || 'folder'}.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
  listFiles: ({
    folderId = null,
    scope = 'folder',
    category = '',
    search = '',
    sortBy = 'created_at',
    sortDir = 'desc',
    limit = 24,
    offset = 0,
  } = {}) => {
    const params = new URLSearchParams({
      scope,
      sort_by: sortBy,
      sort_dir: sortDir,
      limit: String(limit),
      offset: String(offset),
    });
    if (folderId) params.set('folder_id', folderId);
    if (category) params.set('category', category);
    if (search.trim()) params.set('search', search.trim());
    return authRequest(`/api/drive/files?${params.toString()}`);
  },
  uploadFileWithProgress: async (file, { folderId = null, relativePath = null, onDuplicate = 'reject' }, onProgress) => {
    if (file.size > DRIVE_MAX_FILE_BYTES) {
      throw new ApiError(`"${file.name}" exceeds the 50 MB per-file limit.`, 413);
    }
    const token = await ensureValidAccessToken();
    const session = getStoredSession();
    if (!session?.access_token) {
      throw new ApiError('Authentication required before uploading to Supabase Storage.', 401);
    }
    onProgress?.(10);

    const prep = await rawRequest('/api/drive/files/prepare', {
      method: 'POST',
      token,
      body: {
        file_name: file.name,
        file_size: file.size,
        mime_type: file.type || 'application/octet-stream',
        folder_id: folderId,
        relative_path: relativePath,
        on_duplicate: onDuplicate,
      },
    });
    onProgress?.(25);

    let sha256 = null;
    if (globalThis.crypto?.subtle && typeof file.arrayBuffer === 'function') {
      try {
        const buf = await file.arrayBuffer();
        const digest = await globalThis.crypto.subtle.digest('SHA-256', buf);
        sha256 = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
      } catch {
        sha256 = null;
      }
    }

    let uploadedViaSdk = false;
    if (isSupabaseDirectConfigured && supabase) {
      await syncSupabaseSession(session);
      try {
        await uploadToSupabaseBucket(prep.storage_path, file, prep.safe_mime);
        uploadedViaSdk = true;
        onProgress?.(85);
      } catch (err) {
        throw new ApiError(
          err?.message || 'Supabase Storage upload failed.',
          Number(err?.statusCode) || 400
        );
      }
    } else if (prep.signed_upload_url) {
      await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('PUT', prep.signed_upload_url);
        xhr.timeout = 90000;
        xhr.setRequestHeader('Content-Type', prep.safe_mime || 'application/octet-stream');
        xhr.upload.onprogress = (evt) => {
          if (evt.lengthComputable && onProgress) {
            onProgress(25 + Math.round((evt.loaded / evt.total) * 60));
          }
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) resolve();
          else reject(new ApiError(`Supabase Storage upload failed (${xhr.status}).`, xhr.status));
        };
        xhr.ontimeout = () => reject(new ApiError('Supabase Storage upload timed out.', 0));
        xhr.onerror = () => reject(new ApiError('Network error while uploading to Supabase Storage.', 0));
        xhr.send(file);
      });
      onProgress?.(85);
    } else {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', `${API_BASE_URL}/api/drive/files`);
        xhr.setRequestHeader('Authorization', `Bearer ${token}`);
        xhr.upload.onprogress = (evt) => {
          if (evt.lengthComputable && onProgress) {
            onProgress(25 + Math.round((evt.loaded / evt.total) * 75));
          }
        };
        xhr.onload = () => {
          let parsed = null;
          try {
            parsed = JSON.parse(xhr.responseText || '{}');
          } catch {
            parsed = null;
          }
          if (xhr.status >= 200 && xhr.status < 300) resolve(parsed);
          else {
            const msg = typeof parsed?.detail === 'string' ? parsed.detail : `Upload failed (${xhr.status})`;
            reject(new ApiError(msg, xhr.status, parsed?.detail));
          }
        };
        xhr.onerror = () => reject(new ApiError('Network error while uploading file.', 0));
        const form = new FormData();
        form.append('file', file, file.name);
        if (folderId) form.append('folder_id', folderId);
        if (relativePath) form.append('relative_path', relativePath);
        form.append('on_duplicate', onDuplicate);
        xhr.send(form);
      });
    }

    try {
      const confirmed = await authRequest('/api/drive/files/confirm', {
        method: 'POST',
        body: { confirm_token: prep.confirm_token, ...(sha256 ? { sha256 } : {}) },
      });
      onProgress?.(100);
      return confirmed;
    } catch (err) {
      if (uploadedViaSdk && supabase) {
        await supabase.storage.from(SUPABASE_BUCKET).remove([prep.storage_path]).catch(() => {});
      }
      throw err;
    }
  },
  getFileUrls: (fileId) => authRequest(`/api/drive/files/${encodeURIComponent(fileId)}/url`),
  moveFile: (fileId, targetFolderId) =>
    authRequest(`/api/drive/files/${encodeURIComponent(fileId)}/move`, {
      method: 'POST',
      body: { target_folder_id: targetFolderId || null },
    }),
  copyFile: (fileId, targetFolderId) =>
    authRequest(`/api/drive/files/${encodeURIComponent(fileId)}/copy`, {
      method: 'POST',
      body: { target_folder_id: targetFolderId || null },
    }),
  deleteFile: (fileId) =>
    authRequest(`/api/drive/files/${encodeURIComponent(fileId)}`, {
      method: 'DELETE',
    }),
  listSnippets: ({ folderId = null, filterFolder = false, search = '' } = {}) => {
    const params = new URLSearchParams();
    if (filterFolder) params.set('filter_folder', 'true');
    if (folderId) params.set('folder_id', folderId);
    if (search.trim()) params.set('search', search.trim());
    const qs = params.toString();
    return authRequest(`/api/drive/snippets${qs ? `?${qs}` : ''}`);
  },
  createSnippet: (title, content, folderId = null) =>
    authRequest('/api/drive/snippets', {
      method: 'POST',
      body: { title, content, folder_id: folderId },
    }),
  updateSnippet: (snippetId, updates) =>
    authRequest(`/api/drive/snippets/${encodeURIComponent(snippetId)}`, {
      method: 'PATCH',
      body: updates,
    }),
  deleteSnippet: (snippetId) =>
    authRequest(`/api/drive/snippets/${encodeURIComponent(snippetId)}`, {
      method: 'DELETE',
    }),
  listShares: () => authRequest('/api/drive/shares'),
  createShare: (payload) =>
    authRequest('/api/drive/shares', {
      method: 'POST',
      body: payload,
    }),
  revokeShare: (shareId) =>
    authRequest(`/api/drive/shares/${encodeURIComponent(shareId)}/revoke`, {
      method: 'POST',
    }),
  listActivity: (limit = 30) => authRequest(`/api/drive/activity?limit=${limit}`),
  getCleanupStats: async () => {
    try {
      return await authRequest('/api/internal/cleanup-stats');
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        return null;
      }
      throw err;
    }
  },
};

export const shareApi = {
  getMetadata: (token) => rawRequest(`/api/shares/${encodeURIComponent(token)}`),
  access: (token, password = null) =>
    rawRequest(`/api/shares/${encodeURIComponent(token)}/access`, {
      method: 'POST',
      body: { password },
    }),
  folderZipUrl: (token, password = '') => {
    const base = resolveApiUrl(`/api/shares/${encodeURIComponent(token)}/download-zip`);
    return password ? `${base}?password=${encodeURIComponent(password)}` : base;
  },
};

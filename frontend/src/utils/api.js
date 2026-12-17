const RAW_API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';
export const API_BASE_URL = RAW_API_BASE.replace(/\/+$/, '');

export function getClientId() {
  const key = 'snippa-client-id';
  try {
    let existing = sessionStorage.getItem(key);
    if (!existing) {
      existing = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
      sessionStorage.setItem(key, existing);
    }
    return existing;
  } catch {
    return 'web-client';
  }
}

const padTokens = new Map();

export function getPadToken(slug) {
  return padTokens.get(slug) || '';
}

export function setPadToken(slug, token) {
  if (!slug) return;
  if (token) {
    padTokens.set(slug, token);
  } else {
    padTokens.delete(slug);
  }
}

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, { method = 'GET', body, slug, signal } = {}) {
  const headers = {
    'X-Client-Id': getClientId(),
  };
  if (slug) {
    const token = getPadToken(slug);
    if (token) headers['X-Pad-Token'] = token;
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    credentials: 'include',
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });

  if (res.status === 204) return null;

  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await res.json() : null;

  if (!res.ok) {
    const msg =
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || `Request failed (${res.status})`;
    throw new ApiError(msg, res.status, data?.detail);
  }

  return data;
}

export function getWebSocketUrl(slug) {
  const wsBase = API_BASE_URL.replace(/^http/i, 'ws');
  const token = getPadToken(slug);
  const query = token ? `?token=${encodeURIComponent(token)}` : '';
  return `${wsBase}/api/pads/${encodeURIComponent(slug)}/ws${query}`;
}

export function resolveApiUrl(pathOrUrl) {
  if (!pathOrUrl) return '';
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  return `${API_BASE_URL}${pathOrUrl.startsWith('/') ? '' : '/'}${pathOrUrl}`;
}

export const api = {
  getPad: (slug, signal) => request(`/api/pads/${encodeURIComponent(slug)}`, { slug, signal }),
  updatePadText: (slug, payload) =>
    request(`/api/pads/${encodeURIComponent(slug)}`, {
      method: 'PATCH',
      slug,
      body: payload,
    }),
  unlockPad: (slug, password) =>
    request(`/api/pads/${encodeURIComponent(slug)}/unlock`, {
      method: 'POST',
      slug,
      body: { password },
    }),
  setPadPassword: (slug, payload) =>
    request(`/api/pads/${encodeURIComponent(slug)}/password`, {
      method: 'POST',
      slug,
      body: payload,
    }),
  removePadPassword: (slug, currentPassword) =>
    request(`/api/pads/${encodeURIComponent(slug)}/password`, {
      method: 'DELETE',
      slug,
      body: { current_password: currentPassword || null },
    }),
  listFiles: (slug, { limit = 12, offset = 0 } = {}) =>
    request(`/api/pads/${encodeURIComponent(slug)}/files?limit=${limit}&offset=${offset}`, {
      slug,
    }),
  deleteFile: (slug, fileId) =>
    request(`/api/pads/${encodeURIComponent(slug)}/files/${encodeURIComponent(fileId)}`, {
      method: 'DELETE',
      slug,
    }),
  uploadFileWithProgress: (slug, prepared, onProgress) =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE_URL}/api/pads/${encodeURIComponent(slug)}/files`);
      xhr.withCredentials = true;
      xhr.setRequestHeader('X-Client-Id', getClientId());
      const token = getPadToken(slug);
      if (token) xhr.setRequestHeader('X-Pad-Token', token);

      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable && onProgress) {
          onProgress(Math.round((evt.loaded / evt.total) * 100));
        }
      };

      xhr.onload = () => {
        let parsed = null;
        try {
          parsed = JSON.parse(xhr.responseText || '{}');
        } catch {
          parsed = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(parsed);
        } else {
          const msg =
            typeof parsed?.detail === 'string'
              ? parsed.detail
              : `Upload failed (${xhr.status})`;
          reject(new ApiError(msg, xhr.status, parsed?.detail));
        }
      };

      xhr.onerror = () => reject(new ApiError('Network error while uploading file.', 0));

      const form = new FormData();
      form.append('file', prepared.uploadBlob, prepared.uploadFilename);
      form.append('is_compressed', String(prepared.isCompressed));
      form.append('original_filename', prepared.originalFilename);
      form.append('original_mime', prepared.originalMime);
      form.append('original_size', String(prepared.originalSize));
      form.append(
        'source_size',
        String(prepared.preOptimizeSize ?? prepared.originalSize)
      );
      xhr.send(form);
    }),
};
